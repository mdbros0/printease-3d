import base64

import pytest
from fastapi.testclient import TestClient

from printhub import auth
from printhub.app import create_app
from printhub.cc2 import http as cc2http
from printhub.cc2.http import PrinterHttp, PrinterHttpError, extract_thumbnail
from printhub.config import Settings

from fakes import IDLE, PRINTING, TOKEN, FakeLink, FakePrinterHttp, start_fake_printer_http

PIN = "4826"
PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(200))


def gcode_with_thumb(png=PNG, w=144):
    b64 = base64.b64encode(png).decode()
    lines = [f"; {b64[i:i + 78]}" for i in range(0, len(b64), 78)]
    return ("; HEADER_BLOCK_START\n; THUMBNAIL_BLOCK_START\n"
            f"; thumbnail begin {w}x{w} {len(b64)}\n" + "\n".join(lines) + "\n; thumbnail end\n"
            "; THUMBNAIL_BLOCK_END\nG28\nG1 X10\n").encode()


FILE_LIST = {"file_list": [
    {"filename": "cube.gcode", "size": 100, "create_time": 1765000000, "layer": 50, "print_time": 600,
     "total_filament_used": 3.2, "color_map": [{"t": 0, "color": "#898989", "name": "PLA"}]},
    {"filename": "3D Benchy-1.gcode", "size": 200, "create_time": 1765000001, "layer": 120,
     "print_time": 2095, "total_filament_used": 9.9, "color_map": []}], "offset": 0, "total": 2}
HISTORY = {"history_task_list": [
    {"task_id": 7, "task_name": "cube.gcode", "begin_time": 1765000100, "end_time": 1765000700,
     "task_status": 1, "time_lapse_video_status": 2, "time_lapse_video_url": "video/cube_7.mp4",
     "time_lapse_video_size": 11, "time_lapse_video_duration": 12},
    {"task_id": 8, "task_name": "b.gcode", "begin_time": 1765001000, "end_time": 1765001100,
     "task_status": 2, "time_lapse_video_status": 3, "time_lapse_video_url": "",
     "time_lapse_video_size": 0, "time_lapse_video_duration": 0}], "total": 2}


@pytest.fixture
def printer_http():
    srv, host = start_fake_printer_http()
    yield host
    srv.shutdown()


@pytest.fixture
def env(tmp_path, printer_http):
    link = FakeLink(IDLE, replies={1044: FILE_LIST, 1036: HISTORY})
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path), link=link,
                     http=PrinterHttp(printer_http, TOKEN, timeout=10))
    with TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50000)) as c:
        auth.set_pin(app.state.db, PIN)
        assert c.post("/api/auth/login", json={"pin": PIN}).status_code == 200
        yield app, link, c, tmp_path


# --- printer HTTP client ----------------------------------------------------------------------------

def test_upload_is_chunked_over_one_connection(printer_http, monkeypatch):
    monkeypatch.setattr(cc2http, "CHUNK", 10)
    PrinterHttp(printer_http, TOKEN).upload(b"G1 X1\n" * 5, "part.gcode")
    assert FakePrinterHttp.received["part.gcode"] == b"G1 X1\n" * 5


def test_wrong_access_code_is_explained(printer_http):
    with pytest.raises(PrinterHttpError, match="access code"):
        PrinterHttp(printer_http, "nope").system_info()


def test_download_reads_to_end_and_writes_atomically(printer_http, tmp_path):
    FakePrinterHttp.files["video/x.mp4"] = b"m" * 300_000
    p = PrinterHttp(printer_http, TOKEN).download("video/x.mp4", tmp_path / "x.mp4")
    assert p.read_bytes() == b"m" * 300_000 and not (tmp_path / "x.mp4.part").exists()
    with pytest.raises(PrinterHttpError):
        PrinterHttp(printer_http, TOKEN).download("video/missing.mp4", tmp_path / "m.mp4")
    assert not (tmp_path / "m.mp4").exists()


BIG_BODY = b"G1 X10 Y10 E0.1\n" * 400_000  # ~6 MB of moves after the header


def test_download_head_stops_after_the_thumbnails(printer_http):
    # downloading a whole file makes the printer show "file transferring"; a thumbnail needs only the header
    FakePrinterHttp.files["big.gcode"] = gcode_with_thumb() + BIG_BODY
    head = PrinterHttp(printer_http, TOKEN).download_head("big.gcode")
    assert len(head) < 64 * 1024
    assert extract_thumbnail(head) == PNG


