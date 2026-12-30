"""Prusa account sign-in for Printables downloads, and MakerWorld's feeds, date filter and categories."""
import asyncio
import json
import time
from urllib.parse import parse_qs

import httpx
import pytest

from printhub import browse, prusa
from test_api_library import env  # noqa: F401  (fixture)

TOKENS = {"access_token": "acc-1", "refresh_token": "ref-1", "expires_in": 3600}


def client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def run(coro):
    return asyncio.run(coro)


def test_browser_sign_in_swaps_the_link_for_tokens(tmp_path):
    seen = {}

    def handler(req):
        seen.update({k: v[0] for k, v in parse_qs(req.content.decode()).items()})
        return httpx.Response(200, json=TOKENS)

    url = prusa.start_sign_in(tmp_path)
    q = parse_qs(url.split("?", 1)[1])
    assert q["redirect_uri"] == ["prusaslicer://login"] and q["code_challenge_method"] == ["S256"]
    run(prusa.finish_sign_in(client(handler), tmp_path, "prusaslicer://login?code=abc123&x=1", prusa.pending(tmp_path)))
    assert seen["grant_type"] == "authorization_code" and seen["code"] == "abc123" and seen["code_verifier"]
    assert prusa.connected(tmp_path)
    prusa.logout(tmp_path)
    assert not prusa.connected(tmp_path)


def test_something_else_than_a_sign_in_link_is_refused(tmp_path):
    with pytest.raises(prusa.PrusaError, match="not a Prusa sign-in link"):
        run(prusa.finish_sign_in(client(lambda r: httpx.Response(200)), tmp_path, "https://account.prusa3d.com/", "v"))


def test_expired_token_is_renewed_and_a_refused_renewal_signs_out(tmp_path):
    (tmp_path / "printables.json").write_text(json.dumps({"access": "old", "refresh": "ref-0", "expires_at": time.time() - 5}))
    assert run(prusa.token(client(lambda r: httpx.Response(200, json=TOKENS)), tmp_path)) == "acc-1"
    (tmp_path / "printables.json").write_text(json.dumps({"access": "old", "refresh": "ref-0", "expires_at": 0}))
    refused = lambda r: httpx.Response(400, json={"error": "invalid_grant"})  # noqa: E731
    assert run(prusa.token(client(refused), tmp_path)) is None
    assert not prusa.connected(tmp_path)


def test_printables_download_sends_the_account_token(tmp_path):
    (tmp_path / "printables.json").write_text(json.dumps({"access": "acc-9", "refresh": "r", "expires_at": time.time() + 999}))
    seen = []

    def handler(req):
        seen.append(req.headers.get("authorization"))
        return httpx.Response(200, json={"data": {"getDownloadLink": {"ok": True, "output": {"link": "https://files.printables.com/a.stl"}}}})

    link = run(browse.Printables(client(handler), tmp_path).download_link("1", "2", "stl"))
    assert link.endswith("a.stl") and seen == ["Bearer acc-9"]


def test_human_check_without_an_account_says_where_to_sign_in(tmp_path):
    handler = lambda r: httpx.Response(200, json={"data": {"getDownloadLink": {"ok": False, "errors": [{"messages": ["turnstile_verification_failed"]}]}}})  # noqa: E731
    with pytest.raises(browse.BrowseError, match="when signed in"):
        run(browse.Printables(client(handler), tmp_path).download_link("1", "2", "stl"))


def maker(tmp_path, reply):
    calls = []

    def handler(req):
        calls.append((req.url.path, dict(req.url.params), req.headers.get("authorization")))
        return reply(req)

    return browse.MakerWorld(client(handler), tmp_path), calls


HITS = lambda r: httpx.Response(200, json={"hits": [{"id": 5, "title": "A"}, {"design": {"id": 6, "title": "B"}}]})  # noqa: E731


def test_makerworld_feeds_use_their_own_endpoints(tmp_path):
    site, calls = maker(tmp_path, HITS)
    assert [i["name"] for i in run(site.search("", 2, "foryou"))] == ["A", "B"]
    run(site.search("", 1, "trending"))
    assert calls[0][0].endswith("/design-recommend-service/my/for-you") and calls[0][1]["offset"] == str(browse.PAGE)
    assert calls[1][0].endswith("/search-service/select/design/nav") and calls[1][1]["navKey"] == "Trending"


def test_makerworld_search_text_beats_the_feed_and_takes_date_and_category(tmp_path):
    site, calls = maker(tmp_path, HITS)
    run(site.search("stand", 1, "foryou", category="800", days=7))
    path, params, _ = calls[0]
    assert path.endswith("/select/design2") and params["keyword"] == "stand" and "orderBy" not in params
    assert params["categories"] == "800" and params["designCreateSince"] == "7"
    with pytest.raises(browse.BrowseError):
        run(site.search("", 1, "", days=12))


def test_following_needs_the_bambu_login(tmp_path):
    site, _ = maker(tmp_path, HITS)
    with pytest.raises(browse.BrowseError, match="Me -> Accounts"):
        run(site.search("", 1, "following"))


def test_makerworld_categories_come_from_the_site(tmp_path):
    browse._MW_CATEGORIES.clear()
    navs = {"navs": [{"key": "Foryou", "name": "For You"}, {"key": "category_700", "name": "Tools"}]}
    site, _ = maker(tmp_path, lambda r: httpx.Response(200, json=navs))
    assert run(site.categories()) == [{"id": "700", "name": "Tools"}]


def test_printables_sign_in_asks_before_borrowing_prusaslicers_link(env, monkeypatch):  # noqa: F811
    from printhub.api import accounts
    from test_prusa_link import FakeRegistry
    app, c, _ = env
    monkeypatch.setattr(accounts.sys, "platform", "win32")
    monkeypatch.setattr(accounts, "is_local", lambda r: False)
    reg = FakeRegistry(monkeypatch, "slicer")
    start = "/api/accounts/printables/start"
    assert c.post(start).status_code == 409              # from a phone: says where to do it
    monkeypatch.setattr(accounts, "is_local", lambda r: True)
    assert c.post(start).json() == {"ask": True} and reg.value == "slicer"
    assert c.post(start, json={"borrow": True}).json()["url"].startswith("https://account.prusa3d.com/")
    assert reg.value != "slicer"
    assert c.get("/api/accounts/printables").json() == {"connected": False} and reg.value != "slicer"   # still under way
    prusa.clear_pending(app.state.settings.data_dir)
    c.get("/api/accounts/printables")
    assert reg.value == "slicer"
