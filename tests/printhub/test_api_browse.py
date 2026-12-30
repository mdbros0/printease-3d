import json

import httpx

from test_api_library import env, make_3mf  # noqa: F401  (fixture)


def mock(app, handler):
    app.state.browse_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))


def graphql(handler_map):
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.printables.com":
            op = json.loads(req.content)["operationName"]
            return httpx.Response(200, json=handler_map[op](json.loads(req.content)))
        return handler_map["file"](req)
    return handler


SEARCH = {"data": {"result": {"items": [{"id": "5", "name": "Frog", "downloadCount": 9, "user": {"publicUsername": "ann"},
                                         "image": {"filePath": "media/prints/x.png"}}]}}}
DETAIL = {"data": {"print": {"id": "5", "name": "Frog", "summary": " hop ", "likesCount": 3, "downloadCount": 9, "datePublished": "2026-12-01T10:00:00Z",
                             "user": {"publicUsername": "ann"}, "images": [{"filePath": "media/prints/x.png"}],
                             "stls": [{"id": "11", "name": "frog.3mf", "fileSize": 100, "note": " rounded ", "created": "2026-11-30T09:00:00Z",
                                      "filePreviewPath": "media/prints/p.png"},
                                     {"id": "12", "name": "notes.txt", "fileSize": 1}],
                             "slas": [], "description": "<p>Hi <strong>there</strong></p><script>x()</script><img src=\"https://evil.example/a.png\">",
                             "makesCount": 4, "viewsCount": 90, "ratingAvg": "4.76", "ratingCount": 12, "license": {"name": "CC0"},
                             "category": {"name": "Toys"}, "tags": [{"name": "frog"}], "printDuration": "3.88", "weight": "58.0",
                             "nozzleDiameters": ["0.40"], "materials": [{"name": "PLA"}], "printer": {"name": "MK3"},
                             "remixParents": [{"id": "1", "url": None, "parentPrint": {"id": "99", "name": "Original frog"}},
                                             {"id": "2", "url": "https://example.com/x", "parentPrint": None}, {"id": "3", "url": "javascript:x()", "parentPrint": None}],
                             "gcodes": [{"id": "7", "name": "frog.gcode", "fileSize": 5, "note": "", "printDuration": "1.5", "weight": "20",
                                         "layerHeight": "0.2", "nozzleDiameter": "0.4", "material": {"name": "PLA"}, "printer": {"name": "MK3"}}]}}}


def test_search_maps_results_and_uses_popular_when_empty(env):
    app, c, _ = env
    seen = []
    mock(app, graphql({"SearchModels": lambda b: (seen.append(b["query"]), SEARCH)[1]}))
    r = c.get("/api/browse/printables/search", params={"q": "frog"})
    assert r.status_code == 200
    assert r.json()["items"] == [{"source": "printables", "id": "5", "name": "Frog", "author": "ann",
                                  "thumbnail": "https://media.printables.com/media/prints/x.png", "downloads": 9,
                                  "likes": None, "rating": None}]
    c.get("/api/browse/printables/search")
    assert "best_match" in seen[0] and "popular" in seen[1]
    assert all("}}" not in q and "LIMIT" not in q and "ORDERING" not in q for q in seen)   # a malformed query is a 400 from Printables


def test_bad_search_input_and_unknown_source(env):
    app, c, _ = env
    assert c.get("/api/browse/printables/search", params={"page": 0}).status_code == 400
    assert c.get("/api/browse/nowhere/search").status_code == 404
    assert c.get("/api/browse/printables/models/abc").status_code == 400


def test_detail_lists_only_model_files(env):
    app, c, _ = env
    mock(app, graphql({"PrintDetail": lambda b: DETAIL}))
    d = c.get("/api/browse/printables/models/5").json()
    assert d["name"] == "Frog" and d["description"] == "hop" and d["published"] == "2026-12-01"
    assert d["files"] == [{"id": "11", "type": "stl", "name": "frog.3mf", "size": 100, "note": "rounded", "created": "2026-11-30",
                           "preview": "https://media.printables.com/media/prints/p.png", "folder": None}]
    assert [f["name"] for f in d["other_files"]] == ["notes.txt"]
    assert d["blocks"] == [{"type": "p", "text": [{"text": "Hi "}, {"text": "there", "b": 1}]}]  # script and foreign image dropped
    assert d["rating"] == {"avg": 4.8, "count": 12} and d["makes"] == 4 and d["license"] == "CC0" and d["tags"] == ["frog"]
    assert d["designer_print"] == {"hours": 3.88, "grams": 58.0, "nozzles": [0.4], "materials": ["PLA"], "printer": "MK3"}
    assert d["remix_of"] == [{"id": "99", "name": "Original frog", "url": None}, {"id": None, "name": None, "url": "https://example.com/x"}]
    assert d["sliced_files"][0]["layer"] == 0.2 and d["sliced_files"][0]["printer"] == "MK3"
    assert d["url"] == "https://www.printables.com/model/5"


