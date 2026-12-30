"""Real OrcaSlicer: each travel and infill switch, flipped, reaches the G-code (slices only, no printer)."""
from pathlib import Path

import pytest

from orcaslicer_mcp import orca
from printhub.library.settings_spec import normalize, preset_values
from printhub.library.slicing import SliceRequest, plan_tools
from printhub.library.threemf import read_stl
from printhub.library.worker import run_slice

CUBE = Path(__file__).resolve().parents[2] / "test-models" / "cube20.stl"
P = "0.20 Balanced – PrintEase"


def _have_orca() -> bool:
    try:
        orca.find_exe()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _have_orca(), reason="needs OrcaSlicer")
@pytest.mark.parametrize("key", ["reduce_infill_retraction", "infill_combination", "reduce_crossing_wall"])
def test_flipped_switch_is_in_the_gcode(key, tmp_path):
    flipped = not preset_values(P)[key]
    info = read_stl(CUBE)
    plan = plan_tools(info, info.plate(1), {1: 0}, [])
    r = run_slice(CUBE, info, SliceRequest(1, P, normalize({key: flipped}), {1: 0}), plan, tmp_path / "out")
    assert f"; {key} = {int(flipped)}" in Path(r["gcode"]).read_text(encoding="utf-8").splitlines()
