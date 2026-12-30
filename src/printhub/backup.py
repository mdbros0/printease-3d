"""A copy of the database every night: `<data>/backups/printhub-YYYY-MM-DD.db`, the newest 14 kept.

SQLite's own online backup, so it is safe while PrintEase 3D writes. A day the computer was off at night
is caught up at the next start. The copies stay on this computer, beside the database, and hold what it
holds: never share them."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

KEEP = 14
HOUR = 3                 # not before 3 am
CHECK_EVERY_S = 1800.0
START_DELAY_S = 60.0     # let the app come up first
_NAME = re.compile(r"printhub-\d{4}-\d{2}-\d{2}\.db")


def existing(folder: Path) -> list[Path]:
    """The nightly copies, oldest first. Any other file in the folder is not ours and never touched."""
    return sorted(p for p in Path(folder).glob("printhub-*.db") if _NAME.fullmatch(p.name))


def backup(db_path: Path, folder: Path, day: str, keep: int = KEEP) -> Path:
    """Copy the database to `folder`, check the copy, then drop copies past the newest `keep`."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"printhub-{day}.db"
    tmp = folder / f"{dest.name}.tmp"
    tmp.unlink(missing_ok=True)
    try:
        with contextlib.closing(sqlite3.connect(db_path)) as src, contextlib.closing(sqlite3.connect(tmp)) as out:
            src.backup(out)
            out.execute("pragma journal_mode=delete")   # one plain file, no -wal beside it
            if (result := out.execute("pragma quick_check").fetchone()[0]) != "ok":
                raise sqlite3.DatabaseError(f"the copy is damaged: {result}")
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    for old in existing(folder)[:-keep]:
        try:
            old.unlink()
        except OSError as e:
            log.warning("could not remove the old backup %s: %s", old.name, e)
    return dest


def due(folder: Path, now: datetime) -> bool:
    """True once a day, from 3 am on, until that day's copy exists."""
    return now.hour >= HOUR and not (Path(folder) / f"printhub-{now:%Y-%m-%d}.db").exists()


async def run(db_path: Path, folder: Path, delay_s: float = START_DELAY_S, every_s: float = CHECK_EVERY_S) -> None:
    await asyncio.sleep(delay_s)
    while True:
        now = datetime.now()
        if due(folder, now):
            try:
                dest = await asyncio.to_thread(backup, db_path, folder, f"{now:%Y-%m-%d}")
                log.info("database backed up to %s", dest.name)
            except Exception:  # noqa: BLE001 - a failed backup is retried and must never stop PrintEase 3D
                log.warning("could not back up the database", exc_info=True)
        await asyncio.sleep(every_s)
