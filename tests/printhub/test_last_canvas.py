"""The slots as last read, for when the printer is off (Dec 19): scheduling and slicing need them."""
from dataclasses import replace

from printhub.cc2.state import LastCanvas, PrinterState, Slot

from fakes import IDLE

SLOTS = [Slot(0, 0, "PLA", "Elegoo PLA", "#FFFFFF", 1), Slot(0, 1, "PLA", "Elegoo PLA", "#000000", 1)]
ON = replace(IDLE, canvas=SLOTS)


def test_an_offline_printer_shows_the_slots_last_seen(tmp_path):
    last = LastCanvas(tmp_path)
    assert last.fill(ON, now="2026-12-19T10:00:00") == ON  # live slots pass through untouched
    off = last.fill(PrinterState.offline(), now="2026-12-19T10:05:00")
    assert off.online is False and off.canvas == SLOTS and off.canvas_seen == "2026-12-19T10:00:00"


def test_the_slots_survive_a_restart(tmp_path):
    LastCanvas(tmp_path).fill(ON, now="2026-12-19T10:00:00")
    off = LastCanvas(tmp_path).fill(PrinterState.offline(), now="2026-12-19T11:00:00")
    assert off.canvas == SLOTS and off.canvas_seen == "2026-12-19T10:00:00"


def test_nothing_known_stays_empty_and_a_bad_file_is_ignored(tmp_path):
    assert LastCanvas(tmp_path).fill(PrinterState.offline()).canvas == []
    (tmp_path / "last_canvas.json").write_text("{nope")
    assert LastCanvas(tmp_path).fill(PrinterState.offline()).canvas == []


def test_an_online_printer_with_no_slots_read_yet_is_not_filled(tmp_path):
    last = LastCanvas(tmp_path)
    last.fill(ON, now="2026-12-19T10:00:00")
    unread = replace(IDLE, canvas=[])
    assert last.fill(unread).canvas == [] and last.fill(unread).canvas_seen is None
