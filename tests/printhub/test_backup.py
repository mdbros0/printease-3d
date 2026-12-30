import asyncio
import sqlite3
from datetime import datetime

import pytest

from printhub import backup
from printhub.db import open_db


def test_backup_is_a_complete_copy_while_the_database_is_open(tmp_path):
    db = open_db(tmp_path / "printhub.db")
    db.execute("insert into settings (k, v) values ('a', '1')")   # still in the WAL
    dest = backup.backup(tmp_path / "printhub.db", tmp_path / "backups", "2026-12-23")
    copy = sqlite3.connect(dest)
    assert copy.execute("select v from settings where k='a'").fetchone() == ("1",)
    copy.close()
    assert [p.name for p in (tmp_path / "backups").iterdir()] == ["printhub-2026-12-23.db"]
    db.close()


def test_keeps_the_newest_and_leaves_other_files_alone(tmp_path):
    open_db(tmp_path / "printhub.db").close()
    folder = tmp_path / "backups"
    folder.mkdir()
    (folder / "printhub-mine.db").write_text("x")
    for d in range(1, 6):
        backup.backup(tmp_path / "printhub.db", folder, f"2026-12-0{d}", keep=3)
    assert [p.name for p in backup.existing(folder)] == [f"printhub-2026-12-0{d}.db" for d in (3, 4, 5)]
    assert (folder / "printhub-mine.db").exists()


def test_a_failed_backup_leaves_the_last_good_one(tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    (folder / "printhub-2026-12-22.db").write_text("good")
    (tmp_path / "printhub.db").write_text("this is not a database, just some text" * 50)
    with pytest.raises(sqlite3.DatabaseError):
        backup.backup(tmp_path / "printhub.db", folder, "2026-12-23", keep=1)
    assert [p.name for p in folder.iterdir()] == ["printhub-2026-12-22.db"]


def test_due_once_a_day_after_three(tmp_path):
    assert not backup.due(tmp_path, datetime(2026, 12, 23, 2, 59))
    assert backup.due(tmp_path, datetime(2026, 12, 23, 3, 0))
    assert backup.due(tmp_path, datetime(2026, 12, 23, 18, 0))   # off at night: caught up later
    (tmp_path / "printhub-2026-12-23.db").write_text("")
    assert not backup.due(tmp_path, datetime(2026, 12, 23, 18, 0))


def test_run_survives_a_failure(tmp_path, monkeypatch):
    calls = []

    def fail(*a):
        calls.append(a)
        raise OSError("disk full")

    monkeypatch.setattr(backup, "backup", fail)
    monkeypatch.setattr(backup, "due", lambda *a: True)

    async def go():
        t = asyncio.create_task(backup.run(tmp_path / "x.db", tmp_path, delay_s=0, every_s=0.01))
        while len(calls) < 2:
            await asyncio.sleep(0.01)
        assert not t.done()
        t.cancel()

    asyncio.run(asyncio.wait_for(go(), 10))
