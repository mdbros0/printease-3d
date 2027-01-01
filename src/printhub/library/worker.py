"""Slice runner and the single-consumer queue that runs slices one at a time."""
from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import logging
import re
import statistics
import subprocess
import threading
import time
import zipfile
from pathlib import Path
from typing import Callable

from orcaslicer_mcp import orca
from printhub.cc2.state import Slot
from printhub.library import edits
from printhub.library.parts import plate_origin, plate_parts, stl_to_3mf, stl_size
from printhub.library.joined import flat_settings
from printhub.library.part_settings import PartPlan, extras, plate_part_settings
from printhub.library.settings_spec import preset_values, support_tray, to_orca
from printhub.library.slicing import MACHINE, PLATE_TYPES, VENDOR, SliceRequest, ToolPlan, plan_tools
from printhub.library.store import Library
from printhub.library.strip import strip_3mf
from printhub.library.threemf import ModelInfo, ThreeMFError, read_3mf
from printhub.library.toolpath import filament_length_m, parse as parse_toolpath, write_toolpath

_TOO_CLOSE = re.compile(r"([^\s:][^:]*?) and ([^\s:][^:]*?) are too close together")
log = logging.getLogger(__name__)

CONFLICT = "gcode path conflicts"   # CLI text for parts that overlap after an edit: takes the arrange fallback
TOWER = "prime tower requires"         # CLI text for parts a tower can't go with (mixed layer heights, rafts, support gaps)


class NoSuchModel(ValueError):
    """submit() was given an id that is not in the library."""


class SliceFailed(Exception):
    """The slice did not produce a usable G-code; the message is shown to the user."""


_PERCENT = re.compile(r"percent=(\d+)")
_LAYER = re.compile(r"Generating G-code: layer (\d+)")
STAGES = ("queued", "preparing", "slicing", "checking", "preview")


def parse_progress(line: str, est_layers: int | None) -> float | None:
    """0-1 progress from one OrcaSlicer debug-log line, or None when it carries none.
    percent=P is used as is up to 80; "Generating G-code: layer N" (also percent=80) spreads
    80-99 over the estimated layer count, or stays at 80 when that is unknown. Capped at 0.99."""
    m = _PERCENT.search(line)
    if not m:
        return None
    pct = int(m.group(1))
    layer = _LAYER.search(line)
    if pct >= 80 and layer and est_layers:
        return min(0.99, 0.80 + 0.19 * int(layer.group(1)) / est_layers)
    return min(0.99, pct / 100)


# `; printing object ...` comments only, so the app can draw the object map. exclude_object stays off:
# it adds real EXCLUDE_OBJECT_* commands that the stock CC2 firmware may refuse (a test slice with
# labels on differs from one with them off in comment lines only).
OBJECT_LABELS = {"gcode_label_objects": "1"}


def _run_orca(models, ids, req: SliceRequest, plan: ToolPlan, outdir: Path, timeout: int, arrange: bool,
              on_proc=None, on_line=None, orient: bool = False) -> dict:
    return orca.slice_multicolor(models, ids, VENDOR, MACHINE, req.process, plan.filaments, plan.colours,
                                 outdir, overrides={**OBJECT_LABELS, **to_orca(req.overrides, req.process, plan.support_tool)}, arrange=arrange, orient=orient,
                                 timeout=timeout, plate=req.plate, bed_type=PLATE_TYPES.get(req.plate_type, PLATE_TYPES["textured"]), on_start=on_proc, on_line=on_line)


def too_big(model: Path) -> str | None:
    """What to tell the person when a part of this one-plate file is larger than the printer, else None."""
    try:
        if model.suffix.lower() == ".stl":
            sizes = [("This model", stl_size(model))]
        else:
            sizes = [(f"“{p.name}”" if p.name else "This model", [p.bbox[i + 3] - p.bbox[i] for i in range(3)])
                     for p in plate_parts(model, read_3mf(model), 1)[0]]
    except (ThreeMFError, OSError, ValueError, zipfile.BadZipFile):
        return None
    name, size = max(sizes, key=lambda s: max(s[1]), default=("", [0]))
    if max(size) <= edits.BED + 0.01:
        return None
    dims, bed = " × ".join(f"{d:.0f}" for d in size), f"{edits.BED:.0f}"
    percent = int((edits.BED - 1) / max(size) * 100)
    return (f"{name} is too big for the printer: it is {dims} mm, and the CC2 prints up to {bed} × {bed} × {bed} mm. "
            f"In Print setup > Edit 3D, scale it to {percent}% or less, or lay it another way.")


