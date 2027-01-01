"""Saved presets (named override sets) and per-plate saved setups."""

from __future__ import annotations

import json

from printhub.db import now_iso
from printhub.library.part_settings import read_choice
from printhub.library.settings_spec import normalize

SETUP_KEYS = {"process", "overrides", "slots", "colour_mode", "single_slot", "parts", "bed_level", "plate_type", "orient", "profiles", "use_designer", "keep_support_marks",
              "use_part_settings", "part_settings"}


class DuplicateName(ValueError):
    pass


class Presets:
    def __init__(self, db) -> None:
        self.db = db

    @staticmethod
    def _row(r) -> dict:
        return {"id": r[0], "name": r[1], "process": r[2], "overrides": json.loads(r[3]), "created": r[4]}

    def get(self, preset_id: int) -> dict | None:
        r = self.db.execute("select id, name, process, overrides_json, created from setting_presets "
                            "where id=?", (preset_id,)).fetchone()
        return self._row(r) if r else None

    def list(self) -> list[dict]:
        return [self._row(r) for r in self.db.execute(
            "select id, name, process, overrides_json, created from setting_presets order by name collate nocase")]

    @staticmethod
    def _name(name) -> str:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("a preset needs a name")
        return name.strip()

    def create(self, name: str, process: str, overrides: dict) -> dict:
        name = self._name(name)
        if not isinstance(process, str) or not process.strip():
            raise ValueError("process must be a non-empty string")
        ov = normalize(overrides or {})
        try:
            cur = self.db.execute("insert into setting_presets (name, process, overrides_json, created) "
                                  "values (?,?,?,?)", (name, process, json.dumps(ov), now_iso()))
        except Exception as e:  # sqlite3.IntegrityError, unique name
            if "unique" in str(e).lower():
                raise DuplicateName(f"a preset called {name} already exists") from e
            raise
        return self.get(cur.lastrowid)  # type: ignore[arg-type]

    def rename(self, preset_id: int, name: str) -> dict | None:
        name = self._name(name)
        try:
            cur = self.db.execute("update setting_presets set name=? where id=?", (name, preset_id))
        except Exception as e:
            if "unique" in str(e).lower():
                raise DuplicateName(f"a preset called {name} already exists") from e
            raise
        return self.get(preset_id) if cur.rowcount else None

    def delete(self, preset_id: int) -> bool:
        return bool(self.db.execute("delete from setting_presets where id=?", (preset_id,)).rowcount)


def validate_setup(setup) -> dict:
    """Loose check: only the known keys, each of the right shape. Overrides are stored normalized."""
    if not isinstance(setup, dict):
        raise ValueError("setup must be an object")
    extra = set(setup) - SETUP_KEYS
    if extra:
        raise ValueError(f"unknown setup key {sorted(extra)[0]}")
    out: dict = {}
    if "process" in setup:
        if not isinstance(setup["process"], str) or not setup["process"].strip():
            raise ValueError("process must be a non-empty string")
        out["process"] = setup["process"]
    if "overrides" in setup:
        out["overrides"] = normalize(setup["overrides"])
    if "slots" in setup:
        s = setup["slots"]
        if not isinstance(s, dict) or not all(
                isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) for k, v in s.items()):
            raise ValueError("slots must map slot names to tray numbers")
        out["slots"] = s
    if "colour_mode" in setup:
        if setup["colour_mode"] not in ("multi", "single"):
            raise ValueError("colour_mode must be multi or single")
        out["colour_mode"] = setup["colour_mode"]
    if "single_slot" in setup:
        v = setup["single_slot"]
        if v is not None and (isinstance(v, bool) or not isinstance(v, int)):
            raise ValueError("single_slot must be a number or null")
        out["single_slot"] = v
    if "parts" in setup:
        if setup["parts"] is not None and not isinstance(setup["parts"], list):
            raise ValueError("parts must be a list or null")
        out["parts"] = setup["parts"]
    if "bed_level" in setup:
        if not isinstance(setup["bed_level"], bool):
            raise ValueError("bed_level must be true or false")
        out["bed_level"] = setup["bed_level"]
    if "orient" in setup:
        if not isinstance(setup["orient"], bool):
            raise ValueError("orient must be true or false")
        out["orient"] = setup["orient"]
    if "keep_support_marks" in setup:
        if not isinstance(setup["keep_support_marks"], bool):
            raise ValueError("keep_support_marks must be true or false")
        out["keep_support_marks"] = setup["keep_support_marks"]
    use, part_settings = read_choice(setup)
    if "use_part_settings" in setup:
        out["use_part_settings"] = use
    if "part_settings" in setup:
        out["part_settings"] = part_settings
    if "use_designer" in setup:
        if not isinstance(setup["use_designer"], bool):
            raise ValueError("use_designer must be true or false")
        out["use_designer"] = setup["use_designer"]
    if "plate_type" in setup:
        if setup["plate_type"] not in ("textured", "smooth"):
            raise ValueError("plate_type must be textured or smooth")
        out["plate_type"] = setup["plate_type"]
    if "profiles" in setup:
        pr = setup["profiles"]
        if not isinstance(pr, dict) or not all(isinstance(k, str) and isinstance(v, str) and v.strip() for k, v in pr.items()):
            raise ValueError("profiles must map slot numbers to filament profile names")
        out["profiles"] = pr
    return out


def part_choice(setup: dict | None, suggested: dict | None) -> tuple[bool, dict[str, dict]]:
    """(use the settings of single parts, the user's edits of them) for a plate: its saved setup, else the model's suggestion."""
    setup = setup or {}
    if setup.get("process") or setup.get("overrides") or "part_settings" in setup or "use_part_settings" in setup:
        return read_choice(setup)
    return True, (suggested or {}).get("parts") or {}


class PlateSetups:
    def __init__(self, db) -> None:
        self.db = db

    def get(self, model_id: str, plate: int) -> dict | None:
        r = self.db.execute("select setup_json, updated from plate_setups where model_id=? and plate=?",
                            (model_id, plate)).fetchone()
        return {"setup": json.loads(r[0]), "updated": r[1]} if r else None

    def put(self, model_id: str, plate: int, setup: dict) -> dict:
        setup = validate_setup(setup)
        self.db.execute("insert or replace into plate_setups (model_id, plate, setup_json, updated) "
                        "values (?,?,?,?)", (model_id, plate, json.dumps(setup), now_iso()))
        return self.get(model_id, plate)  # type: ignore[return-value]

    def delete_model(self, model_id: str) -> None:
        self.db.execute("delete from plate_setups where model_id=?", (model_id,))
