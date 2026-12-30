import asyncio
import base64
import json

import pytest
from fastapi.testclient import TestClient

from printhub import auth
from printhub.app import create_app
from printhub.config import Settings
from printhub.db import open_db
from printhub.events import Event
from printhub.push import PushService

from fakes import FakeLink

SUB = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {"p256dh": "P", "auth": "A"}}
SUB2 = {"endpoint": "https://web.push.apple.com/QWxp", "keys": {"p256dh": "P2", "auth": "A2"}}
EV = Event("finished", "Print finished", "tag.gcode is done", snapshot=True)


class Sender:
    def __init__(self, status=None):
        self.status = status or {}
        self.sent: list[tuple[str, dict]] = []

    def __call__(self, sub, data, vapid, claims):
        self.sent.append((sub["endpoint"], json.loads(data)))
        assert vapid is not None and claims["sub"].startswith("mailto:")
        return self.status.get(sub["endpoint"], 201)


@pytest.fixture
def svc(tmp_path):
    sender = Sender()
    return PushService(open_db(tmp_path / "db"), tmp_path, sender=sender), sender


def run(c):
    return asyncio.run(c)


def test_vapid_key_created_once_and_public_key_is_p256_point(tmp_path):
    a = PushService(open_db(tmp_path / "db"), tmp_path, sender=Sender())
    b = PushService(open_db(tmp_path / "db"), tmp_path, sender=Sender())
    assert a.public_key() == b.public_key()
    raw = base64.urlsafe_b64decode(a.public_key() + "==")
    assert len(raw) == 65 and raw[0] == 4  # uncompressed P-256 point, what pushManager wants
    assert (tmp_path / "vapid_private.pem").is_file()


def test_subscribe_dedups_by_endpoint(svc):
    s, _ = svc
    s.subscribe(SUB)
    s.subscribe({**SUB, "keys": {"p256dh": "new", "auth": "A"}})
    assert s.subscriptions() == [{**SUB, "keys": {"p256dh": "new", "auth": "A"}}]


@pytest.mark.parametrize("bad", [
    {"endpoint": "http://fcm.googleapis.com/x", "keys": {"p256dh": "P", "auth": "A"}},  # not https
    {"endpoint": "https://192.168.1.50/x", "keys": {"p256dh": "P", "auth": "A"}},  # not a push service
    {"endpoint": "https://evil.example/fcm.googleapis.com", "keys": {"p256dh": "P", "auth": "A"}},
    {"endpoint": "https://fcm.googleapis.com/x", "keys": {"p256dh": "P"}},  # no auth key
    {"endpoint": "https://fcm.googleapis.com/x"}])
def test_subscribe_rejects_bad_subscriptions(svc, bad):
    s, _ = svc
    with pytest.raises(ValueError):
        s.subscribe(bad)


def test_notify_sends_to_everyone_with_snapshot_link(svc, tmp_path):
    s, sender = svc
    s.subscribe(SUB)
    s.subscribe(SUB2)
    r = run(s.notify(EV, b"\xff\xd8jpeg\xff\xd9"))
    assert r == {"sent": 2, "removed": 0}
    (ep, payload), _ = sender.sent
    assert payload["title"] == "Print finished" and payload["body"] == "tag.gcode is done"
    assert payload["tag"] == "finished" and payload["image"].startswith("/api/push/snap/")
    token = payload["image"].rsplit("/", 1)[1].removesuffix(".jpg")
    assert s.snapshot_path(token).read_bytes() == b"\xff\xd8jpeg\xff\xd9"


def test_no_snapshot_no_image(svc):
    s, sender = svc
    s.subscribe(SUB)
    run(s.notify(Event("paused", "Paused", "x"), None))
    assert "image" not in sender.sent[0][1]


@pytest.mark.parametrize("status", [404, 410])
def test_gone_endpoint_is_removed(svc, status):
    s, sender = svc
    s.subscribe(SUB)
    s.subscribe(SUB2)
    sender.status[SUB["endpoint"]] = status
    assert run(s.notify(EV, None)) == {"sent": 1, "removed": 1}
    assert [x["endpoint"] for x in s.subscriptions()] == [SUB2["endpoint"]]


def test_other_failures_keep_the_subscription(svc):
    s, sender = svc
    s.subscribe(SUB)
    sender.status[SUB["endpoint"]] = 500
    assert run(s.notify(EV, None)) == {"sent": 0, "removed": 0}
    assert len(s.subscriptions()) == 1


def test_sender_exception_does_not_stop_others(tmp_path):
    def flaky(sub, data, vapid, claims):
        if "fcm" in sub["endpoint"]:
            raise OSError("network down")
        return 201
    s = PushService(open_db(tmp_path / "db"), tmp_path, sender=flaky)
    s.subscribe(SUB)
    s.subscribe(SUB2)
    assert run(s.notify(EV, None)) == {"sent": 1, "removed": 0}