def _added_part_settings(added: dict) -> bool:
    return any(plate_part_settings(a.source, a.plate or a.info.plates[0].index) for a in added.values())


def part_plan(source: Path, req: SliceRequest) -> PartPlan:
    """What the parts of this slice print with. Supports off for the plate, in the setup or its preset, is off for every part."""
    on = req.overrides.get("supports")
    if on is None and req.use_part_settings:
        some = req.part_settings or plate_part_settings(source, req.plate) or _added_part_settings(req.added)
        on = not some or bool(preset_values(req.process)["supports"])
    return PartPlan(use=req.use_part_settings, edits=req.part_settings, supports=on is not False)


def printed_parts(source: Path, info: ModelInfo, req: SliceRequest, plan: PartPlan, plate: dict) -> list[dict]:
    """[{"name", "values", "areas"}]: the parts of this slice whose settings differ from the plate's (`plate`: its value per setting id)."""
    if not plan.use:
        return []
    here = {p.id: p.name for p in plate_parts(source, info, req.plate)[0]}
    listed = {p["id"]: p["include"] for p in req.parts or []}
    ids = [i for i in here if listed.get(i, True)] + [i for i, inc in listed.items() if inc and i not in here]
    names = {i.split("#")[0]: n for i, n in here.items()}
    own = plate_part_settings(source, req.plate)
    out = []
    for oid in dict.fromkeys(i.split("#")[0] for i in ids):
        theirs = own.get(oid)
        if (a := req.added.get(oid[1:])) is not None:
            names[oid] = a.name
            theirs = flat_settings(a.source, a.plate or a.info.plates[0].index).get("part_settings")
        theirs = theirs or {"values": {}, "areas": []}
        mine = plan.values(oid, theirs["values"])
        values = {k: v for k, v in mine.items() if v != plate.get(k)}
        if {**plate, **mine}.get("brim_type") == "no_brim":
            values.pop("brim_width", None)
        around, edit, areas = {**plate, **mine}, plan.edits.get(oid, {}), []
        for area in theirs["areas"]:   # an edit of the part goes into its meshes, not into its modifiers
            diff = {k: v for k, v in area["values"].items() if v != around.get(k) and not (area["kind"] == "mesh" and k in edit)}
            if diff:
                areas.append({"name": area["name"], "values": diff})
        if values or areas:
            out.append({"name": names.get(oid) or oid, "values": values, "areas": areas})
    return out


