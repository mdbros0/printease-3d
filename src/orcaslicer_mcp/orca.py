"""Locate the official OrcaSlicer, resolve its bundled profiles, run its CLI."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Callable

from mcp.server.mcpserver.exceptions import ToolError

KINDS = ("machine", "process", "filament")
REPO_PROFILES = Path(__file__).resolve().parents[2] / "profiles"

_CANDIDATES = [
    "/mnt/c/Program Files/OrcaSlicer/orca-slicer.exe",  # Windows install seen from WSL
    "C:/Program Files/OrcaSlicer/orca-slicer.exe",
    "/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer",
    "/usr/bin/orca-slicer",
]


class OrcaError(ToolError):  # ToolError: the MCP client sees the message
    outside_plate = False  # set when the CLI said the objects overlap the no-print area


def find_exe() -> Path:
    override = os.environ.get("ORCASLICER_PATH")
    if override:
        p = Path(override)
        if not p.is_file():
            raise OrcaError(f"ORCASLICER_PATH={override} does not exist")
        return p
    for name in ("orca-slicer", "orca-slicer.exe"):
        found = shutil.which(name)
        if found:
            return Path(found)
    for c in _CANDIDATES:
        if Path(c).is_file():
            return Path(c)
    raise OrcaError("OrcaSlicer not found; set ORCASLICER_PATH to orca-slicer(.exe)")


def profiles_root(exe: Path) -> Path:
    # OrcaSlicer 2.5+ ships profiles packed (.opc); point ORCASLICER_PROFILES at a JSON copy.
    env = os.environ.get("ORCASLICER_PROFILES")
    if env and Path(env).is_dir():
        return Path(env)
    if (REPO_PROFILES / "Elegoo").is_dir():
        return REPO_PROFILES
    for root in (exe.parent / "resources" / "profiles",
                 exe.parent.parent / "Resources" / "profiles",  # macOS bundle
                 Path("/usr/share/OrcaSlicer/profiles")):
        if root.is_dir():
            return root
    raise OrcaError(f"no profiles directory next to {exe}")


def native_path(p: Path, exe: Path) -> str:
    """A Windows .exe launched from WSL needs Windows paths."""
    if exe.suffix.lower() == ".exe" and os.name != "nt":
        return subprocess.run(["wslpath", "-w", str(p.resolve())], capture_output=True,
                              text=True, check=True).stdout.strip()
    return str(p.resolve())


def user_profile_dir(kind: str) -> Path | None:
    """The user's own profiles (ORCA_USER_PROFILES/<kind>), indexed after the system ones so they can inherit from them."""
    env = os.environ.get("ORCA_USER_PROFILES")
    d = Path(env) / kind if env else None
    return d if d is not None and d.is_dir() else None


def _index(root: Path, vendor: str, kind: str) -> dict[str, Path]:
    """name -> file for one vendor; OrcaFilamentLibrary fills gaps for inherited bases."""
    idx: dict[str, Path] = {}
    dirs = [root / v / kind for v in ("OrcaFilamentLibrary", vendor)]
    if (u := user_profile_dir(kind)) is not None:
        dirs.append(u)
    for d in dirs:
        if not d.is_dir():
            continue
        for f in d.rglob("*.json"):
            try:
                name = json.loads(f.read_text(encoding="utf-8")).get("name")
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            if name:
                idx[name] = f
    return idx


def list_profiles(root: Path, vendor: str, kind: str, query: str = "") -> list[str]:
    if kind not in KINDS:
        raise OrcaError(f"kind must be one of {KINDS}")
    out = []
    dirs = [root / vendor / kind]
    if (u := user_profile_dir(kind)) is not None:
        dirs.append(u)
    for d in dirs:
        for f in sorted(d.rglob("*.json")):
            data = json.loads(f.read_text(encoding="utf-8"))
            if data.get("instantiation") == "true" and query.lower() in data.get("name", "").lower():
                out.append(data["name"])
    return out