def test_download_head_stops_at_executable_block_without_thumbnail(printer_http):
    FakePrinterHttp.files["cli.gcode"] = (b"; HEADER_BLOCK_START\n; HEADER_BLOCK_END\n\n"
                                          b"; EXECUTABLE_BLOCK_START\nM73 P0\n" + BIG_BODY)
    head = PrinterHttp(printer_http, TOKEN).download_head("cli.gcode")
    assert len(head) < 64 * 1024 and extract_thumbnail(head) is None


def test_download_head_is_capped(printer_http):
    FakePrinterHttp.files["odd.gcode"] = b"; comment\n" * 1_000_000
    assert len(PrinterHttp(printer_http, TOKEN).download_head("odd.gcode", max_bytes=100_000)) <= 100_000 + 256 * 1024


def test_download_head_missing_file_raises(printer_http):
    with pytest.raises(PrinterHttpError):
        PrinterHttp(printer_http, TOKEN).download_head("nope.gcode")


@pytest.mark.parametrize("call", ["download", "download_head"])
def test_file_the_printer_never_answers_for_gives_up_quickly(printer_http, tmp_path, monkeypatch, call):
    # a file deleted from the CC2 is never answered; waiting the full timeout blocked every other request
    monkeypatch.setattr(cc2http, "ANSWER_TIMEOUT", 0.2)
    FakePrinterHttp.silent.add("gone.gcode")
    h = PrinterHttp(printer_http, TOKEN, timeout=30)
    args = ("gone.gcode", tmp_path / "g.gcode") if call == "download" else ("gone.gcode",)
    with pytest.raises(PrinterHttpError) as e:
        getattr(h, call)(*args)
    assert e.value.status == 404


def test_deleted_file_thumbnail_is_not_asked_for_again(env, monkeypatch):
    app, link, c, _ = env
    monkeypatch.setattr(cc2http, "ANSWER_TIMEOUT", 0.2)
    FakePrinterHttp.silent.add("gone.gcode")
    assert c.get("/api/files/gone.gcode/thumbnail").status_code == 404
    assert c.get("/api/files/gone.gcode/thumbnail").status_code == 404
    assert FakePrinterHttp.downloads == ["gone.gcode"]
    # uploading it again makes the thumbnail work straight away
    assert c.post("/api/files/upload",
                  files={"file": ("gone.gcode", gcode_with_thumb(), "application/octet-stream")}).status_code == 200
    assert c.get("/api/files/gone.gcode/thumbnail").content == PNG


def test_extract_thumbnail_picks_largest_png_and_tolerates_none():
    two = gcode_with_thumb(b"\x89PNGsmall", 32) + gcode_with_thumb(PNG, 300)
    assert extract_thumbnail(two) == PNG
    assert extract_thumbnail(b"; HEADER_BLOCK_START\nG28\n") is None


# --- file list --------------------------------------------------------------------------------------

def test_file_list_with_thumbnail_urls(env):
    app, link, c, _ = env
    files = c.get("/api/files").json()
    assert [f["filename"] for f in files] == ["cube.gcode", "3D Benchy-1.gcode"]
    assert files[1]["thumbnail_url"] == "/api/files/3D%20Benchy-1.gcode/thumbnail"
    assert files[0]["color_map"][0]["color"] == "#898989"
    assert (1044, {"storage_media": "local", "offset": 0, "limit": 100}) in link.sent


def test_file_list_pages_past_100(env):
    app, link, c, _ = env
    many = [{"filename": f"f{i}.gcode"} for i in range(130)]
    link.replies[1044] = lambda p: {"file_list": many[p["offset"]:p["offset"] + p["limit"]], "total": 130}
    assert len(c.get("/api/files").json()) == 130


# --- thumbnails -------------------------------------------------------------------------------------

def test_thumbnail_fetched_once_then_cached(env):
    app, link, c, tmp = env
    FakePrinterHttp.files["3D Benchy-1.gcode"] = gcode_with_thumb()
    r = c.get("/api/files/3D%20Benchy-1.gcode/thumbnail")
    assert r.status_code == 200 and r.content == PNG and r.headers["content-type"] == "image/png"
    assert c.get("/api/files/3D%20Benchy-1.gcode/thumbnail").content == PNG
    assert FakePrinterHttp.downloads == ["3D Benchy-1.gcode"]  # second call served from data/thumbs
    assert list((tmp / "thumbs").glob("*.png"))


