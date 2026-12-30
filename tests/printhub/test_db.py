import json
from datetime import datetime

from printhub.db import TABLES, log_action, open_db, recent_actions


def test_schema_created_and_idempotent_on_reopen(tmp_path):
    p = tmp_path / "sub" / "printhub.db"
    c = open_db(p)
    log_action(c, "light", {"on": True}, "app", True)
    c.close()
    c = open_db(p)  # reopen: no error, data kept
    names = {r[0] for r in c.execute("select name from sqlite_master where type='table'")}
    assert set(TABLES) <= names
    assert {"actions", "push_subs", "settings", "sessions"} <= names
    assert len(recent_actions(c, 10)) == 1


def test_log_action_round_trip_newest_first(tmp_path):
    c = open_db(tmp_path / "db")
    log_action(c, "light", {"on": True}, "app", True)
    log_action(c, "temps", {"nozzle": 301}, "mcp", False, error="over the 300 C cap")
    rows = recent_actions(c, 10)
    assert [r["action"] for r in rows] == ["temps", "light"]
    assert rows[0] == {**rows[0], "params": {"nozzle": 301}, "source": "mcp", "ok": False,
                       "error": "over the 300 C cap"}
    assert rows[1]["ok"] is True and rows[1]["error"] is None
    assert datetime.fromisoformat(rows[0]["ts"]).tzinfo is not None
    assert len(recent_actions(c, 1)) == 1


def test_secrets_never_stored(tmp_path):
    c = open_db(tmp_path / "db")
    log_action(c, "login", {"pin": "1234", "token": "t", "password": "p", "Access_Code": "x",
                            "nested": {"token": "t2", "ok": 1}, "list": [{"password": "p2"}], "keep": 5},
               "app", True)
    raw = c.execute("select params_json from actions").fetchone()[0]
    for secret in ("1234", '"t"', "t2", '"p"', "p2", '"x"'):
        assert secret not in raw
    assert json.loads(raw) == {"nested": {"ok": 1}, "list": [{}], "keep": 5}


def test_unserialisable_params_do_not_break_logging(tmp_path):
    c = open_db(tmp_path / "db")
    log_action(c, "odd", {"when": datetime(2026, 1, 1)}, "app", True)
    assert recent_actions(c, 1)[0]["params"] == {"when": "2026-01-01 00:00:00"}


def test_shared_connection_survives_many_threads(tmp_path):
    """One connection is shared by the event loop and worker threads; concurrent use must not
    raise 'bad parameter or other API misuse' (the error seen before PrintEase 3D died silently)."""
    import threading

    conn = open_db(tmp_path / "printhub.db")
    errors: list[BaseException] = []

    def work(n: int) -> None:
        try:
            for i in range(200):
                log_action(conn, "light", {"i": i, "t": n}, "app", True)
                conn.execute("select count(*) from actions").fetchone()
                recent_actions(conn, 5)
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert conn.execute("select count(*) from actions").fetchone()[0] == 8 * 200