def resolve_profile(root: Path, vendor: str, kind: str, name: str) -> dict:
    """Flatten the `inherits` chain into one dict the CLI can load on its own."""
    idx = _index(root, vendor, kind)
    chain, seen = [], set()
    while name:
        if name in seen:
            raise OrcaError(f"inheritance loop at {name}")
        if name not in idx:
            raise OrcaError(f"{kind} profile '{name}' not found for vendor {vendor}")
        seen.add(name)
        data = json.loads(idx[name].read_text(encoding="utf-8"))
        chain.append(data)
        name = data.get("inherits", "")
    merged: dict = {}
    for data in reversed(chain):
        merged.update(data)
    merged.pop("inherits", None)
    for k in [k for k in merged if k.startswith("printhub_")]:
        merged.pop(k)  # PrintEase 3D's own bookkeeping, not an OrcaSlicer key
    merged["name"] = chain[0]["name"]
    merged["from"] = "User"
    return merged


_STATS = {
    "estimated_time": r"; estimated printing time \(normal mode\) = (.+)",
    "filament_mm": r"; filament used \[mm\] = ([\d.]+)",
    "filament_cm3": r"; filament used \[cm3\] = ([\d.]+)",
    "filament_g": r"; total filament used \[g\] = ([\d.]+)",
    "layers": r"; total layer number: (\d+)",
    "max_z_mm": r"; max_z_height: ([\d.]+)",
    "printer_model": r";\s*printer_model\s*[:=]\s*(.+)",
    "filament_type": r"; filament_type = (.+)",
    "layer_height": r"; layer_height = ([\d.]+)",
}


# Substring of the CLI's error when objects overlap the printer's bed_exclude_area (CC2).
OUTSIDE_PLATE = "partly inside"
NOTHING_INSIDE = -50  # CLI_NO_SUITABLE_OBJECTS: too big for the printer, or completely off the plate
# OrcaSlicer's exit codes whose log says nothing useful (names and meanings from its Utils.hpp / OrcaSlicer.cpp)
REASONS = {
    -6: "OrcaSlicer cannot read this model file; it may be damaged",
    -14: "the PC ran out of memory; use a model with less detail",
    NOTHING_INSIDE: "nothing on this plate is fully inside the printer. In Print setup, tap Arrange, or make the model smaller in Edit 3D",
    -58: "slicing this model takes too long; use thicker layers or a simpler model",
    -59: "this model has too many triangles; use a simpler model",
    -61: "a filament does not go with the chosen plate type",
    -62: "the filaments need temperatures that are too far apart to print together",
}
_NOISE = re.compile(r"can not find key .* in the file")  # logged on slices that work, too