def test_thumbnail_reads_only_the_header(env, monkeypatch):
    app, link, c, tmp = env
    FakePrinterHttp.files["big.gcode"] = gcode_with_thumb() + BIG_BODY
    monkeypatch.setattr(app.state.http, "download", lambda *a: pytest.fail("whole-file download for a thumbnail"))
    assert c.get("/api/files/big.gcode/thumbnail").content == PNG


def test_file_without_thumbnail_is_404_and_not_refetched(env):
    app, link, c, _ = env
    FakePrinterHttp.files["cube.gcode"] = b"; HEADER_BLOCK_START\nG28\n"
    assert c.get("/api/files/cube.gcode/thumbnail").status_code == 404
    assert c.get("/api/files/cube.gcode/thumbnail").status_code == 404
    assert FakePrinterHttp.downloads == ["cube.gcode"]


@pytest.mark.parametrize("name", ["..", ".hidden.gcode", "a\\b.gcode", "a\x00b.gcode", "x" * 256 + ".gcode"])
def test_bad_names_rejected(env, name):
    app, link, c, _ = env
    from urllib.parse import quote
    enc = quote(name, safe="").replace(".", "%2E")  # literal ".." would be normalised away by the client
    assert c.get(f"/api/files/{enc}/thumbnail").status_code == 400
    assert c.delete(f"/api/files/{enc}").status_code == 400
    assert FakePrinterHttp.downloads == []


def test_unicode_and_spaces_allowed(env):
    app, link, c, _ = env
    FakePrinterHttp.files["Grüße ✓ tag.gcode"] = gcode_with_thumb()
    assert c.get("/api/files/Gr%C3%BC%C3%9Fe%20%E2%9C%93%20tag.gcode/thumbnail").content == PNG


# --- upload -----------------------------------------------------------------------------------------

def test_upload_sends_file_caches_thumbnail_and_audits(env):
    app, link, c, _ = env
    data = gcode_with_thumb()
    r = c.post("/api/files/upload", files={"file": ("tag v2.gcode", data, "application/octet-stream")})
    assert r.status_code == 200 and r.json()["uploaded"] == "tag v2.gcode"
    assert FakePrinterHttp.received["tag v2.gcode"] == data
    assert c.get("/api/files/tag%20v2.gcode/thumbnail").content == PNG
    assert FakePrinterHttp.downloads == []  # thumbnail came from the upload itself
    row = app.state.db.execute("select action, params_json, ok from actions order by id desc").fetchone()
    assert row[0] == "upload" and "tag v2.gcode" in row[1] and row[2] == 1


def test_upload_keeps_local_copy(env):
    app, link, c, _ = env
    data = gcode_with_thumb()
    r = c.post("/api/files/upload", files={"file": ("keep me.gcode", data, "application/octet-stream")})
    assert r.status_code == 200
    got = app.state.gcode_store.get("keep me.gcode")
    assert got is not None and got[0].read_bytes() == data


def test_refused_upload_keeps_no_copy(env):
    app, link, c, _ = env
    link.state = PRINTING
    r = c.post("/api/files/upload", files={"file": ("a3.gcode", b"G28\n")})
    assert r.status_code == 409
    assert app.state.gcode_store.get("a3.gcode") is None


def test_upload_while_printing_refused_before_sending(env):
    app, link, c, _ = env
    link.state = PRINTING
    r = c.post("/api/files/upload", files={"file": ("a2.gcode", b"G28\n")})
    assert r.status_code == 409 and "upload after it finishes" in r.json()["detail"]
    assert FakePrinterHttp.received == {}


def test_printer_http_400_during_upload_is_409(env):
    app, link, c, _ = env
    FakePrinterHttp.upload_status = 400  # printer started printing between our check and the PUT
    r = c.post("/api/files/upload", files={"file": ("a2.gcode", b"G28\n")})
    assert r.status_code == 409 and "printer is printing, upload after it finishes" in r.json()["detail"]
    row = app.state.db.execute("select ok, error from actions order by id desc").fetchone()
    assert row[0] == 0 and "400" in row[1]


@pytest.mark.parametrize("name", ["../x.gcode", "model.stl", "plain", ".gcode"])
def test_upload_bad_name_refused(env, name):
    app, link, c, _ = env
    assert c.post("/api/files/upload", files={"file": (name, b"G28\n")}).status_code == 400
    assert FakePrinterHttp.received == {}


