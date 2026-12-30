import json

import httpx

from test_api_browse import mock
from test_api_library import env  # noqa: F401  (fixture)

CDN = "https://makerworld.bblmw.com/x/a.png"
DESIGN = {"id": 7, "title": "Star", "designCreator": {"name": "bo", "avatar": CDN}, "coverUrl": CDN, "likeCount": 3, "downloadCount": 9,
          "printCount": 2, "collectionCount": 1, "createTime": "2025-09-01T17:32:53Z", "license": "Standard Digital File License",
          "summary": "<commercialme><commercialtitle>Tip me</commercialtitle></commercialme><p>Hello <b>there</b></p><script>x()</script>",
          "tags": ["fidget"], "categories": [{"name": "Toys"}], "defaultInstanceId": 70,
          "designExtension": {"design_pictures": [{"url": CDN}, {"url": "https://evil.example/a.png"}]},
          "instances": [{"id": 70, "title": "0.2 layer / 15% infill", "summary": "<p>PLA</p>", "createTime": "2025-09-01T17:33:14Z",
                         "ratingScoreTotal": 49, "ratingCount": 10, "printCount": 5, "needAms": False,
                         "instanceFilaments": [{"type": "PLA", "color": "#5E43B7", "usedG": "85"}],
                         "pictures": [{"url": CDN, "isRealLifePhoto": 1}, {"url": "https://makerworld.bblmw.com/x/cover.gif", "isRealLifePhoto": 0}],
                         "extention": {"modelInfo": {"f3mf": {"size": 100}, "compatibility": {"devProductName": "P1S", "nozzleDiameter": 0.4},
                                                     "otherCompatibility": [{"devProductName": "X1"}],
                                                     "plates": [{"thumbnail": {"url": CDN}, "prediction": 7200, "weight": 85,
                                                                 "filaments": [{"type": "PLA"}]}]}}}]}


def handler(seen):
    def h(req: httpx.Request) -> httpx.Response:
        seen.append((req.url.path, req.headers.get("authorization")))
        p = req.url.path
        if p == "/v1/search-service/select/design2":
            return httpx.Response(200, json={"total": 1, "hits": [{"id": 7, "title": "Star", "designCreator": {"name": "bo"}, "cover": CDN,
                                                                   "likeCount": 3, "downloadCount": 9}]})
        if p == "/v1/design-service/design/7":
            return httpx.Response(200, json=DESIGN)
        if p == "/v1/comment-service/commentandrating":
            return httpx.Response(200, json={"total": 2, "hits": [
                {"type": 2, "ratingItem": {"id": 1, "score": 5, "content": "Great", "replyCount": 1, "likeCount": 4, "createTime": "2026-01-01T00:00:00Z",
                                           "creator": {"name": "cy", "avatar": CDN}, "images": [CDN, "https://evil.example/p.jpg"]}},
                {"type": 1, "comment": {"id": 2, "content": "Thanks", "user": {"name": "di"}, "images": []}}]})
        if p == "/v1/comment-service/rating/1/reply":
            return httpx.Response(200, json={"total": 1, "hits": [{"id": 5, "content": "Thanks!", "likeCount": 2, "createTime": "2026-01-02T00:00:00Z",
                                                                  "creator": {"name": "bo", "avatar": CDN}}]})
        if p == "/v1/design-service/instance/70/f3mf":
            if not req.headers.get("authorization"):
                return httpx.Response(403, json={"code": 1, "error": "Please log in to download models."})
            return httpx.Response(200, json={"name": "x", "url": "https://cdn.example.com/x.3mf?sig=1"})
        if p == "/v1/user-service/user/login":
            body = json.loads(req.content)
            if body.get("code") == "123456":
                return httpx.Response(200, json={"accessToken": "tok", "expiresIn": 7776000})
            if body.get("password") == "pw":
                return httpx.Response(200, json={"accessToken": "", "loginType": "verifyCode"})
            return httpx.Response(400, json={"code": 400, "error": "wrong password"})
        if p == "/v1/user-service/user/sendemail/code":
            return httpx.Response(200, content=b"")
        return httpx.Response(404)
    return h


