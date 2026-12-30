"""Real OrcaSlicer on the spike model; slices only (never touches the printer)."""
from pathlib import Path

import pytest

from orcaslicer_mcp import orca
from printhub.library.slicing import SliceRequest, plan_tools
from printhub.library.threemf import read_3mf
from printhub.library.worker import run_slice

MODEL = Path(__file__).resolve().parents[2] / "models" / "spike3mf" / "soapdish_box_base_lid.3mf"


def _have_orca() -> bool:
    try:
        orca.find_exe()
        return True
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(not (_have_orca() and MODEL.is_file()),
                                reason="needs OrcaSlicer and models/spike3mf/soapdish_box_base_lid.3mf")


def _go(tmp_path, slots):
    info = read_3mf(MODEL)
    plate = info.plate(1)
    plan = plan_tools(info, plate, slots, [])
    req = SliceRequest(1, "0.20 Balanced – PrintEase", {}, slots)
    return run_slice(MODEL, info, req, plan, tmp_path / "out")


def test_two_tools(tmp_path):
    info = read_3mf(MODEL)
    colours = sorted(set(info.plate(1).colours))
    assert len(colours) >= 2
    r = _go(tmp_path, {c: i for i, c in enumerate(colours)})
    assert r["tool_changes"] > 0
    assert len(r["filament_g_per_tool"]) >= 2 and all(g > 0 for g in r["filament_g_per_tool"])


def test_merged_to_one_tray(tmp_path):
    colours = sorted(set(read_3mf(MODEL).plate(1).colours))
    r = _go(tmp_path, {c: 0 for c in colours})
    assert r["tool_changes"] == 0
    assert sum(r["filament_g_per_tool"]) == pytest.approx(137.5, abs=8)
