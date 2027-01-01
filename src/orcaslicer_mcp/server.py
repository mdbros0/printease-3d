"""MCP server exposing the official OrcaSlicer CLI."""

from __future__ import annotations

import time
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

import httpx

from . import backend, elegoo, orca, paths

mcp = MCPServer("orcaslicer")


@mcp.tool()
def slicer_info() -> dict:
    """Where OrcaSlicer and its bundled profiles were found."""
    exe = orca.find_exe()
    root = orca.profiles_root(exe)
    return {"exe": str(exe), "profiles": str(root),
            "vendors": sorted(p.name for p in root.iterdir() if p.is_dir())}


@mcp.tool()
def list_profiles(vendor: str, kind: str, query: str = "") -> list[str]:
    """Selectable profile names of one vendor. kind: machine | process | filament.
    query filters by substring, e.g. vendor="Elegoo", kind="process", query="CC 0.4"."""
    return orca.list_profiles(orca.profiles_root(orca.find_exe()), vendor, kind, query)


def _register(res: dict, model: Path, settings: dict) -> dict:
    """Add a finished slice to the PrintEase 3D library when it runs; a failure here never fails the slice."""
    if not backend.available():
        return res
    try:
        r = backend.register_slice(model, Path(res["gcode"]), settings)
        res["library"] = {"model_id": r["model"]["id"], "slice_id": r["slice"]["id"]}
    except Exception as e:  # noqa: BLE001 - best-effort side effect; never fails the slice
        res["library_error"] = str(e) or type(e).__name__
    return res


def _filament_colour(vendor: str, filament: str, overrides: dict | None) -> str | None:
    """#RRGGBB of the filament, for the slice's picture and the slot suggestion; None when it is not known."""
    from printhub.library.slicing import _norm, profile_colour
    try:
        own = (overrides or {}).get("filament_colour")
        own = own[0] if isinstance(own, list) and own else own
        colour = own or profile_colour(orca.profiles_root(orca.find_exe()), vendor, filament)
        return _norm(colour) if colour else None
    except Exception:  # noqa: BLE001 - a colour must never fail the slice
        return None


@mcp.tool()
def slice_model(model_path: str, vendor: str, machine: str, process: str, filament: str,
                overrides: dict[str, str] | None = None, output_dir: str = "",
                filament_overrides: dict[str, str] | None = None,
                bed_type: str = "Textured PEI Plate") -> dict:
    """Slice an STL/3MF and return G-code path plus time/material estimates.
    overrides are process settings by OrcaSlicer key, e.g. {"sparse_infill_density": "40%",
    "wall_loops": "4", "enable_support": "1"}; filament_overrides likewise for the filament,
    e.g. {"nozzle_temperature": "215"}. Use get_profile to see every key and its current value.
    bed_type picks the plate temperatures: "Textured PEI Plate", "Hot Plate" (smooth PEI),
    "Cool Plate", "Engineering Plate". output_dir defaults to <model dir>/sliced/<model>-<timestamp>.
    When PrintEase 3D runs, the slice also lands in its library (result key "library": model_id,
    slice_id; or "library_error"). Slicing never starts, heats or moves the printer."""
    model = Path(model_path).expanduser()
    out = Path(output_dir).expanduser() if output_dir else (
        model.parent / "sliced" / f"{model.stem}-{time.strftime('%Y%m%d-%H%M%S')}")
    res = orca.slice_model(model, vendor, machine, process, filament, out, overrides,
                           filament_overrides=filament_overrides, bed_type=bed_type)
    settings = {"vendor": vendor, "machine": machine, "process": process,
                "filament": filament, "overrides": overrides or {},
                "filament_overrides": filament_overrides or {}, "bed_type": bed_type}
    colour = _filament_colour(vendor, filament, filament_overrides)
    if colour:   # an unknown one is left out: a made-up grey would be matched to a real grey slot
        settings["colours"] = [colour]
    return _register(res, model, settings)