def test_empty_upload_refused(env):
    app, link, c, _ = env
    assert c.post("/api/files/upload", files={"file": ("e.gcode", b"")}).status_code == 400


def test_upload_needs_login(env):
    app, link, c, _ = env
    c.cookies.clear()
    assert c.post("/api/files/upload", files={"file": ("a.gcode", b"G28\n")}).status_code == 401


# --- delete -----------------------------------------------------------------------------------------

def test_delete_goes_through_gate_and_drops_cached_thumbnail(env):
    app, link, c, tmp = env
    FakePrinterHttp.files["cube.gcode"] = gcode_with_thumb()
    c.get("/api/files/cube.gcode/thumbnail")
    assert c.delete("/api/files/cube.gcode").status_code == 200
    assert (1047, {"storage_media": "local", "file_path": ["cube.gcode"]}) in link.sent
    assert not list((tmp / "thumbs").glob("*.png"))


def test_delete_of_printing_file_is_409(env):
    app, link, c, _ = env
    link.state = PRINTING
    assert c.delete("/api/files/a.gcode").status_code == 409


# --- timelapses ------------------------------------------------------------------------------------

def test_timelapse_list(env):
    app, link, c, _ = env
    t = c.get("/api/timelapses").json()
    assert t == [{"name": "cube_7.mp4", "task_name": "cube.gcode", "begin_time": 1765000100,
                  "end_time": 1765000700, "size": 11, "status": 2, "duration": 12, "ready": True}]


def test_timelapse_download_streams_with_disposition_and_caches(env):
    app, link, c, tmp = env
    FakePrinterHttp.files["video/cube_7.mp4"] = b"mp4-bytes!!"
    r = c.get("/api/timelapses/cube_7.mp4")
    assert r.status_code == 200 and r.content == b"mp4-bytes!!"
    assert r.headers["content-type"] == "video/mp4"
    assert 'filename="cube_7.mp4"' in r.headers["content-disposition"]
    c.get("/api/timelapses/cube_7.mp4")
    assert FakePrinterHttp.downloads == ["video/cube_7.mp4"] * 2  # one short probe, one download; the second GET is cached


def test_unknown_timelapse_is_404_without_touching_printer(env):
    app, link, c, _ = env
    assert c.get("/api/timelapses/other.mp4").status_code == 404
    assert c.get("/api/timelapses/..").status_code in (400, 404)
    assert FakePrinterHttp.downloads == []


# --- print settings ---------------------------------------------------------------------------------

CONFIG = b"; CONFIG_BLOCK_START\n; layer_height = 0.16\n; wall_loops = 4\n; CONFIG_BLOCK_END\n"


def test_settings_downloaded_once_then_cached(env):
    app, link, c, tmp = env
    FakePrinterHttp.files["cube.gcode"] = gcode_with_thumb() + BIG_BODY[:2000] + CONFIG
    r = c.get("/api/files/cube.gcode/settings")
    assert r.status_code == 200
    assert r.json()["settings"] == {"layer_height": "0.16", "wall_loops": "4"}
    assert c.get("/api/files/cube.gcode/settings").json() == r.json()
    assert FakePrinterHttp.downloads == ["cube.gcode"]
    assert not list((tmp / "tmp").glob("*.gcode"))  # the downloaded G-code is not kept


def test_settings_of_file_without_config_is_empty(env):
    app, link, c, _ = env
    FakePrinterHttp.files["cube.gcode"] = b"; HEADER_BLOCK_START\nG28\n"
    r = c.get("/api/files/cube.gcode/settings")
    assert r.status_code == 200 and r.json()["settings"] == {}


def test_settings_refused_while_printing(env):
    app, link, c, _ = env
    link.state = PRINTING
    FakePrinterHttp.files["cube.gcode"] = CONFIG
    r = c.get("/api/files/cube.gcode/settings")
    assert r.status_code == 409
    assert FakePrinterHttp.downloads == []


