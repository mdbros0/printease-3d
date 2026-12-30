from dataclasses import replace

import pytest

from fakes import PRINTING, FakePrinterHttp
from test_api_slices import env as slice_env, upload, wait_done  # noqa: F401
from test_files import env as file_env, printer_http  # noqa: F401
from test_objectmap import KLIPPER


def _slice_with(c, tmp, app, text):
    mid = upload(c, tmp)
    sid = c.post(f"/api/library/models/{mid}/slices", json={"plate": 1, "slots": {"1": 0}}).json()["id"]
    assert wait_done(c, sid)["status"] == "done"
    s = app.state.library.get_slice(sid)
    next(app.state.slicer.slice_dir(s["model_id"], sid).glob("*.gcode")).write_text(text)
    return sid


def test_slice_objects(slice_env):
    app, c, tmp = slice_env
    sid = _slice_with(c, tmp, app, KLIPPER)
    r = c.get(f"/api/slices/{sid}/objects").json()
    assert [o["name"] for o in r["objects"]] == ["cube", "ring"]
    assert r["bed"] == [256, 256] and r["layer"] is None and r["printing"] == []
    assert (tmp / "objects").is_dir()
    assert c.get(f"/api/slices/{sid}/objects").json() == r  # second call from the cache


def test_slice_without_labels_is_empty_not_error(slice_env):
    app, c, tmp = slice_env
    r = c.get(f"/api/slices/{_slice_with(c, tmp, app, 'G28\n;LAYER_CHANGE\n')}/objects")
    assert r.status_code == 200 and r.json()["objects"] == [] and r.json()["labelled"] is False


def test_unknown_slice_404(slice_env):
    assert slice_env[1].get("/api/slices/nope/objects").status_code == 404


def test_printer_file_downloaded_once_and_cached(file_env):
    app, link, c, tmp = file_env
    FakePrinterHttp.files["plate.gcode"] = KLIPPER.encode()
    r = c.get("/api/files/plate.gcode/objects?size=5&create_time=1")
    assert r.status_code == 200 and len(r.json()["objects"]) == 2
    assert c.get("/api/files/plate.gcode/objects?size=5&create_time=1").json() == r.json()
    assert FakePrinterHttp.downloads == ["plate.gcode"]
    assert c.get("/api/files/plate.gcode/objects?size=6&create_time=1").status_code == 200  # new version: fetched again
    assert FakePrinterHttp.downloads == ["plate.gcode"] * 2


def test_current_layer_marks_printing_objects(file_env):
    app, link, c, tmp = file_env
    FakePrinterHttp.files["plate.gcode"] = KLIPPER.encode()
    assert c.get("/api/files/plate.gcode/objects?size=5").status_code == 200
    link.push(replace(PRINTING, filename="plate.gcode", layer=2))
    r = c.get("/api/files/plate.gcode/objects?size=5").json()
    assert r["layer"] == 2 and r["printing"] == [1]
    link.push(replace(PRINTING, filename="other.gcode", layer=2))
    assert c.get("/api/files/plate.gcode/objects?size=5").json()["layer"] is None


def test_not_downloaded_while_printing(file_env):
    app, link, c, tmp = file_env
    link.push(PRINTING)
    FakePrinterHttp.files["x.gcode"] = KLIPPER.encode()
    assert c.get("/api/files/x.gcode/objects").status_code == 409
    assert FakePrinterHttp.downloads == []


def test_missing_file_404_and_bad_name(file_env):
    app, link, c, tmp = file_env
    assert c.get("/api/files/none.gcode/objects").status_code == 404
    assert c.get("/api/files/.hidden/objects").status_code == 400