def test_bad_snapshot_token_rejected(svc):
    s, _ = svc
    for t in ["../../printhub.db", "abc", "z" * 32]:
        assert s.snapshot_path(t) is None


# --- routes --------------------------------------------------------------------------------------------

@pytest.fixture
def api(tmp_path):
    sender = Sender()
    push = PushService(open_db(tmp_path / "pushdb"), tmp_path, sender=sender)
    app = create_app(Settings(token="t", data_dir=tmp_path), link=FakeLink(), camera=_NoCam(), push=push)
    with TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50000)) as c:
        auth.set_pin(app.state.db, "4826")
        c.post("/api/auth/login", json={"pin": "4826"})
        yield app, c, sender


class _NoCam:
    async def start(self): pass
    async def stop(self): pass
    async def snapshot(self, timeout=5.0): return b"\xff\xd8x\xff\xd9"


def test_routes_key_subscribe_test(api):
    app, c, sender = api
    assert c.get("/api/push/key").json()["key"] == app.state.push.public_key()
    assert c.post("/api/push/subscribe", json=SUB).status_code == 200
    assert c.post("/api/push/subscribe", json={"endpoint": "https://10.0.0.1/x",
                                                "keys": {"p256dh": "P", "auth": "A"}}).status_code == 400
    r = c.post("/api/push/test")
    assert r.status_code == 200 and r.json()["sent"] == 1
    assert sender.sent[0][1]["tag"] == "test"
    img = sender.sent[0][1]["image"]
    assert c.get(img).content == b"\xff\xd8x\xff\xd9"


def test_snapshot_link_works_without_cookie_but_only_with_real_token(api):
    app, c, sender = api
    c.post("/api/push/subscribe", json=SUB)
    c.post("/api/push/test")
    img = sender.sent[0][1]["image"]
    c.cookies.clear()  # the OS fetches notification images without our cookie
    assert c.get(img).status_code == 200
    assert c.get("/api/push/snap/" + "0" * 32 + ".jpg").status_code == 404


def test_unsubscribe(api):
    app, c, sender = api
    c.post("/api/push/subscribe", json=SUB)
    assert c.post("/api/push/unsubscribe", json={"endpoint": SUB["endpoint"]}).status_code == 200
    assert app.state.push.subscriptions() == []


def test_push_routes_need_the_app_session(api):
    app, c, sender = api
    m = TestClient(app, base_url="https://testserver", headers={"Authorization": f"Bearer {app.state.mcp_key}"})
    assert m.post("/api/push/subscribe", json=SUB).status_code == 403
    c.cookies.clear()
    assert c.get("/api/push/key").status_code == 401
    assert c.post("/api/push/test").status_code == 401


def test_events_task_pushes_state_changes(tmp_path):
    """End to end inside the app: a state change from the link becomes a push."""
    import time
    from dataclasses import replace

    from fakes import IDLE

    sender = Sender()
    link = FakeLink(IDLE)
    push = PushService(open_db(tmp_path / "pushdb"), tmp_path, sender=sender)
    app = create_app(Settings(token="t", data_dir=tmp_path), link=link, camera=_NoCam(), push=push)
    push.subscribe(SUB)
    with TestClient(app):
        for _ in range(50):
            if link.subs:
                break
            time.sleep(0.02)
        link.push(replace(IDLE, state="printing", filename="tag.gcode", layer=1))
        for _ in range(100):
            if sender.sent:
                break
            time.sleep(0.02)
    assert sender.sent and sender.sent[0][1]["tag"] == "started"


# --- per-event preferences (stored server-side) -----------------------------------------------------

def test_prefs_default_all_on_and_persist(svc, tmp_path):
    s, _ = svc
    from printhub.events import KINDS
    assert s.prefs() == {k: True for k in KINDS}
    s.set_prefs({"first_layer_done": False})
    again = PushService(s.db, tmp_path, sender=Sender())
    assert again.prefs()["first_layer_done"] is False and again.prefs()["finished"] is True


def test_prefs_reject_unknown_kinds_and_non_bools(svc):
    s, _ = svc
    for bad in ({"nope": True}, {"finished": "yes"}):
        with pytest.raises(ValueError):
            s.set_prefs(bad)


def test_muted_kind_not_sent_but_test_always_is(svc):
    s, sender = svc
    s.subscribe(SUB)
    s.set_prefs({"finished": False})
    assert run(s.notify(EV, None))["sent"] == 0 and sender.sent == []
    assert run(s.notify(Event("test", "PrintEase 3D", "x"), None))["sent"] == 1


