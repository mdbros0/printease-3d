"""Library store: uploaded models (3MF/STL), their read plate info, and slice jobs."""

from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import json
import logging
import re
import shutil
import uuid
import zipfile
from pathlib import Path

from printhub.db import now_iso
from printhub.library.presets import PlateSetups
from printhub.library.parts import build_parts_files, draw_3mf, write_marks_file, write_parts_file
from printhub.library.threemf import ModelInfo, read_model_file, read_support_marks

log = logging.getLogger(__name__)
_ID_RE = re.compile(r"^[0-9a-f]{12}$")
_EXTS = {"3mf", "stl"}
_MODEL_COLS = ("id, name, source, source_url, ext, created, status, error, info_json, "
               "suggested_json, notes")
_SLICE_COLS = ("id, model_id, plate, settings_json, status, error, stats_json, tool_trays_json, "
               "layout_changed, printer_filename, created, finished")
# update_slice keyword -> column, for fields stored as JSON
_SLICE_JSON = {"settings": "settings_json", "stats": "stats_json", "tool_trays": "tool_trays_json"}


def _name_from(filename: str) -> str:
    stem = Path(filename).stem
    return re.sub(r"\s+", " ", stem.replace("+", " ").replace("_", " ")).strip() or "Model"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _loads(s: str | None):
    return None if s is None else json.loads(s)


_SENT_NAME = re.compile(r"^(.+) p\d+ [0-9a-f]{6}$")


def model_part(filename: str) -> str:
    """The model name inside a printer file name: `<model> p<plate> <id6>.gcode` undone, or just without `.gcode`."""
    stem = re.sub(r"\.gcode$", "", filename, flags=re.I)
    m = _SENT_NAME.match(stem)
    return m.group(1) if m else stem


def tool_grams(s: dict | None) -> list[float]:
    """Grams each tool of a slice uses (index = tool number); empty when the slicer did not say."""
    per = ((s or {}).get("stats") or {}).get("filament_g_per_tool")
    if not isinstance(per, list) or not all(isinstance(g, (int, float)) for g in per):
        return []
    return [round(float(g), 2) for g in per]


