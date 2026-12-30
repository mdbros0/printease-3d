import httpx

from test_api_browse import mock
from test_api_library import env  # noqa: F401  (fixture)

CDN = "https://cdn.thingiverse.com/assets/a/b.jpg"
THING = {"id": 5, "name": "Star", "creator": {"name": "ann", "thumbnail": CDN}, "like_count": 3, "download_count": 9,
         "make_count": 2, "collect_count": 1, "added": "2015-07-17T03:09:52+00:00", "thumbnail": CDN, "default_image": {"id": 1},
         "description_html": "<p>Hi <b>there</b></p><script>x()</script>", "instructions_html": "<p>0.2 layers</p>",
         "tags": [{"name": "fidget"}], "license": "Creative Commons"}
FILES = [{"id": 11, "name": "star.stl", "size": 100, "date": "2015-07-17T03:09:52+00:00", "thumbnail": CDN},
         {"id": 12, "name": "notes.txt", "size": 1}]


def handler(seen):
    def h(req: httpx.Request) -> httpx.Response:
        seen.append((req.url.path, req.headers.get("authorization")))
        p = req.url.path
        if p.startswith("/search/"):
            return httpx.Response(200, json={"total": 1, "hits": [{"id": 5, "name": "Star", "creator": {"name": "ann"}, "thumbnail": CDN, "like_count": 3}]})
        if p == "/popular":
            return httpx.Response(200, json=[{"id": 6, "name": "Pop", "thumbnail": "https://evil.example/x.jpg"}])
        if p == "/things/5":
            return httpx.Response(200, json=THING)
        if p == "/things/5/files":
            return httpx.Response(200, json=FILES)
        if p == "/things/5/images":
            return httpx.Response(200, json=[{"sizes": [{"type": "display", "size": "large", "url": CDN}]}])
        if p == "/things/5/comments":
            return httpx.Response(200, json=[{"id": 1, "body": "<p>Nice &amp; neat</p>", "added": "2020-01-02T00:00:00+00:00", "user": {"name": "bo"}}])
        if p == "/things/5/files/11":
            return httpx.Response(200, json={"id": 11, "direct_url": "https://cdn.thingiverse.com/assets/f.stl"})
        return httpx.Response(404)
    return h


def test_needs_a_token(env, monkeypatch):
    app, c, _ = env
    monkeypatch.delenv("THINGIVERSE_TOKEN", raising=False)
    mock(app, handler([]))
    r = c.get("/api/browse/thingiverse/search", params={"q": "star"})
    assert r.status_code == 502 and "App Token" in r.json()["detail"]


def test_search_detail_comments_and_link(env, monkeypatch):
    app, c, _ = env
    monkeypatch.setenv("THINGIVERSE_TOKEN", "tok")
    seen = []
    mock(app, handler(seen))
    items = c.get("/api/browse/thingiverse/search", params={"q": "star"}).json()["items"]
    assert items == [{"source": "thingiverse", "id": "5", "name": "Star", "author": "ann", "thumbnail": CDN,
                      "downloads": None, "likes": 3, "rating": None}]
    assert c.get("/api/browse/thingiverse/search").json()["items"][0]["thumbnail"] is None   # foreign picture dropped
    assert all(a == "Bearer tok" for _, a in seen)
    d = c.get("/api/browse/thingiverse/models/5").json()
    assert d["name"] == "Star" and d["images"] == [CDN] and d["likes"] == 3 and d["tags"] == ["fidget"]
    assert [f["name"] for f in d["files"]] == ["star.stl"] and d["files"][0]["type"] == "stl"
    assert [f["name"] for f in d["other_files"]] == ["notes.txt"]
    assert d["blocks"][0]["type"] == "p" and d["blocks"][-1]["type"] == "p" and d["url"].endswith("thing:5")
    cm = c.get("/api/browse/thingiverse/models/5/comments").json()
    assert cm["comments"][0]["text"] == "Nice & neat" and cm["next_offset"] is None
    assert c.get("/api/browse/thingiverse/models/abc").status_code == 400


