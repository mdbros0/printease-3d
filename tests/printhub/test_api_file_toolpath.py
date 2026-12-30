import gzip

from fakes import PRINTING, FakePrinterHttp
from printhub.library.toolpath import MAGIC
from test_api_objects import _slice_with
from test_api_slices import env as slice_env, upload, wait_done  # noqa: F401
from test_files import env as file_env, printer_http  # noqa: F401
from test_objectmap import KLIPPER

BUSY = "The layer view needs the file; it can be read when the printer isn't printing"
V2 = KLIPPER.replace("G1 X", "G1 Y", 1)


def _is_toolpath(body: bytes) -> bool:
    return gzip.decompress(body).startswith(MAGIC)


def test_toolpath_from_printhub_slice(slice_env):
    app, c, tmp = slice_env
    sid = _slice_with(c, tmp, app, KLIPPER)
    app.state.library.update_slice(sid, printer_filename="sent.gcode")
    r = c.get("/api/files/sent.gcode/toolpath")
    assert r.status_code == 200 and _is_toolpath(r.content)
    assert r.headers["content-type"] == "application/octet-stream" and "content-encoding" not in r.headers
    s = app.state.library.get_slice(sid)
    assert (app.state.slicer.slice_dir(s["model_id"], sid) / "toolpath.bin.gz").is_file()


def test_toolpath_from_local_upload_copy(file_env):
    app, link, c, tmp = file_env
    app.state.gcode_store.put("mine.gcode", KLIPPER.encode())
    link.push(PRINTING)
    r = c.get("/api/files/mine.gcode/toolpath")
    assert r.status_code == 200 and _is_toolpath(r.content)
    assert FakePrinterHttp.downloads == []


def test_toolpath_carries_the_files_filament_colours(file_env):
    app, link, c, tmp = file_env
    app.state.gcode_store.put("col.gcode", (KLIPPER + "; filament_colour = #000000;#FFfFFF;bad\n").encode())
    r = c.get("/api/files/col.gcode/toolpath")
    assert r.status_code == 200 and r.headers["x-filament-colours"] == "#000000;#FFFFFF;"
    app.state.gcode_store.put("none.gcode", KLIPPER.encode())
    assert "x-filament-colours" not in c.get("/api/files/none.gcode/toolpath").headers


def test_toolpath_downloads_once_when_idle(file_env):
    app, link, c, tmp = file_env
    FakePrinterHttp.files["plate.gcode"] = KLIPPER.encode()
    first = c.get("/api/files/plate.gcode/toolpath")
    assert first.status_code == 200 and _is_toolpath(first.content)
    second = c.get("/api/files/plate.gcode/toolpath")
    assert second.status_code == 200 and second.content == first.content
    assert FakePrinterHttp.downloads == ["plate.gcode"]
    link.push(PRINTING)  # the downloaded copy keeps serving once the print starts
    assert c.get("/api/files/plate.gcode/toolpath").status_code == 200


def test_toolpath_busy_and_unknown_is_409(file_env):
    app, link, c, tmp = file_env
    link.push(PRINTING)
    FakePrinterHttp.files["x.gcode"] = KLIPPER.encode()
    r = c.get("/api/files/x.gcode/toolpath")
    assert r.status_code == 409 and r.json()["detail"] == BUSY
    assert FakePrinterHttp.downloads == []


def test_toolpath_new_content_same_name_rebuilds(file_env):
    app, link, c, tmp = file_env
    app.state.gcode_store.put("a.gcode", KLIPPER.encode())
    one = c.get("/api/files/a.gcode/toolpath").content
    app.state.gcode_store.put("a.gcode", V2.encode())
    two = c.get("/api/files/a.gcode/toolpath").content
    assert one != two


def test_toolpath_printer_file_of_new_size_is_fetched_again(file_env):
    app, link, c, tmp = file_env
    FakePrinterHttp.files["p.gcode"] = KLIPPER.encode()
    one = c.get(f"/api/files/p.gcode/toolpath?size={len(KLIPPER.encode())}&create_time=1").content
    FakePrinterHttp.files["p.gcode"] = (V2 + "; longer\n").encode()
    two = c.get(f"/api/files/p.gcode/toolpath?size={len((V2 + '; longer\n').encode())}&create_time=2").content
    assert one != two and FakePrinterHttp.downloads == ["p.gcode"] * 2


def test_toolpath_rejects_bad_name(file_env):
    assert file_env[2].get("/api/files/.hidden/toolpath").status_code == 400


def test_toolpath_missing_file_is_404(file_env):
    assert file_env[2].get("/api/files/none.gcode/toolpath").status_code == 404


def _printer_has(app, data: bytes):
    app.state.link.replies[1046] = lambda params: {"filename": params["filename"], "size": len(data)}


def test_kept_copy_replaced_on_printer_is_not_served_while_printing(file_env):
    """Re-sliced elsewhere and sent straight to the printer under the same name: the card sends no
    size, so the server asks the printer for the file's size before trusting the kept copy."""
    app, link, c, tmp = file_env
    app.state.gcode_store.put("chota.gcode", KLIPPER.encode())
    _printer_has(app, (V2 + "; re-sliced\n").encode())
    link.push(PRINTING)
    r = c.get("/api/files/chota.gcode/toolpath")
    assert r.status_code == 409 and r.json()["detail"] == BUSY


def test_kept_copy_replaced_on_printer_is_fetched_again_when_idle(file_env):
    app, link, c, tmp = file_env
    app.state.gcode_store.put("chota.gcode", KLIPPER.encode())
    one = c.get("/api/files/chota.gcode/toolpath").content  # no detail reply: size unknown, copy trusted
    new = (V2 + "; re-sliced\n").encode()
    FakePrinterHttp.files["chota.gcode"] = new
    _printer_has(app, new)
    two = c.get("/api/files/chota.gcode/toolpath")
    assert two.status_code == 200 and two.content != one
    assert FakePrinterHttp.downloads == ["chota.gcode"]
    assert app.state.gcode_store.get("chota.gcode")[0].read_bytes() == new


def test_kept_copy_matching_printer_size_is_served_without_download(file_env):
    app, link, c, tmp = file_env
    app.state.gcode_store.put("same.gcode", KLIPPER.encode())
    _printer_has(app, KLIPPER.encode())
    link.push(PRINTING)
    assert c.get("/api/files/same.gcode/toolpath").status_code == 200
    assert FakePrinterHttp.downloads == []


def test_printer_detail_failure_falls_back_to_kept_copy(file_env):
    from printhub.cc2.link import PrinterError
    app, link, c, tmp = file_env
    app.state.gcode_store.put("k.gcode", KLIPPER.encode())
    link.replies[1046] = lambda params: (_ for _ in ()).throw(PrinterError("printer error 1004"))
    link.push(PRINTING)
    assert c.get("/api/files/k.gcode/toolpath").status_code == 200


def test_toolpath_is_not_cached_by_the_browser(file_env):
    """The URL is keyed by file name only, so a re-upload must not be served from browser cache."""
    app, link, c, tmp = file_env
    app.state.gcode_store.put("nc.gcode", KLIPPER.encode())
    assert c.get("/api/files/nc.gcode/toolpath").headers.get("cache-control") == "no-cache"