def test_search_and_detail(env):
    app, c, _ = env
    seen = []
    mock(app, handler(seen))
    r = c.get("/api/browse/makerworld/search", params={"q": "star", "sort": "likeCount"})
    assert r.json()["items"] == [{"source": "makerworld", "id": "7", "name": "Star", "author": "bo", "thumbnail": CDN + "?x-oss-process=image/resize,w_640",
                                  "downloads": 9, "likes": 3, "rating": None}]
    assert c.get("/api/browse/makerworld/search", params={"sort": "bogus"}).status_code == 502
    d = c.get("/api/browse/makerworld/models/7").json()
    assert d["images"] == [CDN + "?x-oss-process=image/resize,w_1000"] and d["rating"] == {"avg": 4.9, "count": 10} and d["category"] == "Toys" and d["tags"] == ["fidget"]
    assert d["blocks"] == [{"type": "p", "text": [{"text": "Hello "}, {"text": "there", "b": 1}]}]   # tip box and script dropped
    assert d["files"] == [{"id": "70", "type": "3mf", "name": "0.2 layer _ 15% infill.3mf", "size": 100, "note": "PLA",
                           "created": "2025-09-01", "preview": CDN, "hours": 2.0, "grams": 85.0,
                           "filaments": [{"type": "PLA", "color": "#5E43B7", "grams": 85.0}], "printers": ["P1S", "X1"], "prints": 5,
                           "needs_ams": False, "rating": {"avg": 4.9, "count": 10}}]
    assert d["designer_print"] == {"hours": 2.0, "grams": 85.0, "nozzles": [0.4], "materials": ["PLA"], "printer": "P1S"}


def test_download_needs_the_bambu_login_then_uses_it(env):
    app, c, _ = env
    seen = []
    mock(app, handler(seen))
    body = {"id": "7", "file_id": "70", "file_type": "3mf", "name": "a.3mf"}
    r = c.post("/api/browse/makerworld/import", json=body)
    assert r.status_code == 502 and "when signed in" in r.json()["detail"]
    assert c.get("/api/accounts/bambu").json() == {"connected": False}
    assert c.post("/api/accounts/bambu/login", json={"email": "a@b.c", "password": "no"}).status_code == 400
    assert c.post("/api/accounts/bambu/login", json={"email": "a@b.c", "password": "pw"}).json() == {"status": "code_needed"}
    assert c.post("/api/accounts/bambu/login", json={"email": "a@b.c"}).json() == {"status": "code_needed"}   # no password needed
    assert c.post("/api/accounts/bambu/login", json={"email": "a@b.c", "code": "123456"}).json() == {"status": "ok"}
    assert c.get("/api/accounts/bambu").json() == {"connected": True}
    assert "pw" not in (app.state.settings.data_dir / "bambu.json").read_text()
    c.post("/api/browse/makerworld/import", json=body)       # fails later at the fake CDN, but the link was fetched with the token
    assert ("/v1/design-service/instance/70/f3mf", "Bearer tok") in seen
    assert c.delete("/api/accounts/bambu").json() == {"connected": False}


def test_comments_mix_reviews_and_comments(env):
    app, c, _ = env
    mock(app, handler([]))
    r = c.get("/api/browse/makerworld/models/7/comments").json()
    assert r["next_offset"] is None
    assert r["comments"][0] == {"id": "r1", "author": "cy", "avatar": CDN, "created": "2026-01-01", "text": "Great", "images": [CDN],
                                "replies": [{"id": "p5", "author": "bo", "avatar": CDN, "created": "2026-01-02", "text": "Thanks!", "images": [],
                                             "replies": [], "stars": None, "likes": 2}], "stars": 5, "likes": 4}
    assert r["comments"][1]["id"] == "c2" and r["comments"][1]["stars"] is None


def test_detail_starts_with_the_cover_picture(env, monkeypatch):  # noqa: F811
    # MakerWorld's design_pictures leave out the cover the search card shows (Dec 17, design 3597172)
    from printhub import browse
    seen = []
    cover = "https://makerworld.bblmw.com/x/cover.jpeg"
    design = {**DESIGN, "coverUrl": cover}
    app, c, tmp = env

    def h(req):
        if req.url.path == "/v1/design-service/design/7":
            return httpx.Response(200, json=design)
        return handler(seen)(req)
    mock(app, h)
    d = c.get("/api/browse/makerworld/models/7").json()
    w = "?x-oss-process=image/resize,w_1000"
    assert d["images"] == [cover + w, CDN + w]
    # a cover that is also among the pictures is not shown twice
    design["coverUrl"] = CDN
    d = c.get("/api/browse/makerworld/models/7").json()
    assert d["images"] == [CDN + w]