def test_settings_cache_dropped_on_upload_and_delete(env):
    app, link, c, _ = env
    FakePrinterHttp.files["cube.gcode"] = CONFIG
    c.get("/api/files/cube.gcode/settings")
    c.post("/api/files/upload", files={"file": ("cube.gcode", b"G28\n" + CONFIG.replace(b"0.16", b"0.28"))})
    FakePrinterHttp.files["cube.gcode"] = CONFIG.replace(b"0.16", b"0.28")
    assert c.get("/api/files/cube.gcode/settings").json()["settings"]["layer_height"] == "0.28"
    c.delete("/api/files/cube.gcode")
    FakePrinterHttp.files["cube.gcode"] = CONFIG
    assert c.get("/api/files/cube.gcode/settings").json()["settings"]["layer_height"] == "0.16"
    assert FakePrinterHttp.downloads == ["cube.gcode"] * 3


def test_settings_missing_file_is_404_and_printer_error_is_502(env, monkeypatch):
    app, link, c, _ = env
    assert c.get("/api/files/nope.gcode/settings").status_code == 404

    def boom(*a):
        raise PrinterHttpError("printer unreachable during download: reset")
    monkeypatch.setattr(app.state.http, "download", boom)
    r = c.get("/api/files/cube.gcode/settings")
    assert r.status_code == 502 and "unreachable" in r.json()["detail"]


def test_settings_cache_ignored_when_the_file_changed(env):
    """A file replaced outside PrintEase 3D (OrcaSlicer, the printer screen) has a new size/create_time."""
    app, link, c, _ = env
    FakePrinterHttp.files["cube.gcode"] = CONFIG
    v1 = "/api/files/cube.gcode/settings?size=100&create_time=1"
    assert c.get(v1).json()["settings"]["layer_height"] == "0.16"
    FakePrinterHttp.files["cube.gcode"] = CONFIG.replace(b"0.16", b"0.28")
    v2 = "/api/files/cube.gcode/settings?size=101&create_time=2"
    assert c.get(v2).json()["settings"]["layer_height"] == "0.28"
    assert c.get(v2).json()["settings"]["layer_height"] == "0.28"
    assert FakePrinterHttp.downloads == ["cube.gcode"] * 2


def test_settings_refused_if_a_print_starts_while_waiting(env, monkeypatch):
    """The busy check is repeated once the download lock is held."""
    import printhub.api.files as files_api
    app, link, c, _ = env
    FakePrinterHttp.files["cube.gcode"] = CONFIG

    class StartsPrintWhileWaiting:
        async def __aenter__(self):
            link.state = PRINTING
        async def __aexit__(self, *exc):
            return False
    monkeypatch.setattr(files_api, "_lock", lambda request: StartsPrintWhileWaiting())
    r = c.get("/api/files/cube.gcode/settings")
    assert r.status_code == 409
    assert FakePrinterHttp.downloads == []


# --- storage and cleanup candidates ----------------------------------------------------------------

def test_storage_reports_used_and_free(env):
    app, link, c, _ = env
    link.replies[1048] = {"internal": {"total_bytes": 500, "used_bytes": 120}}
    assert c.get("/api/storage").json() == {"total": 500, "used": 120, "free": 380}
    link.replies[1048] = {}
    assert c.get("/api/storage").status_code == 502


def test_cleanup_candidates_skip_young_undated_and_printing(env):
    import time
    app, link, c, _ = env
    now = int(time.time())
    day = 86400
    link.replies[1044] = {"total": 5, "file_list": [
        {"filename": "old.gcode", "size": 5, "create_time": now - 90 * day},
        {"filename": "older.gcode", "size": 6, "create_time": now - 200 * day},
        {"filename": "young.gcode", "size": 7, "create_time": now - 5 * day},
        {"filename": "undated.gcode", "size": 8, "create_time": 0},
        {"filename": "epoch1970.gcode", "size": 9, "create_time": 3600}]}
    got = c.get("/api/files/cleanup?older_than_days=60").json()
    assert [f["filename"] for f in got] == ["older.gcode", "old.gcode"]
    assert c.get("/api/files/cleanup?older_than_days=0").status_code == 400
    link.state = PRINTING
    link.state = __import__("dataclasses").replace(PRINTING, filename="old.gcode")
    assert [f["filename"] for f in c.get("/api/files/cleanup?older_than_days=60").json()] == ["older.gcode"]


def test_upload_refuses_a_name_the_printer_header_cannot_carry(env):
    app, link, c, _ = env
    r = c.post("/api/files/upload", files={"file": ("Head – combined.gcode", gcode_with_thumb(), "application/octet-stream")})
    assert r.status_code == 400 and "plain letters" in r.json()["detail"]