def gcode_stats(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    stats = {}
    for key, pat in _STATS.items():
        m = re.search(pat, text)
        if m:
            stats[key] = m.group(1).strip()
    m = re.search(r"^; filament used \[g\] = (.+)$", text, re.M)
    if m:
        try:
            stats["filament_g_per_tool"] = [float(x) for x in m.group(1).split(",")]
        except ValueError:
            pass
    return stats


def apply_overrides(profile: dict, overrides: dict | None, kind: str) -> None:
    """Set values in the profile's own shape: filament values are lists, process values strings.
    Keys the vendor profile leaves out (e.g. fuzzy_skin) are set too; slice_model checks
    afterwards that the G-code carries every override, so a typo cannot silently do nothing."""
    for k, v in (overrides or {}).items():
        cur = profile.get(k, [] if kind == "filament" else "")
        profile[k] = [str(v)] * max(1, len(cur)) if isinstance(cur, list) else str(v)


def _check_applied(gcode: Path, overrides: dict) -> None:
    text = gcode.read_text(encoding="utf-8", errors="replace")
    missing = [k for k, v in overrides.items()
               if not re.search(rf"^; {re.escape(k)} = {re.escape(str(v))}(,|$)", text, re.M)]
    if missing:
        raise OrcaError(f"setting(s) {missing} not applied - unknown key or invalid value; "
                        "use get_profile to see valid keys")


def slice_model(model: Path, vendor: str, machine: str, process: str, filament: str,
                outdir: Path, overrides: dict | None = None, timeout: int = 600,
                filament_overrides: dict | None = None,
                bed_type: str = "Textured PEI Plate") -> dict:
    exe = find_exe()
    root = profiles_root(exe)
    if not model.is_file():
        raise OrcaError(f"model not found: {model}")
    outdir.mkdir(parents=True, exist_ok=True)
    proc = resolve_profile(root, vendor, "process", process)
    apply_overrides(proc, overrides, "process")
    # Without this the CLI assumes "Cool Plate" and heats PLA beds to 35 C only (spaghetti on PEI)
    proc["curr_bed_type"] = bed_type
    fil = resolve_profile(root, vendor, "filament", filament)
    apply_overrides(fil, filament_overrides, "filament")
    # The CLI resolves inheritance for system machine files itself and refuses a
    # flattened machine (exit 239); for filaments it does not resolve inheritance
    # (slices as PLA, 0 g), so those are flattened. Process is flattened to carry overrides.
    machine_file = _index(root, vendor, "machine").get(machine)
    if machine_file is None:
        raise OrcaError(f"machine profile '{machine}' not found for vendor {vendor}")
    files = {"machine": machine_file}
    if os.environ.get("ORCA_FLATTEN_MACHINE", "1") == "1":
        # OrcaSlicer 2.5 loads system presets from a packed bundle and cannot resolve a
        # system machine JSON from disk ("Preset was not found in the loaded bundle"),
        # so hand it a flattened user machine instead.
        mach = resolve_profile(root, vendor, "machine", machine)
        files["machine"] = outdir / "machine.json"
        files["machine"].write_text(json.dumps(mach, indent=1), encoding="utf-8")
    for kind, data in (("process", proc),
                       ("filament", fil)):
        files[kind] = outdir / f"{kind}.json"
        files[kind].write_text(json.dumps(data, indent=1), encoding="utf-8")
    for old in outdir.glob("*.gcode"):
        old.unlink()
    n = lambda p: native_path(p, exe)  # noqa: E731
    argv = [str(exe),
            "--load-settings", f"{n(files['machine'])};{n(files['process'])}",
            "--load-filaments", n(files["filament"]),
            "--slice", "1", "--outputdir", n(outdir), n(model)]
    # cwd=outdir: on failure the CLI writes its reason to a numbered .log in the cwd
    res = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=outdir)
    gcodes = sorted(outdir.glob("*.gcode"))
    if res.returncode != 0 or not gcodes:
        raise OrcaError(f"slice failed (exit {exit_code(res)}): {_failure_text(outdir, False, res)}")
    _check_applied(gcodes[0], {**(overrides or {}), **(filament_overrides or {})})
    return {"gcode": str(gcodes[0]), **gcode_stats(gcodes[0])}


# ---------------------------------------------------------------------------
# Multicolour (CANVAS / multi-filament) slicing - added 2026-12-05
# ---------------------------------------------------------------------------

def _hex_rgb(h: str) -> tuple[float, float, float]:
    h = h.strip().lstrip("#")[:6]
    if len(h) != 6:
        raise OrcaError(f"colour '{h}' is not #RRGGBB")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def flush_volume(c_from: str, c_to: str, multiplier: float = 0.85) -> int:
    """Purge volume (mm3) for one colour change, a light stand-in for OrcaSlicer's colour-based
    estimate: dark -> light needs much more than light -> dark. Calibrated on the GUI's own
    numbers for this printer: white->black 187, black->white 667 (before the multiplier)."""
    if c_from.lower() == c_to.lower():
        return 0
    a, b = _hex_rgb(c_from), _hex_rgb(c_to)
    lum = lambda c: 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]  # noqa: E731
    chroma = lambda c: max(c) - min(c)  # noqa: E731
    hue_gap = sum(abs(x - y) for x, y in zip(a, b)) / 3 * min(1.0, chroma(a) + chroma(b))
    base = 187 + 480 * max(0.0, lum(b) - lum(a)) + 160 * hue_gap
    return int(round(min(900.0, base) * multiplier))


DEBUG_LOG = "00000.log"


