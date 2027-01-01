import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from orcaslicer_mcp import orca
from printhub import auth
from printhub.app import create_app
from printhub.cc2.http import PrinterHttp
from printhub.config import Settings
from printhub.library.store import Library

from fakes import IDLE, TOKEN, FakeLink

STOCK = "Elegoo PLA @ECC2"


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "profiles"
    d = root / "Elegoo" / "filament"
    d.mkdir(parents=True)
    (d / "base.json").write_text(json.dumps({
        "name": "Base", "filament_type": ["PLA"], "nozzle_temperature": ["210"], "nozzle_temperature_initial_layer": ["215"],
        "textured_plate_temp": ["60"], "hot_plate_temp": ["55"], "filament_flow_ratio": ["0.98"], "fan_min_speed": ["40"],
        "fan_max_speed": ["100"], "filament_retraction_length": ["nil"], "compatible_printers": []}), encoding="utf-8")
    (d / "pla.json").write_text(json.dumps({"name": STOCK, "inherits": "Base", "instantiation": "true"}), encoding="utf-8")
    monkeypatch.setattr(orca, "find_exe", lambda: tmp_path / "orca.exe")
    monkeypatch.setattr(orca, "profiles_root", lambda exe: root)
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path), link=FakeLink(IDLE), http=PrinterHttp("127.0.0.1", TOKEN, timeout=1))
    ex = ThreadPoolExecutor(1)
    app.state.library = Library(app.state.db, tmp_path / "library", executor=ex)
    with TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50000)) as c:
        auth.set_pin(app.state.db, "4826")
        assert c.post("/api/auth/login", json={"pin": "4826"}).status_code == 200
        yield c, root
    ex.shutdown()


def names(c):
    return {p["name"]: p for p in c.get("/api/library/filaments").json()["profiles"]}


def test_get_stock_values_and_nil(env):
    c, _ = env
    r = c.get("/api/library/filaments/edit", params={"name": STOCK}).json()
    assert r["user"] is False and r["values"]["nozzle"] == 210 and r["values"]["retract_len"] is None
    assert {f["id"] for f in r["fields"]} >= {"nozzle", "flow", "fan_max", "max_flow"}


def test_create_copy_is_listed_and_resolves_for_slicing(env):
    c, root = env
    r = c.post("/api/library/filament-copies", json={"base": STOCK, "values": {"nozzle": 225, "flow": 0.95}})
    assert r.status_code == 201
    name = STOCK + " – My copy"
    assert r.json()["name"] == name and r.json()["user"] and r.json()["values"]["nozzle"] == 225
    listed = names(c)
    assert listed[name]["mine"] and listed[name]["own"] and listed[name]["nozzle"] == 225
    flat = orca.resolve_profile(root, "Elegoo", "filament", name)
    assert flat["nozzle_temperature"] == ["225"] and flat["filament_flow_ratio"] == ["0.95"]
    assert flat["textured_plate_temp"] == ["60"] and flat["name"] == name
    assert not any(k.startswith("printhub_") or k == "inherits" for k in flat)
    # stock untouched
    assert orca.resolve_profile(root, "Elegoo", "filament", STOCK)["nozzle_temperature"] == ["210"]
    assert STOCK in names(c)


def test_validation_and_duplicates(env):
    c, _ = env
    post = lambda v, **k: c.post("/api/library/filament-copies", json={"base": STOCK, "values": v, **k})  # noqa: E731
    assert post({"nozzle": 400}).status_code == 400
    assert post({"flow": 2}).status_code == 400
    assert post({"bogus": 1}).status_code == 400
    assert post({"nozzle": "hot"}).status_code == 400
    assert post({"fan_min": 80, "fan_max": 20}).status_code == 400
    assert post({}, name="a/b").status_code == 400
    assert post({"nozzle": 220}).status_code == 201
    assert post({"nozzle": 230}).status_code == 409
    assert post({}, name=STOCK).status_code == 409  # never over a stock profile
    assert c.post("/api/library/filament-copies", json={"base": "Nope", "values": {}}).status_code == 404