class Library:
    def __init__(self, db, root: Path, executor: concurrent.futures.Executor | None = None) -> None:
        self.db = db
        self.root = Path(root)
        self._executor = executor
        self._undrawable: set[str] = set()   # 3MFs whose picture could not be drawn; not tried again until a restart
        self._parts_locks: dict[tuple[str, int], asyncio.Lock] = {}
        self._parts_jobs: dict[str, asyncio.Task] = {}
        self._parts_executor: concurrent.futures.Executor | None = None

    @property
    def executor(self) -> concurrent.futures.Executor:
        # Lazy: constructing a Library (tests, app startup) must not spawn a process.
        if self._executor is None:
            self._executor = concurrent.futures.ProcessPoolExecutor(max_workers=1)
        return self._executor

    # ---- models
    def _model(self, r) -> dict:
        mid = r[0]
        thumb = self.thumbnail(mid, 1)
        info = _loads(r[8])
        if r[4] == "stl" and isinstance(info, dict):   # stored as source.stl, so its one part was read as "source"
            for plate in info.get("plates") or []:
                plate["objects"] = [r[1] if o == "source" else o for o in plate.get("objects") or []]
        return {"id": mid, "name": r[1], "source": r[2], "source_url": r[3], "ext": r[4],
                "created": r[5], "status": r[6], "error": r[7], "info": info,
                "suggested": _loads(r[9]), "notes": r[10],
                "thumbnail_url": f"/api/library/models/{mid}/plates/1/thumbnail" if thumb else None}

    def get(self, model_id: str) -> dict | None:
        if not _ID_RE.match(str(model_id)):
            return None
        r = self.db.execute(f"select {_MODEL_COLS} from models where id=?", (model_id,)).fetchone()
        return self._model(r) if r else None

    def list(self) -> list[dict]:
        rows = self.db.execute(f"select {_MODEL_COLS} from models order by created desc, rowid desc")
        return [self._model(r) for r in rows]

    def model_dir(self, model_id: str) -> Path:
        if not _ID_RE.match(str(model_id)):
            raise ValueError(f"bad model id {model_id!r}")
        return self.root / model_id

    def source_path(self, model: dict) -> Path:
        return self.model_dir(model["id"]) / f"source.{model['ext']}"

    def thumbnail(self, model_id: str, plate: int) -> Path | None:
        if not _ID_RE.match(str(model_id)):
            return None
        p = self.model_dir(model_id) / f"plate_{plate}.png"
        if not p.is_file() and plate == 1:
            self._render_stl_thumbnail(model_id)   # an STL has no picture of its own: draw one once
            self._render_3mf_thumbnail(model_id)   # nor do some 3MFs (new ones are drawn while they are read)
        return p if p.is_file() else None

    def _render_stl_thumbnail(self, model_id: str) -> None:
        src = self.model_dir(model_id) / "source.stl"
        if not src.is_file():
            return
        try:
            from printhub.library.parts import _read_stl
            from printhub.library.thumb import render_mesh
            v, t = _read_stl(src)
            png = render_mesh(v, t)
            if png:
                (self.model_dir(model_id) / "plate_1.png").write_bytes(png)
        except Exception:  # noqa: BLE001 - a missing picture must never break the library
            log.warning("could not draw the thumbnail of %s", model_id, exc_info=True)

    def _render_3mf_thumbnail(self, model_id: str) -> None:
        src = self.model_dir(model_id) / "source.3mf"
        if model_id in self._undrawable or not src.is_file():
            return
        r = self.db.execute("select info_json from models where id=?", (model_id,)).fetchone()
        info = _loads(r[0]) if r else None
        if not info:   # still being read (its own picture may be on the way), or unreadable
            return
        try:
            drawn = draw_3mf(src, info, src.with_name("plate_1.png"))
        except Exception:  # noqa: BLE001 - a missing picture must never break the library
            log.warning("could not draw the thumbnail of %s", model_id, exc_info=True)
            drawn = False
        if not drawn:
            self._undrawable.add(model_id)

    async def _draw_new_3mf(self, model_id: str, path: Path, info: dict) -> None:
        """A big mesh takes seconds to draw, so a new 3MF without a picture is drawn in the worker process."""
        dest = self.model_dir(model_id) / "plate_1.png"
        if path.suffix.lower() != ".3mf" or dest.is_file():
            return
        try:
            drawn = await asyncio.get_running_loop().run_in_executor(self.executor, draw_3mf, path, info, dest)
        except Exception:  # noqa: BLE001 - a missing picture must never fail the upload
            log.warning("could not draw the thumbnail of %s", model_id, exc_info=True)
            drawn = False
        if not drawn:
            self._undrawable.add(model_id)

    def info(self, model: dict) -> ModelInfo | None:
        return ModelInfo.from_json(model["info"]) if model.get("info") else None

    def has_support_marks(self, model_id: str, plate: int | None = None) -> bool:
        """Whether a plate (default the first) has the designer's support marks; a model not checked yet is checked now."""
        model = self.get(model_id)
        info = self.info(model) if model else None
        if info is None or not info.plates:
            return False
        pl = info.plates[0] if plate is None else info.plate(plate)
        if pl.support_marks is None:
            if model["ext"] != "3mf":
                return False
            marks = read_support_marks(self.source_path(model))
            self._store_marks(model_id, marks)
            return marks.get(pl.index, False)
        return pl.support_marks

    def _store_marks(self, model_id: str, marks: dict[int, bool]) -> None:
        r = self.db.execute("select info_json from models where id=?", (model_id,)).fetchone()   # as it is now, not as it was
        info = _loads(r[0]) if r else None
        if info:
            for pl in info.get("plates", []):
                pl["support_marks"] = marks.get(pl["index"], False)
            self.db.execute("update models set info_json=? where id=?", (json.dumps(info), model_id))

    async def check_support_marks(self) -> None:
        """Background, once per model: look for support marks in the 3MFs read before PrintEase 3D kept them."""
        for mid, ext, info in self.db.execute("select id, ext, info_json from models where status='ready'").fetchall():
            if ext != "3mf" or all(p.get("support_marks") is not None for p in (_loads(info) or {}).get("plates", [])):
                continue
            try:
                marks = await asyncio.get_running_loop().run_in_executor(
                    self.parts_executor, read_support_marks, self.model_dir(mid) / "source.3mf")
                self._store_marks(mid, marks)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - tried again when the model is sliced
                log.warning("could not look for support marks in %s", mid, exc_info=True)

    async def add(self, tmp: Path, filename: str, source: str,
                  source_url: str | None = None) -> tuple[dict, bool]:
        tmp = Path(tmp)
        ext = (Path(filename).suffix.lstrip(".") or "3mf").lower()
        if ext not in _EXTS:
            raise ValueError(f"unsupported file type .{ext}; use 3mf or stl")
        digest = await asyncio.to_thread(_sha256, tmp)
        row = self.db.execute("select id from models where sha256=?", (digest,)).fetchone()
        if row:
            tmp.unlink(missing_ok=True)
            return self.get(row[0]), True
        mid = uuid.uuid4().hex[:12]
        mdir = self.model_dir(mid)
        try:
            mdir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(tmp), mdir / f"source.{ext}")
            self.db.execute("insert into models (id, name, source, source_url, sha256, ext, created, "
                            "status) values (?,?,?,?,?,?,?, 'reading')",
                            (mid, _name_from(filename), source, source_url, digest, ext, now_iso()))
        except BaseException:
            shutil.rmtree(mdir, ignore_errors=True)
            raise
        await self._read(mid)
        return self.get(mid), False

    async def _read(self, model_id: str) -> None:
        model = self.get(model_id)
        path = self.source_path(model)
        try:
            info = await asyncio.get_running_loop().run_in_executor(self.executor, read_model_file, path)
            self._extract_thumbnails(model_id, path, info)
            await self._draw_new_3mf(model_id, path, info)
            self.db.execute("update models set status='ready', error=null, info_json=? where id=?",
                            (json.dumps(info), model_id))
            self._start_parts_job(model_id, path, info)
        except asyncio.CancelledError:
            self.db.execute("update models set status='failed', error='upload interrupted' where id=?",
                            (model_id,))
            raise
        except Exception as e:  # noqa: BLE001 - any read failure is shown to the user, not raised
            self.db.execute("update models set status='failed', error=? where id=?",
                            (str(e) or type(e).__name__, model_id))

    @property
    def parts_executor(self) -> concurrent.futures.Executor:
        """Separate single worker for display-mesh builds, so they never queue behind uploads' reads."""
        if self._parts_executor is None:
            self._parts_executor = (concurrent.futures.ThreadPoolExecutor(max_workers=1)
                                    if self._executor is not None else
                                    concurrent.futures.ProcessPoolExecutor(max_workers=1))
        return self._parts_executor

    def _start_parts_job(self, model_id: str, path: Path, info: dict) -> None:
        job = asyncio.get_running_loop().create_task(self._build_parts(model_id, path, info))
        self._parts_jobs[model_id] = job
        job.add_done_callback(lambda t: self._parts_jobs.get(model_id) is t and self._parts_jobs.pop(model_id))

    async def _build_parts(self, model_id: str, path: Path, info: dict) -> None:
        """Background: write parts_<plate>.bin.gz for every plate, then persist Plate.height_mm.
        A failure is logged; the editor then builds a plate lazily (and reports the error) on request."""
        try:
            heights = await asyncio.get_running_loop().run_in_executor(
                self.parts_executor, build_parts_files, path, info, self.model_dir(model_id))
            if self.get(model_id) is None:       # deleted meanwhile: do not leave files behind
                shutil.rmtree(self.model_dir(model_id), ignore_errors=True)
                return
            for pl in info.get("plates", []):
                pl["height_mm"] = heights.get(pl["index"])
            self.db.execute("update models set info_json=? where id=?", (json.dumps(info), model_id))
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("parts build failed for model %s", model_id)

    def parts_path(self, model_id: str, plate: int) -> Path:
        return self.model_dir(model_id) / f"parts_{plate}.bin.gz"

    async def ensure_parts(self, model_id: str, plate: int) -> Path | None:
        """The display file of a plate, built now if missing; None for an unknown model or plate.
        Waits for the model's background build when one is running instead of building twice."""
        job = self._parts_jobs.get(model_id)
        if job is not None:
            await asyncio.wait([job])
        model = self.get(model_id)
        info = self.info(model) if model else None
        if info is None or not any(p.index == plate for p in info.plates):
            return None
        dest = self.parts_path(model_id, plate)
        if dest.is_file():
            return dest
        key = (model_id, plate)
        lock = self._parts_locks.setdefault(key, asyncio.Lock())
        try:
            async with lock:
                if not dest.is_file():
                    await asyncio.get_running_loop().run_in_executor(
                        self.parts_executor, write_parts_file, self.source_path(model), info, plate, dest)
        finally:
            self._parts_locks.pop(key, None)
        return dest

    async def ensure_marks(self, model_id: str, plate: int | None) -> Path | None:
        """The display file of a plate's support marks (None = the first plate, to fit the model's flat file), built when first
        asked for; None when it has none."""
        model = self.get(model_id)
        info = self.info(model) if model else None
        if info is None or not info.plates or (plate is not None and not any(p.index == plate for p in info.plates)):
            return None
        if not await asyncio.to_thread(self.has_support_marks, model_id, plate):
            return None
        dest = self.model_dir(model_id) / f"marks_{'flat' if plate is None else plate}.bin.gz"
        key = (model_id, f"marks {plate}")
        lock = self._parts_locks.setdefault(key, asyncio.Lock())
        try:
            async with lock:
                if not dest.is_file():
                    n = info.plates[0].index if plate is None else plate
                    await asyncio.get_running_loop().run_in_executor(
                        self.parts_executor, write_marks_file, self.source_path(model), info, n, dest, plate is None)
        finally:
            self._parts_locks.pop(key, None)
        return dest if dest.is_file() else None

    def _extract_thumbnails(self, model_id: str, path: Path, info: dict) -> None:
        if path.suffix.lower() != ".3mf":
            return
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            for plate in info.get("plates", []):
                t = plate.get("thumbnail")
                if t and t.lstrip("/") in names:
                    (self.model_dir(model_id) / f"plate_{plate['index']}.png").write_bytes(
                        z.read(t.lstrip("/")))

    def set_suggested(self, model_id: str, settings: dict, notes: str | None = None) -> dict:
        self.db.execute("update models set suggested_json=?, notes=? where id=?",
                        (json.dumps({**settings, "updated": now_iso()}), notes, model_id))
        return self.get(model_id)

    def shutdown(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)
        if self._parts_executor is not None:
            self._parts_executor.shutdown(wait=False, cancel_futures=True)

    def delete(self, model_id: str) -> None:
        m = self.get(model_id)
        if m is None:
            return
        if m.get("status") == "reading":
            raise ValueError("this model is still being read")
        busy = self.db.execute("select 1 from slices where model_id=? and status in ('queued','running')",
                               (model_id,)).fetchone()
        if busy:
            raise ValueError("a slice of this model is queued or running")
        self.db.execute("delete from slices where model_id=?", (model_id,))
        PlateSetups(self.db).delete_model(model_id)
        self.db.execute("delete from combined where model_id=?", (model_id,))
        self.db.execute("delete from models where id=?", (model_id,))
        shutil.rmtree(self.model_dir(model_id), ignore_errors=True)

    # ---- slices
    def _slice(self, r) -> dict:
        return {"id": r[0], "model_id": r[1], "plate": r[2], "settings": _loads(r[3]), "status": r[4],
                "error": r[5], "stats": _loads(r[6]), "tool_trays": _loads(r[7]),
                "layout_changed": bool(r[8]), "printer_filename": r[9], "created": r[10],
                "finished": r[11]}

    def create_slice(self, model_id: str, plate: int, settings: dict) -> dict:
        sid = uuid.uuid4().hex[:12]
        self.db.execute("insert into slices (id, model_id, plate, settings_json, status, created) "
                        "values (?,?,?,?, 'queued', ?)", (sid, model_id, plate, json.dumps(settings), now_iso()))
        return self.get_slice(sid)

    def update_slice(self, slice_id: str, **fields) -> dict:
        cols, vals = [], []
        for k, v in fields.items():
            if k in _SLICE_JSON:
                k, v = _SLICE_JSON[k], (None if v is None else json.dumps(v))
            elif k == "layout_changed":
                v = int(v)
            elif k not in {"status", "error", "printer_filename", "finished"}:
                raise ValueError(f"unknown slice field {k}")
            cols.append(f"{k}=?")
            vals.append(v)
        if fields.get("status") in ("done", "failed", "cancelled") and "finished" not in fields:
            cols.append("finished=?")
            vals.append(now_iso())
        if cols:
            self.db.execute(f"update slices set {', '.join(cols)} where id=?", (*vals, slice_id))
        return self.get_slice(slice_id)

    def get_slice(self, slice_id: str) -> dict | None:
        r = self.db.execute(f"select {_SLICE_COLS} from slices where id=?", (slice_id,)).fetchone()
        return self._slice(r) if r else None

    def slices_for(self, model_id: str) -> list[dict]:
        rows = self.db.execute(f"select {_SLICE_COLS} from slices where model_id=? "
                               "order by created desc, rowid desc", (model_id,))
        return [self._slice(r) for r in rows]

    def slice_by_printer_filename(self, name: str) -> dict | None:
        r = self.db.execute(f"select {_SLICE_COLS} from slices where printer_filename=? "
                            "order by rowid desc limit 1", (name,)).fetchone()
        return self._slice(r) if r else None

    def recover_slices(self) -> None:
        self.db.execute("update slices set status='failed', error='PrintEase 3D restarted while slicing', "
                        "finished=? where status in ('queued','running')", (now_iso(),))

    async def reread_models(self) -> None:
        for (mid,) in self.db.execute("select id from models where status='reading'").fetchall():
            await self._read(mid)

    async def recover(self) -> None:
        self.recover_slices()
        await self.reread_models()