def exit_code(res) -> int:
    """Windows reports OrcaSlicer's negative exit codes as large positive numbers."""
    rc = res.returncode
    return rc - 2**32 if rc >= 2**31 else rc


_CONFLICT = re.compile(r"gcode path conflicts found between (.+?) and (.+?)\s*$", re.M)
_ERROR_LINE = re.compile(r"error|fail|partly|exceed|cannot|can not|invalid|not found|too (large|big)", re.I)


def kill_process_tree(proc: subprocess.Popen) -> None:
    """Stop the CLI and anything it started (taskkill /T on Windows, plain kill elsewhere)."""
    if proc.poll() is not None:  # already gone: its pid may have been reused
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False)
    else:
        proc.kill()


def _tail_log(path: Path, on_line: Callable[[str], None], stop: threading.Event, every: float = 0.3) -> None:
    """Feed on_line each complete new line of the CLI's debug log until `stop` is set (then drain)."""
    pos, buf = 0, b""
    while True:
        done = stop.is_set()
        try:
            with open(path, "rb") as f:
                f.seek(pos)
                chunk = f.read()
            pos += len(chunk)
            buf += chunk
            *lines, buf = buf.split(b"\n")
            for ln in lines:
                on_line(ln.decode("utf-8", "replace").rstrip("\r"))
        except OSError:
            pass  # not created yet
        if done:
            return
        stop.wait(every)


def _run_cli(argv: list[str], cwd: Path, timeout: int, on_start=None, on_line=None):
    """subprocess.run unless a callback is given: then Popen, `on_start(proc)` right after the spawn
    (so it can be cancelled) and `on_line(line)` for each line the CLI appends to its debug log."""
    if on_start is None and on_line is None:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=cwd)
    (cwd / DEBUG_LOG).unlink(missing_ok=True)
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd)
    stop = threading.Event()
    tail = None
    if on_line is not None:
        tail = threading.Thread(target=_tail_log, args=(cwd / DEBUG_LOG, on_line, stop), daemon=True)
        tail.start()
    try:
        if on_start is not None:
            on_start(proc)
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_process_tree(proc)
            proc.communicate()
            raise
    finally:
        stop.set()
        if tail is not None:
            tail.join(2)
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def _outside_plate(outdir: Path, res) -> bool:
    """Whether any CLI log or output (read in full, however long) says the objects are off the plate."""
    if exit_code(res) == NOTHING_INSIDE:
        return True
    texts = [p.read_text(errors="replace") for p in outdir.glob("*.log")]
    texts += [res.stderr or "", res.stdout or ""]
    return any(OUTSIDE_PLATE in t for t in texts)


def _failure_text(outdir: Path, debug: bool, res) -> str:
    """The CLI's own reason for failing. With --debug 4 the numbered log is a full trace, so only
    its error-looking lines are kept (last ~1500 chars) and other logs come first."""
    texts = []
    for p in sorted(outdir.glob("*.log")):
        hit = _CONFLICT.search(p.read_text(errors="replace"))
        if hit:   # the real reason; the log's other error-looking lines (e.g. "can not find key ...") are noise
            a, b = (Path(x.strip()).stem for x in hit.groups())
            return (f"{a} and {b} are too close together: their paths or supports collide. In Print setup open Parts "
                    "and tap Arrange (it leaves room for supports), or turn supports off.")
    if reason := REASONS.get(exit_code(res)):
        return reason
    for p in sorted(outdir.glob("*.log")):
        lines = [ln for ln in p.read_text(errors="replace").strip().splitlines() if not _NOISE.search(ln)]
        if debug and p.name == DEBUG_LOG:
            lines = [ln for ln in lines if _ERROR_LINE.search(ln)]
        raw = "\n".join(lines)[-1500:] if debug and p.name == DEBUG_LOG else "\n".join(lines)
        if raw:
            texts.append((p.name == DEBUG_LOG and debug, raw))
    texts.sort(key=lambda t: t[0])
    return " ".join(t for _, t in texts) or (res.stderr or res.stdout or "")[-1500:]


