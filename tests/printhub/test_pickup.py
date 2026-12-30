"""Downloads the person makes in their own browser land in the library by themselves."""
import io
import zipfile

import pytest

from printhub import pickup
from printhub.api import library
from test_api_library import env  # noqa: F401  (fixture)

BODY = {"source": "printables", "model_id": "5"}


def test_only_new_finished_model_files_are_reported_once(tmp_path):
    (tmp_path / "old.stl").write_bytes(b"old")
    now = [0.0]
    p = pickup.Pickup(tmp_path, "printables", "5", clock=lambda: now[0])
    (tmp_path / "new.stl").write_bytes(b"ab")
    (tmp_path / "new2.3mf.crdownload").write_bytes(b"ab")
    (tmp_path / "letter.pdf").write_bytes(b"ab")
    assert p.ready() == []                              # may still be growing
    (tmp_path / "new.stl").write_bytes(b"abcd")
    assert p.ready() == []
    assert [f.name for f in p.ready()] == ["new.stl"]
    assert p.ready() == []
    (tmp_path / "late.stl").write_bytes(b"ab")
    now[0] = pickup.WINDOW_S + 1
    assert p.ready() == [] and p.ready() == [] and not p.active


@pytest.fixture
def here(env, tmp_path, monkeypatch):  # noqa: F811
    folder = tmp_path / "Downloads"
    folder.mkdir()
    monkeypatch.setattr(pickup, "downloads_folder", lambda: folder)
    monkeypatch.setattr(library, "is_local", lambda r: True)
    return env[1], folder


def test_a_download_is_added_and_stays_in_downloads(here):
    c, folder = here
    assert c.get("/api/library/pickup").json() == {"here": True, "watching": False, "added": [], "skipped": []}
    assert c.post("/api/library/pickup", json=BODY).json()["watching"] is True
    with zipfile.ZipFile(folder / "all.zip", "w") as z:
        z.writestr("part.stl", b"solid x\nendsolid x\n")
    (folder / "bad.zip").write_bytes(b"nope")
    c.get("/api/library/pickup")
    r = c.get("/api/library/pickup").json()
    assert len(r["added"]) == 1 and r["skipped"] == ["bad.zip"]
    m = c.get(f"/api/library/models/{r['added'][0]}").json()
    assert m["source"] == "printables" and m["source_url"] == "https://www.printables.com/model/5"
    assert (folder / "all.zip").exists()
    assert c.delete("/api/library/pickup").json()["watching"] is False


def test_other_devices_cannot_start_or_drive_it(here, monkeypatch):
    c, folder = here
    c.post("/api/library/pickup", json=BODY)
    monkeypatch.setattr(library, "is_local", lambda r: False)
    assert c.post("/api/library/pickup", json=BODY).status_code == 409
    assert c.get("/api/library/pickup").json()["here"] is False
    monkeypatch.setattr(library, "is_local", lambda r: True)
    assert c.post("/api/library/pickup", json={"source": "nope", "model_id": "5"}).status_code == 400
    assert c.post("/api/library/pickup", json={"source": "printables", "model_id": "../x"}).status_code == 400
