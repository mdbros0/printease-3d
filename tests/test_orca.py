import json
import os
import struct
import subprocess
from pathlib import Path

import pytest

from orcaslicer_mcp import orca


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def test_resolve_profile_merges_inheritance_child_wins(tmp_path):
    _write(tmp_path / "OrcaFilamentLibrary/filament/base.json",
           {"name": "base", "filament_type": ["PLA"], "filament_density": ["1.24"]})
    _write(tmp_path / "V/filament/mid.json",
           {"name": "mid", "inherits": "base", "filament_type": ["PETG"]})
    _write(tmp_path / "V/filament/leaf.json",
           {"name": "leaf", "inherits": "mid", "instantiation": "true"})
    p = orca.resolve_profile(tmp_path, "V", "filament", "leaf")
    assert p["name"] == "leaf"
    assert p["filament_type"] == ["PETG"]
    assert p["filament_density"] == ["1.24"]
    assert "inherits" not in p


def test_resolve_profile_missing_parent_raises(tmp_path):
    _write(tmp_path / "V/process/a.json", {"name": "a", "inherits": "nope"})
    with pytest.raises(orca.OrcaError, match="nope"):
        orca.resolve_profile(tmp_path, "V", "process", "a")


def test_list_profiles_only_selectable(tmp_path):
    _write(tmp_path / "V/process/a.json", {"name": "0.20mm A", "instantiation": "true"})
    _write(tmp_path / "V/process/b.json", {"name": "common", "instantiation": "false"})
    assert orca.list_profiles(tmp_path, "V", "process") == ["0.20mm A"]


def test_gcode_stats(tmp_path):
    g = tmp_path / "x.gcode"
    g.write_text("; total layer number: 100\n; max_z_height: 20.00\n"
                 "; filament used [mm] = 1800.70\n; total filament used [g] = 5.41\n"
                 "; estimated printing time (normal mode) = 25m 3s\n; filament_type = PETG\n")
    s = orca.gcode_stats(g)
    assert s == {"layers": "100", "max_z_mm": "20.00", "filament_mm": "1800.70",
                 "filament_g": "5.41", "estimated_time": "25m 3s", "filament_type": "PETG"}