def slice_multicolor(models: list[Path], filament_ids: list[int], vendor: str, machine: str,
                     process: str, filaments: list[str], colours: list[str], outdir: Path,
                     overrides: dict | None = None, filament_overrides: dict | None = None,
                     bed_type: str = "Textured PEI Plate", flush_multiplier: float = 0.85,
                     flush_volumes: list[list[int]] | None = None, arrange: bool = True, orient: bool = False,
                     timeout: int = 900, assemble: bool = False, plate: int = 1,
                     on_start: Callable[[subprocess.Popen], None] | None = None,
                     on_line: Callable[[str], None] | None = None) -> dict:
    """One plate, several filaments: model i is printed with filament slot filament_ids[i]
    (1-based, matching the order of `filaments`). Writes each flattened filament with its real
    colour and a full flush matrix, so CANVAS purges enough on dark -> light changes."""
    if plate < 1:
        raise OrcaError("plate must be 1 or more")
    exe = find_exe()
    root = profiles_root(exe)
    n = len(filaments)
    if not models or len(models) != len(filament_ids):
        raise OrcaError("give one filament_id per model (same length lists)")
    if len(colours) != n:
        raise OrcaError("give one colour (#RRGGBB) per filament")
    for m in models:
        if not m.is_file():
            raise OrcaError(f"model not found: {m}")
    if assemble:
        if any(int(i) < 1 for i in filament_ids):
            raise OrcaError("assemble needs a filament id (1..n) for every part")
        outdir.mkdir(parents=True, exist_ok=True)
        asm = build_assembly_3mf(models, filament_ids, outdir / f"{models[0].stem}-assembly.3mf",
                                 models[0].stem)
        models, filament_ids = [asm], [0]
    for i in filament_ids:
        # 0 = keep the colours the file itself assigns (a painted / multi-part 3MF)
        if not 0 <= int(i) <= n:
            raise OrcaError(f"filament id {i} is outside 0..{n}")
    outdir.mkdir(parents=True, exist_ok=True)

    proc = resolve_profile(root, vendor, "process", process)
    apply_overrides(proc, overrides, "process")
    proc["curr_bed_type"] = bed_type
    if flush_volumes is None:
        flush_volumes = [[flush_volume(colours[r], colours[c], flush_multiplier) for c in range(n)]
                         for r in range(n)]
    if len(flush_volumes) != n or any(len(r) != n for r in flush_volumes):
        raise OrcaError(f"flush_volumes must be a {n}x{n} matrix")
    matrix = [str(int(v)) for row in flush_volumes for v in row]
    # The matrix holds the final purge per change (the GUI stores it already multiplied), so the
    # multiplier is pinned to 1 to stop it being applied twice.
    flush_keys = {"flush_volumes_matrix": matrix, "flush_multiplier": "1"}
    proc.update(flush_keys)

    files = {}
    mach = resolve_profile(root, vendor, "machine", machine)
    mach.update(flush_keys)
    files["machine"] = outdir / "machine.json"
    files["machine"].write_text(json.dumps(mach, indent=1), encoding="utf-8")
    files["process"] = outdir / "process.json"
    files["process"].write_text(json.dumps(proc, indent=1), encoding="utf-8")
    fil_files = []
    for i, (name, col) in enumerate(zip(filaments, colours), 1):
        fil = resolve_profile(root, vendor, "filament", name)
        apply_overrides(fil, filament_overrides, "filament")
        # The CLI counts filaments by name: with one name for every slot it takes the plate for single-colour
        # and drops the prime tower without a word (OrcaSlicer.cpp, disable_wipe_tower_after_mapping).
        if (nth := filaments[:i].count(name)) > 1:
            fil["name"] = f"{fil['name']} #{nth}"
        fil["filament_colour"] = ["#" + col.strip().lstrip("#")[:6].upper()]
        f = outdir / f"filament{i}.json"
        f.write_text(json.dumps(fil, indent=1), encoding="utf-8")
        fil_files.append(f)
    for old in outdir.glob("*.gcode"):
        old.unlink()
    nat = lambda p: native_path(p, exe)  # noqa: E731
    argv = [str(exe),
            "--load-settings", f"{nat(files['machine'])};{nat(files['process'])}",
            "--load-filaments", ";".join(nat(f) for f in fil_files)]
    # A 3MF carries its own per-part filaments; the CLI refuses --load-filament-ids with one.
    if not any(m.suffix.lower() == ".3mf" for m in models):
        argv += ["--load-filament-ids", ",".join(str(int(i)) for i in filament_ids)]
    if orient:   # OrcaSlicer's own auto-orient (lay the part for fewer overhangs); runs after the transforms
        argv += ["--orient", "1"]
    if arrange:
        argv += ["--arrange", "1"]
    if on_line is not None:  # progress: the CLI prints nothing, but its debug log is flushed live
        argv += ["--debug", "4"]
    argv += ["--slice", str(plate), "--outputdir", nat(outdir)] + [nat(m) for m in models]
    res = _run_cli(argv, outdir, timeout, on_start, on_line)
    gcodes = sorted(outdir.glob("*.gcode"))
    if res.returncode != 0 or not gcodes:
        err = OrcaError(f"slice failed (exit {exit_code(res)}): {_failure_text(outdir, on_line is not None, res)}")
        err.outside_plate = _outside_plate(outdir, res)
        raise err
    text = gcodes[0].read_text(encoding="utf-8", errors="replace")
    # OrcaSlicer itself switches the tower off for one colour or by-object printing: that is no typo
    _check_applied(gcodes[0], {**{k: v for k, v in (overrides or {}).items() if k != "enable_prime_tower"},
                               "flush_volumes_matrix": ",".join(matrix)})
    swaps = tool_selects(text)
    return {"gcode": str(gcodes[0]), **gcode_stats(gcodes[0]), "tool_changes": swaps,
            "prime_tower": ";TYPE:Prime tower" in text, "prime_tower_g": prime_tower_grams(text),
            "flush_volumes_mm3": flush_volumes, "filament_ids": filament_ids,
            "argv": " ".join(argv[1:])}