def run_slice(source: Path, info: ModelInfo, req: SliceRequest, plan: ToolPlan, outdir: Path,
              report: Callable[[str, float | None], None] | None = None, timeout: int = 900,
              on_proc: Callable[[subprocess.Popen], None] | None = None,
              on_line: Callable[[str], None] | None = None) -> dict:
    """Slice one plate. `report(stage, progress)` is told preparing -> slicing -> checking -> preview;
    `on_proc` gets the CLI process (to cancel it), `on_line` each line of its debug log."""
    report = report or (lambda stage, progress=None: None)
    report("preparing", None)
    outdir.mkdir(parents=True, exist_ok=True)

    tower: str | None = None   # why a wanted prime tower was left out: "layer_heights" or "no_room"

    def _slice(models, ids, req, plan, outdir, timeout, arrange, orient=False):
        nonlocal tower
        report("slicing", None)
        try:
            return _run_orca(models, ids, req, plan, outdir, timeout, arrange, on_proc, on_line, orient)
        except orca.OrcaError as e:
            wanted = len(plan.filaments) > 1 and req.overrides.get("enable_prime_tower") is not False
            why = "layer_heights" if TOWER in str(e) else "no_room" if CONFLICT in str(e) else None
            if not wanted or why is None or tower:
                raise
        # OrcaSlicer won't print this plate with a tower: slice it without one and say so
        bare = dataclasses.replace(req, overrides={**req.overrides, "enable_prime_tower": False})
        res = _run_orca(models, ids, bare, plan, outdir, timeout, arrange, on_proc, on_line, orient)
        tower = why
        return res

    if not req.keep_support_marks and req.overrides.get("support_coverage") == "painted":
        # "only where painted" without the paint would be no supports at all
        req = dataclasses.replace(req, overrides={**req.overrides, "support_coverage": "auto"})
    layout_changed = False
    started = time.monotonic()
    footprints: list[list[float]] | None = None   # expected model footprint per checked part (G-code frame)
    names: list[str] = []
    edited = False
    differ: list[dict] = []
    model: Path | None = None   # the one-plate file handed to OrcaSlicer (none for a plain STL)
    try:
        whole_stl = source.suffix.lower() == ".stl" and req.parts is None   # not edited: OrcaSlicer places it
        if source.suffix.lower() == ".stl" and (req.parts is not None or (req.use_part_settings and req.part_settings)):
            # an STL that was edited or has part settings: wrap it (in the editor's pose) in a one-object 3MF and take the 3MF path
            source = stl_to_3mf(source, outdir / "stl_wrapped.3mf")
            info = read_3mf(source)
        if source.suffix.lower() == ".3mf":
            # Supports off means none at all, painted ones included
            marks = req.keep_support_marks and req.overrides.get("supports") is not False
            settings = part_plan(source, req)
            try:
                differ = printed_parts(source, info, req, settings, {**preset_values(req.process), **req.overrides})
            except Exception:  # noqa: BLE001 - only told, never needed for the slice
                log.exception("could not list the parts with settings of their own")
            stripped = strip_3mf(source, outdir / "stripped.3mf", plan.extruder_map, keep_support_marks=marks,
                                 plan=settings)
            try:
                on_plate, _ = plate_parts(source, info, req.plate)
            except ThreeMFError:
                if req.parts is not None:
                    raise
                log.warning("could not list the parts of plate %s; skipping the part checks", req.plate)
                on_plate = []
            # every 3MF: CLI plate N > 1 silently drops parts, and a stripped file does not say how big its bed is;
            # slice a single-plate extract as plate 1 so the G-code frame is the editor frame (spec 5.2a)
            model = edits.extract_plate(stripped, outdir / "plate.3mf", req.plate,
                                        plate_origin(source, info, req.plate))
            sreq = dataclasses.replace(req, plate=1)
            if req.parts is None:
                footprints = [[p.bbox[0], p.bbox[1], p.bbox[3], p.bbox[4]] for p in on_plate]
                names = [p.name for p in on_plate]
            else:
                edited = True
                foot = edits.apply_edits(model, outdir / "edited.3mf", info, req.plate, req.parts, req.added, plan.extruder_map,
                                         keep_support_marks=marks, plan=settings)
                model = outdir / "edited.3mf"
                unlisted = [p for p in on_plate if p.id not in {q["id"] for q in req.parts}]
                # footprints come back in request order (copies of a plate object included); unlisted parts are unchanged
                own = {p.id: p.name for p in on_plate}
                by_obj = {p.id.split("#")[0]: p.name for p in on_plate}
                inc = [p["id"] for p in req.parts if p["include"]]
                def name_of(i: str) -> str:
                    mid = edits.added_model(i)
                    if i in own:
                        return own[i]
                    if mid is not None and mid in req.added:
                        return req.added[mid].name
                    return by_obj.get(i.split("#")[0], i)
                names = [name_of(i) for i in inc] + [p.name for p in unlisted]
                footprints = foot + [[p.bbox[0], p.bbox[1], p.bbox[3], p.bbox[4]] for p in unlisted]
            # drawn off the plate (often around 0, 0) and never laid out: slicing it where it is can only fail
            off = req.parts is None and bool(on_plate) and all(
                min(p.bbox[0], p.bbox[1]) < -3 or max(p.bbox[3], p.bbox[4]) > edits.BED + 3 for p in on_plate)
            if req.arrange or whole_stl or (off and not too_big(model)):
                # auto-orient only a single-plate file that is being re-arranged anyway; a designer's plates stay as laid out
                res = _slice([model], [0], sreq, plan, outdir, timeout, True,
                             orient=(req.arrange or whole_stl) and req.orient and len(info.plates) == 1)
                layout_changed = True
            else:
                try:
                    res = _slice([model], [0], sreq, plan, outdir, timeout, False)
                except orca.OrcaError as e:
                    if not (getattr(e, "outside_plate", False) or orca.OUTSIDE_PLATE in str(e)
                            or (edited and CONFLICT in str(e))) or too_big(model):
                        raise
                    res = _slice([model], [0], sreq, plan, outdir, timeout, True)
                    layout_changed = True
        else:
            res = _slice([source], [1], req, plan, outdir, timeout, True, orient=req.orient)
    except subprocess.TimeoutExpired as e:
        raise SliceFailed(f"slicing took longer than {max(1, round(timeout / 60))} min and was stopped") from e
    except zipfile.BadZipFile as e:
        raise SliceFailed("the 3MF file is damaged") from e
    except (orca.OrcaError, ThreeMFError, OSError, ValueError) as e:
        if getattr(e, "outside_plate", False) and (why := too_big(model or source)):
            raise SliceFailed(why) from e
        raise SliceFailed(str(e) or type(e).__name__) from e
    report("checking", None)
    per_tool = res.get("filament_g_per_tool") or []
    if not per_tool:
        raise SliceFailed("the slice finished but reported no filament use")
    used = {i + 1 for i, g in enumerate(per_tool) if g > 0} - {plan.support_only}   # a support-only tool may print or not
    if used != plan.expected_tools:
        raise SliceFailed(f"The slice uses colours {sorted(used)} but the plate needs "
                          f"{sorted(plan.expected_tools)}: the painting was lost")
    gcode = Path(res["gcode"])
    duration_s = round(time.monotonic() - started, 1)
    parsed = None
    try:
        parsed = parse_toolpath(gcode)   # one parse for the checks and the toolpath file
    except Exception:  # noqa: BLE001 - the toolpath route builds it on demand
        log.exception("could not parse %s", gcode)
    if parsed is not None and footprints is not None and not layout_changed:
        pts = edits.model_points(parsed)
        # (a G-code with no model extrusion at all already failed on its filament use above)
        gone = edits.missing_parts(pts, footprints, names) if len(pts) else []
        if gone:
            raise SliceFailed(f"Part {gone[0]} is missing from the slice")
        if edited and len(pts) and not edits.extents_match(pts, footprints):
            raise SliceFailed("The parts did not slice where they were placed")
    report("preview", None)
    simplified = 0
    try:
        simplified = write_toolpath(gcode, outdir / "toolpath.bin.gz", parsed).get("simplified", 0)
    except Exception:  # noqa: BLE001 - the toolpath route builds it on demand
        log.exception("could not write the toolpath for %s", gcode)
    length_m = filament_length_m(gcode)
    return {"gcode": str(gcode), "estimated_time": res.get("estimated_time"),
            "filament_g": res.get("filament_g"), "filament_g_per_tool": per_tool,
            "layers": res.get("layers"), "tool_changes": max(0, int(res.get("tool_changes", 0)) - 1),  # the first T<n> only selects the start tool
            "length_m": round(length_m, 2) if length_m is not None else None, "duration_s": duration_s,
            "preview_simplified": simplified,
            **({"parts": differ} if differ else {}),
            **({"prime_tower_g": res["prime_tower_g"]} if res.get("prime_tower_g") else {}),
            "prime_tower": "on" if res.get("prime_tower") else tower or "off",
            "layout_changed": layout_changed}