def test_upstream_failure_is_a_502_with_a_message(env):
    app, c, _ = env
    mock(app, lambda req: httpx.Response(503))
    r = c.get("/api/browse/printables/search", params={"q": "x"})
    assert r.status_code == 502 and "HTTP 503" in r.json()["detail"]


def test_import_downloads_into_the_library(env):
    app, c, tmp = env
    data = make_3mf(tmp)
    link = {"data": {"getDownloadLink": {"ok": True, "errors": [], "output": {"link": "https://files.printables.com/f.3mf"}}}}
    mock(app, graphql({"GetDownloadLink": lambda b: link, "file": lambda req: httpx.Response(200, content=data)}))
    body = {"id": "5", "file_id": "11", "file_type": "stl", "name": "frog.3mf"}
    r = c.post("/api/browse/printables/import", json=body)
    assert r.status_code == 200, r.text
    m = r.json()["model"]
    assert m["source"] == "printables" and m["source_url"] == "https://www.printables.com/model/5"
    assert r.json()["duplicate"] is False
    assert c.post("/api/browse/printables/import", json=body).json()["duplicate"] is True


def test_import_refuses_unsafe_links_and_wrong_files(env):
    app, c, _ = env
    for link in ("http://files.printables.com/f.3mf", "https://127.0.0.1/f.3mf", "https://localhost/f.3mf"):
        ok = {"data": {"getDownloadLink": {"ok": True, "errors": [], "output": {"link": link}}}}
        mock(app, graphql({"GetDownloadLink": lambda b, ok=ok: ok}))
        r = c.post("/api/browse/printables/import", json={"id": "5", "file_id": "11", "file_type": "stl", "name": "f.3mf"})
        assert r.status_code == 502 and "not safe" in r.json()["detail"]
    assert c.post("/api/browse/printables/import", json={"id": "5", "file_id": "11", "file_type": "stl", "name": "f.zip"}).status_code == 400
    assert c.post("/api/browse/printables/import", json={"id": "x", "file_id": "11", "file_type": "stl", "name": "f.3mf"}).status_code == 400


def test_comments_nest_replies_and_drop_mentions(env):
    app, c, _ = env
    reply = {"id": "2", "text": "##user-9## thanks", "created": "2026-12-02T01:00:00Z", "author": {"publicUsername": "bo", "avatarFilePath": None}, "images": []}
    root = {"id": "1", "text": "Nice", "created": "2026-12-01T01:00:00Z", "author": {"publicUsername": "ann", "avatarFilePath": "media/a.png"},
            "images": [{"filePath": "media/p.png"}], "replies": [reply, {"id": "3", "text": "", "images": []}]}
    mock(app, graphql({"PrintComments": lambda b: {"data": {"print": {"id": "5", "comments": [root]}}}}))
    d = c.get("/api/browse/printables/models/5/comments").json()
    assert d["next_offset"] is None
    top = d["comments"][0]
    assert top["author"] == "ann" and top["avatar"] == "https://media.printables.com/media/a.png" and top["images"] == ["https://media.printables.com/media/p.png"]
    assert [r["text"] for r in top["replies"]] == ["thanks"]
    assert c.get("/api/browse/printables/models/5/comments", params={"offset": -1}).status_code == 400


def test_search_sort_category_and_makes_filter_go_into_the_query_safely(env):
    app, c, _ = env
    seen = []
    mock(app, graphql({"SearchModels": lambda b: (seen.append(b["query"]), SEARCH)[1]}))
    assert c.get("/api/browse/printables/search", params={"q": "frog", "sort": "rating", "category": "7", "makes": "true"}).status_code == 200
    assert "ordering: rating, categoryId: 7, hasMake: true" in seen[0]
    c.get("/api/browse/printables/search", params={"q": "frog"})
    assert "ordering: best_match" in seen[1] and "categoryId" not in seen[1] and "hasMake" not in seen[1]
    c.get("/api/browse/printables/search")
    assert "ordering: popular" in seen[2]
    assert c.get("/api/browse/printables/search", params={"sort": "x} evil {"}).status_code == 502   # unknown sort never reaches the query
    assert c.get("/api/browse/printables/search", params={"category": "1;drop"}).status_code == 400
    assert len(seen) == 3


def test_categories_and_source_options(env):
    app, c, _ = env
    mock(app, graphql({"Categories": lambda b: {"data": {"categories": [{"id": "1", "name": "Toys"}, {"id": None, "name": "x"}]}}}))
    assert c.get("/api/browse/printables/categories").json() == [{"id": "1", "name": "Toys"}]
    src = c.get("/api/browse/sources").json()[0]
    assert src["makes_filter"] is True and [s["id"] for s in src["sorts"]] == ["", "latest", "rating", "popular"]