def test_update_reset_rename_delete(env):
    c, root = env
    name = STOCK + " – My copy"
    c.post("/api/library/filament-copies", json={"base": STOCK, "values": {"nozzle": 225}})
    r = c.put("/api/library/filament-copies", json={"name": name, "values": {"fan_min": 90}})
    assert r.json()["values"]["fan_min"] == 90 and r.json()["values"]["nozzle"] == 225
    assert c.put("/api/library/filament-copies", json={"name": name, "values": {"fan_min": 99, "fan_max": 50}}).status_code == 400
    assert c.put("/api/library/filament-copies", json={"name": STOCK, "values": {"nozzle": 1}}).status_code == 404  # stock is read-only
    r = c.post("/api/library/filament-copies/reset", json={"name": name}).json()
    assert r["values"] == r["stock_values"]
    r = c.patch("/api/library/filament-copies", json={"name": name, "new_name": "Mine"})
    assert r.json()["name"] == "Mine" and "Mine" in names(c) and name not in names(c)
    assert c.patch("/api/library/filament-copies", json={"name": "Mine", "new_name": STOCK}).status_code == 409
    assert c.delete("/api/library/filament-copies", params={"name": STOCK}).status_code == 404
    assert c.delete("/api/library/filament-copies", params={"name": "Mine"}).status_code == 200
    assert "Mine" not in names(c) and STOCK in names(c)


def test_copy_of_copy_keeps_edits(env):
    c, _ = env
    c.post("/api/library/filament-copies", json={"base": STOCK, "values": {"nozzle": 225}})
    r = c.post("/api/library/filament-copies", json={"base": STOCK + " – My copy", "name": "Second", "values": {"flow": 0.9}}).json()
    assert r["stock"] == STOCK and r["values"]["nozzle"] == 225 and r["values"]["flow"] == 0.9


def test_export_import_round_trip(env):
    c, _ = env
    c.post("/api/settings/presets", json={"name": "Fast", "process": "P", "overrides": {"infill_pct": 10}})
    c.post("/api/library/filament-copies", json={"base": STOCK, "values": {"nozzle": 225}})
    f = c.get("/api/settings/export")
    assert f.headers["content-disposition"] == 'attachment; filename="printease-backup.json"'
    data = f.json()
    assert data["format"] == 3
    assert [x["name"] for x in data["process_presets"]] == ["Fast"]
    assert data["filament_copies"] == [{"name": STOCK + " – My copy", "stock": STOCK, "values": {"nozzle": 225.0}}]
    r = c.post("/api/settings/import", json=data).json()
    assert (r["added"], r["renamed"], r["skipped"]) == (2, 2, 0)  # both clash with the originals
    assert STOCK + " – My copy (2)" in names(c)
    assert {p["name"] for p in c.get("/api/settings/presets").json()} == {"Fast", "Fast (2)"}


def test_import_skips_invalid_and_rejects_foreign_files(env):
    c, _ = env
    bad = {"format": 1, "app": "printhub",
           "process_presets": [{"name": "Ok", "process": "P", "overrides": {}}, {"name": "Bad", "process": "P", "overrides": {"nope": 1}}, "x"],
           "filament_copies": [{"name": "Hot", "stock": STOCK, "values": {"nozzle": 999}}, {"name": "NoStock", "stock": "Zzz", "values": {}},
                               {"name": "Fine", "stock": STOCK, "values": {"flow": 0.9}}]}
    r = c.post("/api/settings/import", json=bad).json()
    assert (r["added"], r["renamed"], r["skipped"]) == (2, 0, 4) and len(r["problems"]) == 4
    assert "Fine" in names(c) and "Hot" not in names(c)
    assert c.post("/api/settings/import", json={"name": "PLA", "filament_type": ["PLA"]}).status_code == 400  # raw Orca profile
    assert c.post("/api/settings/import", json={"format": 99, "app": "printhub"}).status_code == 400