def prime_tower_grams(gcode: str) -> float:
    """Filament in the prime tower itself (relative extrusion, as this printer's profiles have it). Purging out of the
    back happens with or without a tower and is not in here."""
    per_mm = [re.search(rf"^; {k} = (.+)$", gcode, re.M) for k in (r"filament used \[mm\]", r"total filament used \[g\]")]
    if ";TYPE:Prime tower" not in gcode or not all(per_mm):
        return 0.0
    mm = sum(float(x) for x in per_mm[0][1].split(","))
    used, at = 0.0, 0
    while (at := gcode.find(";TYPE:Prime tower", at)) >= 0:
        end = gcode.find("\n;TYPE:", at)
        end = len(gcode) if end < 0 else end
        used += sum(float(e) for e in re.findall(r"^G[123] [^;\n]*?\bE(-?[\d.]+)", gcode[at:end], re.M))
        at = end
    return round(used * float(per_mm[1][1]) / mm, 2) if mm else 0.0


def tool_selects(gcode: str) -> int:
    """Tool selections that change the tool (the first one included); a repeated T of the same tool is not a swap."""
    n, cur = 0, None
    for t in re.findall(r"^T(\d+)\s*$", gcode, re.M):
        if t != cur:
            n, cur = n + 1, t
    return n


def arrange_3mf(model: Path, vendor: str, machine: str, process: str, outdir: Path,
                timeout: int = 180, process_extra: dict | None = None) -> Path:
    """OrcaSlicer's own arrange without slicing: every item of `model` is arranged onto one plate and the
    result exported as a 3MF (`--arrange 1 --export-3mf`, about 3 s). Item positions come back in the true
    bed frame. Use a single-plate file."""
    exe = find_exe()
    root = profiles_root(exe)
    if not model.is_file():
        raise OrcaError(f"model not found: {model}")
    outdir.mkdir(parents=True, exist_ok=True)
    files = {"machine": outdir / "machine.json", "process": outdir / "process.json"}
    files["machine"].write_text(json.dumps(resolve_profile(root, vendor, "machine", machine), indent=1), encoding="utf-8")
    proc = {**resolve_profile(root, vendor, "process", process), **(process_extra or {})}   # supports widen the spacing
    files["process"].write_text(json.dumps(proc, indent=1), encoding="utf-8")
    dest = outdir / "arranged.3mf"
    dest.unlink(missing_ok=True)
    nat = lambda p: native_path(p, exe)  # noqa: E731
    argv = [str(exe), "--load-settings", f"{nat(files['machine'])};{nat(files['process'])}",
            "--arrange", "1", "--export-3mf", dest.name, "--outputdir", nat(outdir), nat(model)]
    res = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=outdir)
    if res.returncode != 0 or not dest.is_file():
        raise OrcaError(f"arrange failed (exit {exit_code(res)}): {_failure_text(outdir, False, res)}")
    return dest