def test_notification_opens_live(svc):
    s, sender = svc
    s.subscribe(SUB)
    run(s.notify(EV, None))
    assert sender.sent[0][1]["url"] == "/#live"


def test_prefs_routes(api):
    app, c, sender = api
    assert c.get("/api/push/prefs").json()["paused"] is True
    assert c.put("/api/push/prefs", json={"paused": False}).json()["paused"] is False
    assert c.put("/api/push/prefs", json={"bogus": False}).status_code == 400
    m = TestClient(app, base_url="https://testserver", headers={"Authorization": f"Bearer {app.state.mcp_key}"})
    assert m.put("/api/push/prefs", json={"paused": True}).status_code == 403


def test_notification_opens_the_events_link_else_live(svc):
    import json as _json
    s, sender = svc
    s.subscribe(SUB)
    run(s.notify(Event("finished", "Done", "x", url="/#library/history/7"), None))
    run(s.notify(Event("paused", "Paused", "x"), None))
    urls = [(_json.loads(p) if isinstance(p, str) else p)["url"] for _, p, *_ in sender.sent]
    assert urls == ["/#library/history/7", "/#live"]


def test_link_print_only_for_finished_with_a_print():
    from printhub.events import link_print
    assert link_print(Event("finished", "t", "b"), 7).url == "/#library/history/7"
    assert link_print(Event("finished", "t", "b"), None).url is None
    assert link_print(Event("paused", "t", "b"), 7).url is None


# --- retries ------------------------------------------------------------------------------------------

def _retrying(s, results):
    """Sender answering `results` in turn (an exception is raised), without real waiting. Returns bodies sent."""
    bodies = []

    def sender(sub, data, vapid, claims):
        bodies.append(json.loads(data)["body"])
        r = results.pop(0) if results else 201
        if isinstance(r, Exception):
            raise r
        return r

    async def no_sleep(_s):
        pauses.append(_s)
    pauses = []
    s.sender, s.sleep = sender, no_sleep
    return bodies, pauses


async def _drain(s):
    while s._retries:
        await asyncio.gather(*s._retries.values(), return_exceptions=True)
        await asyncio.sleep(0)


def test_a_failed_push_is_sent_again_until_it_arrives(svc):
    s, _ = svc
    s.subscribe(SUB)
    bodies, pauses = _retrying(s, [OSError("no network"), 0, 503, 429, OSError("x")])

    async def go():
        assert (await s.notify(EV, None))["sent"] == 0
        await _drain(s)
    run(go())
    assert len(bodies) == 6 and pauses == [5, 15, 40, 60, 120]
    assert bodies[1] == "tag.gcode is done" and bodies[-1].startswith("tag.gcode is done (at ")


def test_retries_end_after_an_hour_and_refusals_are_not_retried(svc):
    from printhub.push import RETRY_S
    s, _ = svc
    s.subscribe(SUB)
    bodies, _p = _retrying(s, [500] * 50)

    async def go():
        await s.notify(EV, None)
        await _drain(s)
    run(go())
    assert len(bodies) == 1 + len(RETRY_S) and 3000 <= sum(RETRY_S) <= 3600
    bodies, _p = _retrying(s, [400])
    run(go())
    assert len(bodies) == 1


def test_a_waiting_retry_blocks_nothing_and_a_newer_alert_replaces_it(svc):
    s, _ = svc
    s.subscribe(SUB)
    bodies, _p = _retrying(s, [OSError("x")])
    s.sleep = asyncio.sleep  # a real pause: the retry is still waiting

    async def go():
        await asyncio.wait_for(s.notify(EV, None), 2)
        assert len(s._retries) == 1
        assert (await asyncio.wait_for(s.notify(Event("paused", "Paused", "p"), None), 2))["sent"] == 1
        assert (await s.notify(Event("finished", "Done", "newer"), None))["sent"] == 1
        await asyncio.sleep(0)
        assert not s._retries
    run(go())
    assert bodies == ["tag.gcode is done", "p", "newer"]


def test_unsubscribing_or_stopping_ends_the_retry(svc):
    s, _ = svc
    s.subscribe(SUB)
    bodies, _p = _retrying(s, [500] * 9)

    async def go():
        await s.notify(EV, None)
        s.unsubscribe(SUB["endpoint"])
        await _drain(s)
    run(go())
    assert len(bodies) == 1


def test_a_failed_push_never_logs_the_secret_endpoint(svc, caplog):
    s, _ = svc
    s.subscribe(SUB)
    _retrying(s, [OSError("Max retries exceeded with url: /fcm/send/abc")])
    run(s.notify(EV, None))
    assert "failed" in caplog.text and "/fcm/send/abc" not in caplog.text