class _Live:
    """What one queued or running slice is doing (written by the slicing thread, read by the API)."""

    def __init__(self) -> None:
        self.stage = "queued"
        self.log_progress: float | None = None
        self.slicing_since: float | None = None
        self.expected = 30.0
        self.est_layers: int | None = None
        self.proc = None
        self.cancelled = False


class SliceWorker:
    def __init__(self, library: Library, canvas: Callable[[], list[Slot]], runner=run_slice,
                 killer: Callable[[subprocess.Popen], None] = orca.kill_process_tree,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.library = library
        self.canvas = canvas
        self.runner = runner
        self.killer = killer
        self.clock = clock
        self._queue: asyncio.Queue | None = None
        self._task: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()
        self._live: dict[str, _Live] = {}
        self._waiting: list[str] = []  # queued slice ids, in order

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue()
        self._task = asyncio.create_task(self._consume(), name="slice-worker")

    async def stop(self) -> None:
        with self._lock:
            running = [sid for sid, lv in self._live.items() if lv.stage != "queued"]
        for sid in running:
            self.cancel(sid)
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def slice_dir(self, model_id: str, slice_id: str) -> Path:
        return self.library.model_dir(model_id) / "slices" / slice_id

    # ---- live state
    def live(self, slice_id: str) -> dict | None:
        """Stage, progress (0-1), ETA and queue position of a queued or running slice, else None."""
        with self._lock:
            lv = self._live.get(slice_id)
            if lv is None:
                return None
            pos = self._waiting.index(slice_id) + 1 if slice_id in self._waiting else None
            stage, progress, eta = lv.stage, 0.0, None
            if stage == "slicing" and lv.slicing_since is not None:
                elapsed = max(0.0, self.clock() - lv.slicing_since)
                progress = lv.log_progress if lv.log_progress is not None else min(0.95, elapsed / lv.expected)
                eta = int(round(max(0.0, lv.expected - elapsed)))
            elif stage in ("checking", "preview"):
                progress = 0.99
            return {"stage": stage, "progress": round(progress, 3), "eta_s": eta, "queue_pos": pos}

    def active(self) -> list[str]:
        """Ids of the slices queued or running: the running one first, then the queue in order."""
        with self._lock:
            waiting = list(self._waiting)
            return [i for i, lv in self._live.items() if i not in waiting and not lv.cancelled] + waiting

    def _report(self, sid: str, stage: str, progress: float | None = None) -> None:
        with self._lock:
            lv = self._live.get(sid)
            if lv is None:
                return
            lv.stage = stage
            if stage == "slicing":  # also after the --arrange retry: start again
                lv.slicing_since, lv.log_progress = self.clock(), None
            if progress is not None and (lv.log_progress is None or progress > lv.log_progress):
                lv.log_progress = progress

    def _on_line(self, sid: str, line: str) -> None:
        with self._lock:
            lv = self._live.get(sid)
            if lv is None:
                return
            p = parse_progress(line, lv.est_layers)
            if p is not None and (lv.log_progress is None or p > lv.log_progress):
                lv.log_progress = p  # never backwards within one slicing pass

    def _on_proc(self, sid: str, proc) -> None:
        with self._lock:
            lv = self._live.get(sid)
            if lv is None:
                return
            lv.proc = proc
            kill = lv.cancelled
        if kill:  # cancelled before the CLI had started
            self.killer(proc)

    def _expected(self, model_id: str) -> float:
        """Median duration of this model's last 5 done slices, else of the last 20 overall, else 30 s."""
        def durations(sql: str, args: tuple) -> list[float]:
            out = []
            for (j,) in self.library.db.execute(sql, args).fetchall():
                with contextlib.suppress(ValueError, TypeError):
                    d = json.loads(j or "{}").get("duration_s")
                    if isinstance(d, (int, float)) and d > 0:
                        out.append(float(d))
            return out
        base = "select stats_json from slices where status='done' and stats_json is not null"
        mine = durations(base + " and model_id=? order by rowid desc limit 5", (model_id,))
        found = mine or durations(base + " order by rowid desc limit 20", ())
        return statistics.median(found) if found else 30.0

    @staticmethod
    def _est_layers(info: ModelInfo, req: SliceRequest) -> int | None:
        """Plate height / layer height, when the model info knows the height."""
        try:
            height = getattr(info.plate(req.plate), "height_mm", None)
            layer = float(req.overrides.get("layer_height") or 0.2)
        except (ThreeMFError, TypeError, ValueError):
            return None
        return max(1, round(height / layer)) if height and layer > 0 else None

    @staticmethod
    def _check_parts(source: Path, info: ModelInfo, req: SliceRequest) -> list[dict]:
        """The request's parts checked against the plate's real parts (ValueError -> 400)."""
        try:
            on_plate, _ = plate_parts(source, info, req.plate)
        except ThreeMFError as e:
            raise ValueError(str(e)) from e
        return edits.validate_parts(req.parts, {p.id for p in on_plate})

    @staticmethod
    def _included_colours(source: Path, info: ModelInfo, req: SliceRequest) -> list[int]:
        """File colours of the parts that stay (a skipped part may take its colour with it)."""
        on_plate, _ = plate_parts(source, info, req.plate)
        chosen = {p["id"] for p in req.parts if p["include"]}
        chosen_obj = {i.split("#")[0] for i in chosen}   # a copy of an object brings its colours along
        listed = {p["id"] for p in req.parts}
        mine = {c for p in on_plate if p.id in chosen or p.id.split("#")[0] in chosen_obj or p.id not in listed
                for c in p.colours}
        # a model added to the plate prints in the filament number chosen for it (1 unless the phone says otherwise)
        mine |= {p.get("colour", 1) for p in req.parts if p["include"] and edits.added_model(p["id"])}
        return sorted(mine)

    @staticmethod
    def _part_edits(source: Path, info: ModelInfo, req: SliceRequest) -> dict[str, dict]:
        """The settings the user gave to parts that print (ValueError for a part that is not on this plate)."""
        if not req.use_part_settings or not req.part_settings:
            return {}
        try:
            on_plate = [p.id for p in plate_parts(source, info, req.plate)[0]]
        except ThreeMFError as e:
            raise ValueError(str(e)) from e
        listed = {p["id"]: p["include"] for p in req.parts or []}
        known = {i.split("#")[0] for i in [*on_plate, *listed]}
        prints = {i.split("#")[0] for i in on_plate if i not in listed} | {i.split("#")[0] for i, inc in listed.items() if inc}
        for pid in req.part_settings:
            if pid not in known:
                raise ValueError(f"unknown part {pid}")
        return {pid: v for pid, v in req.part_settings.items() if pid in prints}

    # ---- queue
    def submit(self, model_id: str, req: SliceRequest) -> dict:
        """Plan and queue a slice. ValueError (bad model, plate or slots) is the caller's 400."""
        model = self.library.get(model_id)
        if model is None:
            raise NoSuchModel("no such model")
        info = self.library.info(model)
        if model["status"] != "ready" or info is None:
            raise ValueError("this model is not ready yet" if model["status"] == "reading"
                             else f"this model could not be read: {model.get('error') or 'unknown error'}")
        try:
            plate = info.plate(req.plate)
        except ThreeMFError as e:
            raise ValueError(str(e)) from e
        if plate.missing_colours:
            raise ValueError(f"colours {plate.missing_colours} are not defined in the file")
        if req.parts is None:
            plan = plan_tools(info, plate, req.slots, self.canvas(), support_tray=support_tray(req.overrides),
                              profiles=req.profiles)
        else:
            source = self.library.source_path(model)
            req.parts = self._check_parts(source, info, req)
            req.added = edits.resolve_added(self.library, req.parts)
            plan = plan_tools(info, plate, req.slots, self.canvas(), self._included_colours(source, info, req),
                              support_tray(req.overrides), req.profiles)
        if self._queue is None or self._loop is None:
            raise ValueError("the slicer is not running")
        source = self.library.source_path(model)
        req.part_settings = self._part_edits(source, info, req)
        own = bool(req.part_settings or plate_part_settings(source, req.plate) or _added_part_settings(req.added))
        # what earlier versions got wrong: painted seams were lost, height ranges and painted fuzzy skin went along
        outdated = any(extras(f) & {"seam", "fuzzy", "ranges"} for f in [source, *(a.source for a in req.added.values())])
        marks = self.library.has_support_marks(model_id, req.plate) or any(self.library.has_support_marks(m) for m in req.added)
        settings = {"plate": req.plate, "process": req.process, "overrides": req.overrides,
                    "slots": {str(k): v for k, v in req.slots.items()}, "arrange": req.arrange, "bed_level": req.bed_level, "plate_type": req.plate_type,
                    **({"orient": True} if req.orient else {}),   # only when on, so earlier identical slices still match
                    # only where there are marks: slices made before they were kept are not reused there, all others still are
                    **({"keep_support_marks": req.keep_support_marks} if marks else {}),
                    # likewise only where parts have settings of their own (the user's edits count only while they are used)
                    **({"use_part_settings": req.use_part_settings} if own else {}),
                    **({"part_settings": req.part_settings} if req.part_settings else {}),
                    **({"marks_v": 2} if outdated else {}),
                    # with one filament name for every slot the prime tower used to be left out without a word
                    **({"tower_v": 2} if len(plan.filaments) > 1 == len(set(plan.filaments)) and req.overrides.get("enable_prime_tower") is not False else {}),
                    **({"parts": req.parts} if req.parts is not None else {}),
                    "filaments": plan.filaments, "colours": plan.colours,
                    "merged": {str(k): v for k, v in plan.merged.items()}}
        # the same model, plate and settings were sliced before and the G-code is still on disk: reuse it
        # (or the same slice is already queued or running, e.g. started in the background when the setup screen opened)
        for sid, status in self.library.db.execute(
                "select id, status from slices where model_id=? and plate=? and settings_json=? "
                "order by rowid desc", (model_id, req.plate, json.dumps(settings))).fetchall():
            with self._lock:
                lv = self._live.get(sid)
                in_flight = lv is not None and not lv.cancelled
            if in_flight or (status == "done" and any(self.slice_dir(model_id, sid).glob("*.gcode"))):
                return self.library.get_slice(sid)
        row = self.library.create_slice(model_id, req.plate, settings)
        with self._lock:
            self._live[row["id"]] = _Live()
            self._waiting.append(row["id"])
        self._loop.call_soon_threadsafe(self._queue.put_nowait, (row["id"], model_id, req, info, plan))
        return row

    def cancel(self, slice_id: str) -> bool:
        """Queued: dropped. Running: its CLI process (and children) killed. Row becomes 'cancelled'."""
        with self._lock:
            lv = self._live.get(slice_id)
            if lv is None or lv.cancelled:
                return False
            lv.cancelled = True
            if slice_id in self._waiting:
                self._waiting.remove(slice_id)
                self._live.pop(slice_id)
                proc = None
            else:
                proc = lv.proc
        self.library.update_slice(slice_id, status="cancelled", error="Cancelled")
        if proc is not None:
            self.killer(proc)
        return True

    async def _consume(self) -> None:
        while True:
            sid, model_id, req, info, plan = await self._queue.get()
            with self._lock:
                if sid not in self._live:  # cancelled while queued
                    continue
                if sid in self._waiting:
                    self._waiting.remove(sid)
                self._live[sid].stage = "preparing"
            try:
                await self._run(sid, model_id, req, info, plan)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep the consumer alive
                log.exception("slice %s crashed", sid)
                if not self._was_cancelled(sid):
                    self.library.update_slice(sid, status="failed", error="internal error while slicing")
            finally:
                with self._lock:
                    self._live.pop(sid, None)

    def _was_cancelled(self, sid: str) -> bool:
        with self._lock:
            lv = self._live.get(sid)
            return bool(lv and lv.cancelled)

    async def _run(self, sid, model_id, req, info, plan) -> None:
        model = self.library.get(model_id)
        if model is None:  # deleted while queued
            return
        with self._lock:
            lv = self._live[sid]
            lv.expected = self._expected(model_id)
            lv.est_layers = self._est_layers(info, req)
        if self._was_cancelled(sid):  # cancelled between dequeue and start: keep the row 'cancelled'
            return
        self.library.update_slice(sid, status="running")

        def run(r):
            return asyncio.to_thread(
                self.runner, self.library.source_path(model), info, r, plan, self.slice_dir(model_id, sid),
                lambda stage, progress=None: self._report(sid, stage, progress),
                on_proc=lambda proc: self._on_proc(sid, proc), on_line=lambda line: self._on_line(sid, line))
        auto = None
        try:
            try:
                res = await run(req)
            except SliceFailed as e:
                # the designer's layout is too tight for OrcaSlicer's supports: arrange it once by itself
                tight = _TOO_CLOSE.search(str(e))
                if not tight or req.arrange or self._was_cancelled(sid):
                    raise
                auto = f"{tight[1]} and {tight[2]} were too close together"
                res = await run(dataclasses.replace(req, arrange=True))
        except SliceFailed as e:
            if not self._was_cancelled(sid):
                self.library.update_slice(sid, status="failed", error=str(e))
            return
        if self._was_cancelled(sid):
            return
        stats = {k: v for k, v in res.items() if k not in ("gcode", "layout_changed")}
        if auto:
            stats["auto_arranged"] = auto
        self.library.update_slice(sid, status="done", stats=stats, tool_trays=plan.tool_trays,
                                  layout_changed=bool(res.get("layout_changed")))