@mcp.tool()
def slice_multicolor(model_paths: list[str], filament_ids: list[int], vendor: str, machine: str,
                     process: str, filaments: list[str], colours: list[str],
                     overrides: dict[str, str] | None = None,
                     filament_overrides: dict[str, str] | None = None, output_dir: str = "",
                     bed_type: str = "Textured PEI Plate", flush_multiplier: float = 0.85,
                     flush_volumes: list[list[int]] | None = None, arrange: bool = True,
                     assemble: bool = False) -> dict:
    """Slice several STLs onto ONE plate with different filaments (CANVAS multicolour).
    model_paths: one STL per part; filament_ids: the 1-based filament slot for each part
    (same order); filaments: profile names per slot; colours: "#RRGGBB" per slot (drives the
    purge volumes: dark -> light purges far more). flush_multiplier scales the colour-based purge
    (0.85 = Printer Bible start value); flush_volumes overrides it with an explicit NxN mm3
    matrix [from][to]. arrange=True lets OrcaSlicer lay the parts out around the prime tower.
    One multicolour PIECE (parts stacked or touching, e.g. letters on a plate, a model cut at a
    height for colour-by-height): pass its parts as STLs in the same coordinates with
    assemble=True. They are packed into one object (one part per STL, its own filament) so they
    stay in place; separate STLs without assemble become separate objects dropped onto the bed.
    A painted or multi-part 3MF takes filament_id 0 so its own colour assignment is kept.
    Returns G-code path, time, grams, tool_changes and the flush matrix used. When PrintEase 3D
    runs, the slice also lands in its library ("library" or "library_error"); only the first part
    is registered and there is no tray mapping (so no spool deduction or slot prompts).
    Never starts the printer.
    Example: two white parts + one black: model_paths=[base, lid, inlay], filament_ids=[1,1,2],
    filaments=["Elegoo PLA @ECC2","Elegoo PLA @ECC2"], colours=["#FFFFFF","#000000"]."""
    models = [Path(m).expanduser() for m in model_paths]
    out = Path(output_dir).expanduser() if output_dir else (
        models[0].parent / "sliced" / f"{models[0].stem}-multi-{time.strftime('%Y%m%d-%H%M%S')}")
    res = orca.slice_multicolor(models, filament_ids, vendor, machine, process, filaments,
                                colours, out, overrides, filament_overrides, bed_type,
                                flush_multiplier, flush_volumes, arrange,
                                assemble=assemble)
    return _register(res, models[0], {"vendor": vendor, "machine": machine, "process": process,
                                      "filaments": filaments, "colours": colours,
                                      "filament_ids": filament_ids, "overrides": overrides or {},
                                      "filament_overrides": filament_overrides or {},
                                      "bed_type": bed_type})


@mcp.tool()
def get_profile(vendor: str, kind: str, name: str, keys: list[str] | None = None,
                query: str = "") -> dict:
    """All resolved settings of one profile (kind: machine | process | filament), inheritance
    applied. keys picks exact settings; query filters keys by substring (e.g. "speed",
    "support", "temperature"). Use it before overriding settings in slice_model."""
    p = orca.resolve_profile(orca.profiles_root(orca.find_exe()), vendor, kind, name)
    if keys:
        return {k: p.get(k, "<not in profile>") for k in keys}
    return {k: v for k, v in p.items() if query.lower() in k.lower()}


@mcp.tool()
def gcode_stats(gcode_path: str) -> dict:
    """Time, filament and layer estimates from an OrcaSlicer G-code file."""
    return orca.gcode_stats(Path(gcode_path).expanduser())


def _via_backend(call):
    """The backend's answer, or None to go direct (backend not running / unreachable).
    A refusal from the backend is reported as-is, never routed around."""
    if not backend.available():
        return None
    try:
        return call()
    except backend.BackendRefused as e:
        raise elegoo.PrinterError(str(e)) from None
    except httpx.TransportError:
        return None


_DOWN = "PrintEase 3D isn't running; start it first"


def _library(call):
    """A library call on the backend; the library lives only there, so no direct fallback."""
    if not backend.available():
        raise orca.OrcaError(_DOWN)
    try:
        return call()
    except backend.BackendRefused as e:
        raise orca.OrcaError(str(e)) from None
    except httpx.TransportError:
        raise orca.OrcaError(_DOWN) from None


@mcp.tool()
def library_add_model(model_path: str, name: str = "", notes: str = "") -> dict:
    """Add a 3MF/STL to the PrintEase 3D model library (source "claude"); the same file twice reuses
    the existing model (duplicate=true). name overrides the file name; notes are shown to the user.
    Needs PrintEase 3D running. This only stores the model: it never starts, heats or moves the printer."""
    path = Path(model_path).expanduser()
    return _library(lambda: backend.add_model(path, name, notes))


@mcp.tool()
def library_set_suggested_settings(model_id: str, process: str = "", overrides: dict | None = None,
                                   notes: str = "", parts: dict | None = None) -> dict:
    """Set the slice settings PrintEase 3D offers the user for a library model. process: a process
    preset name (empty = leave to the default); overrides use the app's setting ids (checked by PrintEase 3D, which
    answers with the problem if one is wrong): layer_height, initial_layer_print_height, wall_loops,
    sparse_infill_density (0-100), sparse_infill_pattern, top_shell_layers, bottom_shell_layers,
    ironing_type, top_surface_pattern, seam_position, supports (true/false), support_style
    (grid|snug|trees), support_coverage (auto|critical|painted: only where the designer painted), support_material (model|1-4), support_threshold_angle, support_top_z_distance,
    support_on_build_plate_only, brim_type, brim_width, skirt_loops, speed_pct (50-150),
    wall_generator, reduce_infill_retraction (true/false), infill_combination (true/false),
    reduce_crossing_wall (true/false). The old keys still work: infill_pct, walls, supports "off"|"normal"|"tree",
    brim true|false. parts: settings for single parts, on top of the plate's and the designer's own:
    {part name or id: {setting: value}}, e.g. {"Lid": {"wall_loops": 5, "layer_height": 0.12}}; a name counts for
    every part called that, null sets a value back to the plate's. Allowed per part: layer_height, wall_loops,
    sparse_infill_density, sparse_infill_pattern, top_shell_layers, bottom_shell_layers, brim_type, brim_width,
    seam_position, supports, support_style, support_coverage, support_threshold_angle. An unknown name is answered
    with the model's part names. Replaces earlier suggestions: omitting settings, parts or notes
    clears the existing ones. Needs PrintEase 3D running.
    Never starts, heats or moves the printer."""
    settings: dict = {}
    if process:
        settings["process"] = process
    if overrides:
        settings["overrides"] = overrides
    if parts:
        settings["parts"] = parts
    return _library(lambda: backend.set_suggested(model_id, settings, notes or None))


