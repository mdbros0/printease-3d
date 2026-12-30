"""SQLite storage: audit log of every control action, push subscriptions, settings, sessions."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

SECRET_KEYS = {"token", "password", "pin", "access_code", "secret"}

TABLES = {
    "actions": """create table if not exists actions (
        id integer primary key autoincrement, ts text not null, action text not null,
        params_json text not null, source text not null, ok integer not null, error text)""",
    "push_subs": """create table if not exists push_subs (
        endpoint text primary key, keys_json text not null, created text not null)""",
    "settings": "create table if not exists settings (k text primary key, v text not null)",
    "sessions": """create table if not exists sessions (
        token_hash text primary key, created text not null, last_seen text not null)""",
    "models": """create table if not exists models (
        id text primary key, name text not null, source text not null, source_url text,
        sha256 text not null unique, ext text not null, created text not null, status text not null,
        error text, info_json text, suggested_json text, notes text)""",
    "slices": """create table if not exists slices (
        id text primary key, model_id text not null, plate integer not null, settings_json text not null,
        status text not null, error text, stats_json text, tool_trays_json text,
        layout_changed integer default 0, printer_filename text, created text not null, finished text)""",
    "prints": """create table if not exists prints (
        id integer primary key autoincrement, slice_id text, printer_filename text not null,
        started text not null, ended text, result text not null, progress integer, slot_map_json text,
        trays_seen_json text, used_mm real default 0, grams_json text,
        deduction text not null default 'none', snapshots_json text)""",
    "print_outcomes": """create table if not exists print_outcomes (
        print_id integer primary key, outcome text not null check (outcome in ('good','problem')),
        tags_json text not null default '[]', note text not null default '', updated text not null)""",
    "maintenance": """create table if not exists maintenance (
        id integer primary key, name text not null, interval_h real not null, done_at_h real not null,
        done_on text not null default '', builtin integer not null default 0, notified integer not null default 0)""",
    "projects": """create table if not exists projects (
        id integer primary key, name text not null, notes text not null default '', created text not null)""",
    "project_items": """create table if not exists project_items (
        id integer primary key, project_id integer not null, model_id text not null, plate integer not null,
        position integer not null, copies integer not null default 1, added text not null)""",
    "queue": """create table if not exists queue (
        id integer primary key, position integer not null, slice_id text, filename text, slot_map_json text not null,
        timelapse integer not null default 0, bed_level integer not null default 1, label text not null, added text not null)""",
    "scheduled": """create table if not exists scheduled (
        id integer primary key, payload_json text not null, start_at text not null, finish_at text,
        state text not null check (state in ('waiting','started','cancelled','failed')), reason text not null default '',
        created text not null, reminded integer not null default 0, after_print integer not null default 0)""",
    "calibration_log": """create table if not exists calibration_log (
        id integer primary key, filament text not null, key text not null, value real not null,
        note text not null default '', on_date text not null)""",
    "spool_prices":"""create table if not exists spool_prices (spool_id integer primary key, price real not null)""",
    "print_costs": """create table if not exists print_costs (
        print_id integer primary key, filament real not null, energy real not null,
        estimate integer not null, currency text not null)""",
    "print_estimates": """create table if not exists print_estimates (print_id integer primary key, seconds integer not null)""",
    "spools": """create table if not exists spools (
        id integer primary key autoincrement, name text not null, material text not null,
        colour text not null, start_g real not null, remaining_g real not null,
        tray_id integer unique, archived integer not null default 0, created text not null)""",
    "setting_presets": """create table if not exists setting_presets (
        id integer primary key autoincrement, name text not null unique, process text not null,
        overrides_json text not null, created text not null)""",
    "plate_setups": """create table if not exists plate_setups (
        model_id text not null, plate integer not null, setup_json text not null, updated text not null,
        primary key (model_id, plate))""",
    "shares": """create table if not exists shares (
        token text primary key, duration text not null, expires real not null, filename text,
        ended integer not null default 0)""",
    "combined": """create table if not exists combined (
        model_id text primary key, sources_json text not null)""",
    "telemetry": """create table if not exists telemetry (
        ts integer primary key, nozzle real, nozzle_target real, bed real, bed_target real,
        chamber real, progress integer, layer integer, state text)""",
}


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class _Rows:
    """A finished query: rows already fetched, so no cursor outlives the lock."""

    def __init__(self, cur: sqlite3.Cursor) -> None:
        self._rows = cur.fetchall()
        self._i = 0
        self.lastrowid = cur.lastrowid
        self.rowcount = cur.rowcount

    def fetchone(self):
        if self._i >= len(self._rows):
            return None
        self._i += 1
        return self._rows[self._i - 1]

    def fetchall(self) -> list:
        rest, self._i = self._rows[self._i:], len(self._rows)
        return rest

    def __iter__(self):
        return iter(self.fetchall())


class LockedConnection(sqlite3.Connection):
    """One connection shared by the asyncio loop and worker threads. Python's sqlite3 does not
    make concurrent use of one connection safe: it raised 'bad parameter or other API misuse'
    and can kill the process outright (PrintEase 3D once stopped with nothing in the log). Every
    statement runs under one lock and returns its rows fully fetched."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._lock = threading.RLock()

    def execute(self, sql: str, params=(), /):  # type: ignore[override]
        with self._lock:
            return _Rows(super().execute(sql, params))

    def executemany(self, sql: str, seq, /):  # type: ignore[override]
        with self._lock:
            return _Rows(super().executemany(sql, seq))

    def close(self) -> None:
        with self._lock:
            super().close()


def open_db(path: Path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None,
                           factory=LockedConnection)
    conn.execute("pragma journal_mode=wal")
    for ddl in TABLES.values():
        conn.execute(ddl)
    return conn


def _scrub(obj):
    if isinstance(obj, dict):
        return {k: _scrub(v) for k, v in obj.items() if str(k).lower() not in SECRET_KEYS}
    if isinstance(obj, list):
        return [_scrub(v) for v in obj]
    return obj


def log_action(conn: sqlite3.Connection, action: str, params: dict, source: str, ok: bool,
               error: str | None = None) -> None:
    conn.execute("insert into actions (ts, action, params_json, source, ok, error) values (?,?,?,?,?,?)",
                 (now_iso(), action, json.dumps(_scrub(params or {}), default=str), source, int(ok), error))


def recent_actions(conn: sqlite3.Connection, limit: int = 50) -> list[dict]:
    rows = conn.execute("select id, ts, action, params_json, source, ok, error from actions "
                        "order by id desc limit ?", (limit,)).fetchall()
    return [{"id": r[0], "ts": r[1], "action": r[2], "params": json.loads(r[3]), "source": r[4],
             "ok": bool(r[5]), "error": r[6]} for r in rows]