def _cube(path: Path, a: float = 20) -> None:
    v = [(x, y, z) for x in (0, a) for y in (0, a) for z in (0, a)]
    f = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
         (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    with open(path, "wb") as o:
        o.write(b"\0" * 80 + struct.pack("<I", len(f)))
        for t in f:
            o.write(struct.pack("<3f", 0, 0, 0) + b"".join(struct.pack("<3f", *v[i]) for i in t) + b"\0\0")


@pytest.mark.skipif(not os.environ.get("ORCASLICER_PATH"), reason="needs a real OrcaSlicer")
def test_slice_real_cube_elegoo_centauri_carbon(tmp_path):
    _cube(tmp_path / "cube.stl")
    r = orca.slice_model(tmp_path / "cube.stl", "Elegoo", "Elegoo Centauri Carbon 0.4 nozzle",
                         "0.20mm Standard @Elegoo CC 0.4 nozzle", "Elegoo PETG @ECC",
                         tmp_path / "out", {"sparse_infill_density": "40%"})
    assert r["filament_type"] == "PETG"
    assert float(r["filament_g"]) > 0
    assert r["layers"] == "100"
    gcode = Path(r["gcode"]).read_text()
    assert "; sparse_infill_density = 40%" in gcode
    # default bed type is textured PEI: PETG bed at 70 C, not the cool-plate fallback
    assert "; curr_bed_type = Textured PEI Plate" in gcode
    assert "M190 S35" not in gcode


def test_server_registers_tools():
    import asyncio

    from orcaslicer_mcp import server
    names = {t.name for t in asyncio.run(server.mcp.list_tools())}
    assert names == {"slicer_info", "list_profiles", "slice_model", "slice_multicolor", "gcode_stats",
                     "printer_info", "upload_to_printer", "send_slice_to_printer", "get_profile", "save_filament_calibration",
                     "printer_status", "printer_files", "start_print",
                     "library_add_model", "library_set_suggested_settings", "library_list_models"}


def test_tool_errors_reach_the_client(monkeypatch):
    import asyncio

    from mcp.server.mcpserver.exceptions import ToolError

    from orcaslicer_mcp import server
    monkeypatch.delenv("ELEGOO_HOST", raising=False)
    with pytest.raises(ToolError, match="ELEGOO_HOST"):
        asyncio.run(server.mcp.call_tool("printer_info", {}))


def test_overrides_keep_profile_shape_and_typos_are_caught_in_gcode(tmp_path):
    fil = {"nozzle_temperature": ["250"], "fan_max_speed": ["40"]}
    orca.apply_overrides(fil, {"nozzle_temperature": 245}, "filament")
    assert fil["nozzle_temperature"] == ["245"]
    proc = {"wall_loops": "2"}
    orca.apply_overrides(proc, {"wall_loops": 6, "fuzzy_skin": "external"}, "process")
    assert proc == {"wall_loops": "6", "fuzzy_skin": "external"}
    g = tmp_path / "x.gcode"
    g.write_text("; wall_loops = 6\n; nozzle_temperature = 245,245\n")
    orca._check_applied(g, {"wall_loops": 6, "nozzle_temperature": 245})
    with pytest.raises(orca.OrcaError, match="wal_loops"):
        orca._check_applied(g, {"wal_loops": 6})


MACHINE = "Elegoo Centauri Carbon 2 0.4 nozzle"
PROCESS = "0.20 Balanced – PrintEase"
FILAMENT = "Elegoo PLA @ECC2"


class _FakeCli:
    argv: list[str] = []


@pytest.fixture
def fake_cli(tmp_path, monkeypatch):
    root = tmp_path / "profiles"
    _write(root / "Elegoo/machine/m.json", {"name": MACHINE, "instantiation": "true"})
    _write(root / "Elegoo/process/p.json", {"name": PROCESS, "instantiation": "true"})
    _write(root / "Elegoo/filament/f.json", {"name": FILAMENT, "instantiation": "true"})
    fake = _FakeCli()

    def run(argv, cwd=None, **kw):
        import subprocess
        fake.argv = list(argv)
        matrix = json.loads((Path(cwd) / "process.json").read_text())["flush_volumes_matrix"]
        (Path(cwd) / "plate_1.gcode").write_text(
            "; total filament used [g] = 1.00\n; flush_volumes_matrix = " + ",".join(matrix) + "\n")
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(orca, "find_exe", lambda: Path("orca-slicer"))
    monkeypatch.setattr(orca, "profiles_root", lambda exe: root)
    monkeypatch.setattr(orca.subprocess, "run", run)
    return fake


@pytest.fixture
def model_3mf(tmp_path):
    p = tmp_path / "m.3mf"
    p.write_bytes(b"PK")
    return p


def test_slice_multicolor_passes_plate(tmp_path, fake_cli, model_3mf):
    orca.slice_multicolor([model_3mf], [0], "Elegoo", MACHINE, PROCESS, [FILAMENT], ["#FFFFFF"],
                          tmp_path / "out", arrange=False, plate=3)
    argv = fake_cli.argv
    assert argv[argv.index("--slice") + 1] == "3"
    assert "--arrange" not in argv


def test_slice_multicolor_rejects_plate_zero(tmp_path, fake_cli, model_3mf):
    with pytest.raises(orca.OrcaError, match="plate"):
        orca.slice_multicolor([model_3mf], [0], "Elegoo", MACHINE, PROCESS, [FILAMENT], ["#FFFFFF"],
                              tmp_path / "out", plate=0)


def test_gcode_stats_per_tool_grams(tmp_path):
    g = tmp_path / "a.gcode"
    g.write_text("; filament used [g] = 1.50, 0.00, 12.25\n; total filament used [g] = 13.75\n")
    assert orca.gcode_stats(g)["filament_g_per_tool"] == [1.5, 0.0, 12.25]


def test_run_cli_tails_debug_log_and_hands_over_process(tmp_path):
    import sys
    code = ("import time\nf = open('00000.log', 'w')\n"
            "for p in (5, 40, 80):\n"
            "    f.write(f'x percent={p}, message=m' + chr(10)); f.flush(); time.sleep(0.15)\n")
    lines, procs = [], []
    res = orca._run_cli([sys.executable, "-c", code], tmp_path, 30, procs.append, lines.append)
    assert res.returncode == 0 and len(procs) == 1
    assert [ln.split()[1] for ln in lines] == ["percent=5,", "percent=40,", "percent=80,"]


def test_run_cli_can_be_killed(tmp_path):
    import sys
    import threading
    import time
    procs = []
    threading.Timer(0.3, lambda: orca.kill_process_tree(procs[0])).start()
    t = time.time()
    res = orca._run_cli([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, 60, procs.append)
    assert res.returncode != 0 and time.time() - t < 10


def test_failure_text_trims_the_debug_log(tmp_path):
    (tmp_path / "00000.log").write_text("noise\n" * 5000 + "object partly inside the bed\n")
    (tmp_path / "00001.log").write_text("real reason")
    msg = orca._failure_text(tmp_path, True, subprocess.CompletedProcess([], 1, "", ""))
    assert msg.startswith("real reason") and "partly inside" in msg and len(msg) < 1700
    assert "noise" not in msg


def test_failure_text_explains_path_conflicts(tmp_path):
    (tmp_path / "00000.log").write_text("can not find key Elegoo Centauri Carbon 2 in the file\n"
                                        "gcode path conflicts found between Hammer.stl and Striker.stl\nplate 1: found slicing result conflict!\n")
    msg = orca._failure_text(tmp_path, True, subprocess.CompletedProcess([], -101, "", ""))
    assert msg.startswith("Hammer and Striker are too close together")
    assert "can not find key" not in msg


def test_slice_multicolor_adds_debug_only_for_progress(tmp_path, fake_cli, model_3mf, monkeypatch):
    import subprocess as sp
    orca.slice_multicolor([model_3mf], [0], "Elegoo", MACHINE, PROCESS, [FILAMENT], ["#FFFFFF"],
                          tmp_path / "out", arrange=False)
    assert "--debug" not in fake_cli.argv
    seen = {}

    def fake_run_cli(argv, cwd, timeout, on_start=None, on_line=None):
        seen["argv"] = argv
        (cwd / "plate_1.gcode").write_text("; total filament used [g] = 1.00\n; flush_volumes_matrix = 0\n")
        return sp.CompletedProcess(argv, 0, "", "")
    monkeypatch.setattr(orca, "_run_cli", fake_run_cli)
    orca.slice_multicolor([model_3mf], [0], "Elegoo", MACHINE, PROCESS, [FILAMENT], ["#FFFFFF"],
                          tmp_path / "out", arrange=False, on_line=lambda s: None)
    argv = seen["argv"]
    assert argv[argv.index("--debug") + 1] == "4" and argv.index("--debug") < argv.index("--slice")


def test_slice_multicolor_orient_flag(tmp_path, fake_cli, model_3mf):
    orca.slice_multicolor([model_3mf], [0], "Elegoo", MACHINE, PROCESS, [FILAMENT], ["#FFFFFF"],
                          tmp_path / "out", arrange=False)
    assert "--orient" not in fake_cli.argv
    orca.slice_multicolor([model_3mf], [0], "Elegoo", MACHINE, PROCESS, [FILAMENT], ["#FFFFFF"],
                          tmp_path / "out", arrange=True, orient=True)
    argv = fake_cli.argv
    assert argv[argv.index("--orient") + 1] == "1" and argv.index("--orient") < argv.index("--slice")


def test_tool_selects_ignore_a_repeated_tool():
    # the CC2 start G-code selects T0 twice; one real swap to T1 follows
    assert orca.tool_selects("T0\nG1 X1\nT0\nG1 X2\nT1\nG1\nT1\n") == 2
    assert orca.tool_selects("G1 X1\n") == 0


def test_exit_code_50_says_that_nothing_fits(tmp_path):
    """The log only had a harmless "can not find key" line, which used to be shown as the reason."""
    (tmp_path / "00000.log").write_text("[error] can not find key Elegoo Centauri Carbon 2 in the file\n")
    res = subprocess.CompletedProcess([], 4294967246, "", "")
    assert orca.exit_code(res) == -50 and orca._outside_plate(tmp_path, res)
    assert "tap Arrange" in orca._failure_text(tmp_path, True, res)
    other = subprocess.CompletedProcess([], 4294967196, "", "slicer says no")
    assert orca.exit_code(other) == -100 and not orca._outside_plate(tmp_path, other)
    assert "slicer says no" in orca._failure_text(tmp_path, True, other)