def _read_stl(path: Path) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Binary or ASCII STL -> (unique vertices, triangles)."""
    import struct
    data = path.read_bytes()
    tris: list[tuple] = []
    n = struct.unpack_from("<I", data, 80)[0] if len(data) >= 84 else 0
    if len(data) == 84 + 50 * n:
        for i in range(n):
            v = struct.unpack_from("<9f", data, 84 + 50 * i + 12)
            tris.append((v[0:3], v[3:6], v[6:9]))
    else:
        pts = [tuple(map(float, m.groups())) for m in re.finditer(
            rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)]
        tris = [tuple(pts[i:i + 3]) for i in range(0, len(pts) - 2, 3)]
    if not tris:
        raise OrcaError(f"no triangles in {path.name}")
    index: dict = {}
    verts: list = []
    faces: list = []
    for t in tris:
        f = []
        for p in t:
            k = (round(p[0], 5), round(p[1], 5), round(p[2], 5))
            if k not in index:
                index[k] = len(verts)
                verts.append(k)
            f.append(index[k])
        if len(set(f)) == 3:
            faces.append(tuple(f))
    return verts, faces


def build_assembly_3mf(parts: list[Path], extruders: list[int], out: Path, name: str = "assembly") -> Path:
    """Pack several STLs into ONE object (one part per STL, positions kept) with a filament per
    part, in the Bambu/Orca 3MF layout, so stacked colours stay stacked when sliced."""
    import zipfile
    from xml.sax.saxutils import escape
    objs = []
    for i, p in enumerate(parts, 1):
        verts, faces = _read_stl(p)
        vx = "".join(f'<vertex x="{v[0]:.5f}" y="{v[1]:.5f}" z="{v[2]:.5f}"/>' for v in verts)
        tx = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in faces)
        objs.append(f'<object id="{i}" type="model"><mesh><vertices>{vx}</vertices>'
                    f'<triangles>{tx}</triangles></mesh></object>')
    top = len(parts) + 1
    comps = "".join(f'<component objectid="{i}"/>' for i in range(1, top))
    model = ('<?xml version="1.0" encoding="UTF-8"?>\n'
             '<model unit="millimeter" xml:lang="en-US" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
             'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">'
             '<metadata name="Application">BambuStudio-01.10.01.50</metadata>'
             '<metadata name="BambuStudio:3mfVersion">1</metadata><resources>'
             + "".join(objs) +
             f'<object id="{top}" type="model"><components>{comps}</components></object>'
             f'</resources><build><item objectid="{top}" printable="1"/></build></model>')
    partsx = "".join(
        f'<part id="{i}" subtype="normal_part"><metadata key="name" value="{escape(p.stem)}"/>'
        f'<metadata key="extruder" value="{int(e)}"/></part>'
        for i, (p, e) in enumerate(zip(parts, extruders), 1))
    settings = ('<?xml version="1.0" encoding="UTF-8"?>\n<config>'
                f'<object id="{top}"><metadata key="name" value="{escape(name)}"/>'
                f'<metadata key="extruder" value="{int(extruders[0])}"/>{partsx}</object></config>')
    ctypes = ('<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
              '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
              '<Default Extension="config" ContentType="text/xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel-1" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ctypes)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", model)
        z.writestr("Metadata/model_settings.config", settings)
    return out
