"""Builds a finished print's timelapse video by itself.

With the Timelapse option on, the CC2 records raw frames during the print but only renders the MP4 when someone
presses Export on its screen. Method 1051 renders it over the LAN (docs/cc2-protocol.md), so once a print has ended and the
printer is idle again PrintEase 3D sends it for that print's entry. Every send goes through the safety Gate (audited), never
during a print, and at most once per entry: a render removes the frames, so there is nothing to render twice."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

log = logging.getLogger("printhub.timelapse")
MATCH_WINDOW_S = 600
_tasks: set[asyncio.Task] = set()


def _seconds(v: Any) -> float | None:
    if not isinstance(v, (int, float)):
        return None
    return v / 1000 if v > 1e11 else float(v)


async def _entries(link) -> list[dict]:
    r = await link.request(1036, {})
    return [t for t in (r.get("history_task_list") or []) if isinstance(t, dict)]


def find_entry(entries: list[dict], filename: str, started_epoch: float | None) -> dict | None:
    """The history entry of this print: same G-code name, begun within ten minutes of when PrintEase 3D saw it start."""
    best = None
    for t in entries:
        b = _seconds(t.get("begin_time"))
        if t.get("task_name") != filename or b is None:
            continue
        gap = abs(b - started_epoch) if started_epoch is not None else 0.0
        if gap <= MATCH_WINDOW_S and (best is None or gap < best[0]):
            best = (gap, t)
    return best[1] if best else None


async def render_for(state, row: dict, *, sleep=asyncio.sleep, tries: int = 6, wait_s: float = 10.0) -> str:
    """Render the timelapse of one finished print row. Returns what happened (for the log and the tests)."""
    from datetime import datetime
    if row.get("result") != "completed":
        return "not a completed print"
    for _ in range(60):                                     # up to 5 min for the printer to settle to idle
        if state.link.state.online and state.link.state.state == "idle":
            break
        await sleep(5)
    else:
        return "printer not idle"
    try:
        started = datetime.fromisoformat(row["started"]).timestamp()
    except (TypeError, ValueError, KeyError):
        started = None
    entry = None
    for _ in range(tries):                                  # the entry can appear a few seconds after the print ends
        entry = find_entry(await _entries(state.link), row.get("printer_filename") or "", started)
        if entry:
            break
        await sleep(wait_s)
    if entry is None:
        return "no history entry"
    url = entry.get("time_lapse_video_url") or ""
    if entry.get("time_lapse_video_status") != 1 or not url.startswith("picture/"):
        return "nothing to render"
    await state.gate.run("render_timelapse", {"url": url}, "auto")
    return "render requested"


async def catch_up(state, *, sleep=asyncio.sleep, now=None) -> list[str]:
    """After a restart: render the timelapse of a print that finished in the last 24 hours while nobody was watching
    (PrintEase 3D was down at its end). Each print is rendered at most once because a render removes its frames."""
    from datetime import datetime, timedelta
    now = now or datetime.now().astimezone()
    for _ in range(60):                                     # wait for the printer link to come up
        if state.link.state.online:
            break
        await sleep(5)
    out = []
    rows = state.db.execute("select id, printer_filename, started, ended from prints where result='completed' "
                            "order by id desc limit 5").fetchall()
    for pid, fn, started, ended in rows:
        try:
            if now - datetime.fromisoformat(ended) > timedelta(hours=24):
                continue
        except (TypeError, ValueError):
            continue
        out.append(await render_for(state, {"result": "completed", "printer_filename": fn, "started": started}, sleep=sleep, tries=1))
    return out


def schedule(state):
    """The on_finished callback: render in the background so the recorder is never held up."""
    async def on_finished(row: dict) -> None:
        async def go() -> None:
            try:
                log.info("timelapse for %s: %s", row.get("printer_filename"), await render_for(state, row))
            except Exception:  # noqa: BLE001 - a failed render is only logged; the Export button still works
                log.warning("could not render the timelapse", exc_info=True)
        t = asyncio.create_task(go())
        _tasks.add(t)
        t.add_done_callback(_tasks.discard)
    return on_finished