def test_token_from_data_file_and_blocked_message(env, monkeypatch):
    app, c, _ = env
    monkeypatch.delenv("THINGIVERSE_TOKEN", raising=False)
    (app.state.settings.data_dir / "thingiverse.json").write_text('{"token": "filetok"}')
    seen = []
    mock(app, handler(seen))
    assert c.get("/api/browse/thingiverse/search", params={"q": "x"}).status_code == 200 and seen[0][1] == "Bearer filetok"
    mock(app, lambda r: httpx.Response(403, text="Just a moment..."))
    r = c.get("/api/browse/thingiverse/search", params={"q": "x"})
    assert r.status_code == 502 and "blocking" in r.json()["detail"]


def test_phone_side_flow_token_map_and_upload(env, monkeypatch):
    app, c, _ = env
    monkeypatch.setenv("THINGIVERSE_TOKEN", "tok")
    assert c.get("/api/browse/thingiverse/token").json() == {"token": "tok"}
    items = c.post("/api/browse/thingiverse/map/search", json={"data": {"hits": [{"id": 5, "name": "Star", "thumbnail": CDN}]}}).json()["items"]
    assert items[0]["id"] == "5" and items[0]["thumbnail"] == CDN
    d = c.post("/api/browse/thingiverse/map/detail", json={"thing": THING, "files": FILES, "images": []}).json()
    assert d["name"] == "Star" and d["source_name"] == "Thingiverse" and [f["name"] for f in d["files"]] == ["star.stl"]
    cm = c.post("/api/browse/thingiverse/map/comments", json={"data": [{"id": 1, "body": "<p>Hi</p>", "user": {"name": "bo"}}], "offset": 0, "limit": 20}).json()
    assert cm["comments"][0]["text"] == "Hi"
    assert c.post("/api/browse/thingiverse/map/comments", json={"data": [], "offset": -1}).status_code == 400
    assert c.post("/api/browse/thingiverse/map/detail", json={"thing": None}).status_code == 502
    stl = b"solid x\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid x\n"
    up = c.post("/api/library/upload", files={"file": ("star.stl", stl)}, data={"source": "thingiverse", "model_id": "5"})
    assert up.status_code == 200 and up.json()["model"]["source"] == "thingiverse"
    assert up.json()["model"]["source_url"].endswith("thing:5")
    assert c.post("/api/library/upload", files={"file": ("a.stl", stl)}, data={"source": "thingiverse", "model_id": "x"}).status_code == 400
    assert c.post("/api/library/upload", files={"file": ("a.stl", stl)}, data={"source": "bogus"}).status_code == 400


def test_comment_threads_and_remix_and_counts(env, monkeypatch):
    app, c, _ = env
    monkeypatch.setenv("THINGIVERSE_TOKEN", "tok")
    rows = [{"id": 1, "parent_id": 0, "body": "root", "user": {"name": "a"}, "added": "2020-01-01T00:00:00+00:00"},
            {"id": 2, "parent_id": 1, "body": "reply", "user": {"name": "b"}, "added": "2020-01-02T00:00:00+00:00"},
            {"id": 3, "parent_id": 2, "body": "reply to reply", "user": {"name": "c"}, "added": "2020-01-03T00:00:00+00:00",
             "attachments": [{"url": CDN}, {"url": "https://evil.example/x.jpg"}]}]
    cm = c.post("/api/browse/thingiverse/map/comments", json={"data": rows, "offset": 0, "limit": 20}).json()
    assert [x["text"] for x in cm["comments"]] == ["root"]
    assert [(r["text"], r["images"]) for r in cm["comments"][0]["replies"]] == [("reply", []), ("reply to reply", [CDN])]
    t = {**THING, "view_count": 77, "ancestors": [{"id": 9, "name": "Parent"}, {"id": "x"}]}
    d = c.post("/api/browse/thingiverse/map/detail", json={"thing": t, "files": [], "images": []}).json()
    assert d["views"] == 77 and d["remix_of"] == [{"id": "9", "name": "Parent", "url": None}]