@mcp.tool()
def library_list_models() -> list[dict]:
    """The models in the PrintEase 3D library (id, name, source, status, suggested settings).
    Needs PrintEase 3D running. Read-only."""
    return _library(backend.list_models)


@mcp.tool()
def printer_info() -> dict:
    """Elegoo Centauri 2 / Carbon 2 system info, through PrintEase 3D when it runs. Without it: LAN-only mode,
    ELEGOO_HOST and ELEGOO_TOKEN or ~/.config/elegoo_token."""
    via = _via_backend(backend.printer_info)
    return via if via is not None else elegoo.system_info(*elegoo.config())


@mcp.tool()
def upload_to_printer(gcode_path: str) -> dict:
    """Upload a G-code file to the Elegoo printer; start it with start_print."""
    path = Path(gcode_path).expanduser()
    via = _via_backend(lambda: backend.upload(path))
    return via if via is not None else elegoo.upload(*elegoo.config(), path)


@mcp.tool()
def send_slice_to_printer(slice_id: str) -> dict:
    """Send a slice from the PrintEase 3D library to the printer (the slice_id is in slice_model's or
    slice_multicolor's `library` result). Prefer this to upload_to_printer: PrintEase 3D then has the
    thumbnail, the Layers view and the Object map for the print. The printer file is named
    `<model name> p<plate> <id6>.gcode`, so name the model file well before slicing. Never starts a print."""
    if not backend.available():
        raise ToolError("PrintEase 3D isn't running; send_slice_to_printer needs it (upload_to_printer works without it)")
    return backend.send_slice(slice_id)


@mcp.tool()
def save_filament_calibration(filament: str, flow: float | None = None, pressure_advance: float | None = None,
                              max_flow: float | None = None, nozzle_temp: float | None = None, note: str = "") -> dict:
    """Save calibration results (flow ratio 0.8-1.2, pressure advance 0-0.2, max volumetric speed mm³/s,
    nozzle °C) to the user's own copy of a filament profile in PrintEase 3D, creating '<filament> – My copy' when
    there is none; later slices with that copy use the values. Each change is logged with the date and
    `note` (e.g. 'flow test 13 Dec'). Pass only the values that were measured."""
    if not backend.available():
        raise ToolError("PrintEase 3D isn't running; save_filament_calibration needs it")
    body = {"filament": filament, "flow": flow, "pressure_advance": pressure_advance, "max_flow": max_flow,
            "nozzle_temp": nozzle_temp, "note": note}
    return backend.save_calibration({k: v for k, v in body.items() if v is not None})


@mcp.tool()
def printer_status(raw: bool = False) -> dict:
    """Live state of the Elegoo printer: idle/printing/..., progress, temperatures, file.
    raw=True also returns the printer's full status payload (sub-status, error codes, CANVAS)."""
    via = _via_backend(lambda: {**backend.status(), **({"raw": backend.raw_status()} if raw else {})})
    if via is not None:
        return via
    st = elegoo.status(*elegoo.config())
    if not raw:
        st.pop("raw")
    return st


@mcp.tool()
def printer_files() -> list[dict]:
    """G-code files stored on the Elegoo printer."""
    via = _via_backend(backend.list_files)
    return via if via is not None else elegoo.list_files(*elegoo.config())


@mcp.tool()
def start_print(filename: str, bed_leveling: bool = False, confirmed: bool = False) -> dict:
    """Start printing a file already on the printer (see printer_files). Refuses unless the
    printer is idle. ALWAYS ask the user first, every time: name the file, the CANVAS slot to use
    and that the bed is clear. Only after they say yes in this conversation, call again with
    confirmed=true. Never set confirmed=true on your own."""
    if paths.installed():  # the app promises that an AI can't start the printer
        raise elegoo.PrinterError(f"Not started. Tell the user to start {filename!r} in PrintEase 3D.")
    if not confirmed:
        raise elegoo.PrinterError(
            f"Not started. Starting a print needs the user's explicit OK each time: ask the user "
            f"(file {filename!r}, CANVAS slot, bed clear), then call start_print with confirmed=true.")
    return elegoo.start_print(*elegoo.config(), filename, bed_leveling)


def main() -> None:
    try:  # use the OrcaSlicer and profiles PrintEase 3D downloaded, if it did
        from printhub.config import load_settings
        from printhub.setup import tools

        s = load_settings()
        backend.BASE = f"http://127.0.0.1:{s.port}"
        tools.activate(s.data_dir)
    except Exception:  # noqa: BLE001 - the MCP also works without PrintEase 3D
        pass
    mcp.run()
