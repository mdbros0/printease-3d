"""Printer on/off: PrintEase 3D asks Home Assistant, whose guarded scripts switch the plug."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import json
import pytest
from test_api_library import env  # noqa: F401
from fakes import IDLE, PRINTING

from printhub.cc2.state import PrinterState
from printhub.ha_bridge import HABridge

OFF = PrinterState.offline()


@pytest.fixture
def ha(env):  # noqa: F811
    app, c, _ = env
    asked = []
    app.state.ha = SimpleNamespace(power=lambda on: asked.append(on) or True, stop=lambda: None)
    return app, c, asked


def test_config_says_whether_power_can_be_switched(env):  # noqa: F811
    app, c, _ = env
    assert c.get("/api/config").json()["power"] is False
    r = c.post("/api/power", json={"on": True})
    assert r.status_code == 409 and "Home Assistant" in r.json()["detail"]
    app.state.ha = SimpleNamespace(stop=lambda: None)
    assert c.get("/api/config").json()["power"] is True


def test_on_when_offline_and_off_when_idle_and_cool(ha):
    app, c, asked = ha
    app.state.link.state = OFF
    assert c.post("/api/power", json={"on": True}).status_code == 200
    app.state.link.state = IDLE
    assert c.post("/api/power", json={"on": False}).status_code == 200
    assert asked == [True, False]
    assert [a["action"] for a in c.get("/api/actions").json()].count("power") == 2


@pytest.mark.parametrize("state,why", [
    (PRINTING, "printing"), (replace(PRINTING, state="paused"), "paused"), (replace(IDLE, state="file transferring"), "file transferring"),
    (replace(IDLE, nozzle_c=120.0), "120"), (replace(IDLE, nozzle_c=None), "nozzle"), (replace(IDLE, nozzle_target=200), "heating"),
    (replace(IDLE, bed_target=60), "heating"), (replace(IDLE, bed_target=None), "heater state"), (OFF, "already off")])
def test_off_is_refused_unless_idle_and_cool(ha, state, why):
    app, c, asked = ha
    app.state.link.state = state
    r = c.post("/api/power", json={"on": False})
    assert r.status_code == 409 and why in r.json()["detail"] and asked == []


def test_off_is_refused_while_a_scheduled_print_is_due(ha):
    app, c, asked = ha
    app.state.link.state = IDLE
    soon = datetime.now(timezone.utc) + timedelta(minutes=55)
    app.state.scheduler.waiting = lambda: {"start_at": soon.isoformat(), "payload": {"name": "Miles"}}
    r = c.post("/api/power", json={"on": False})
    assert r.status_code == 409 and "Miles" in r.json()["detail"] and asked == []
    app.state.scheduler.waiting = lambda: {"start_at": (soon + timedelta(hours=3)).isoformat(), "payload": {"name": "Miles"}}
    assert c.post("/api/power", json={"on": False}).status_code == 200


def test_only_the_app_may_switch_power_and_a_lost_broker_says_so(ha):
    app, c, asked = ha
    app.state.link.state = OFF
    app.state.ha.power = lambda on: False
    r = c.post("/api/power", json={"on": True})
    assert r.status_code == 503 and "Home Assistant" in r.json()["detail"]
    app.state.ha.refused = True
    r = c.post("/api/power", json={"on": True})
    assert r.status_code == 503 and "refused" in r.json()["detail"]
    assert c.post("/api/power", json={}).status_code == 422
    c.cookies.clear()
    r = c.post("/api/power", json={"on": True}, headers={"Authorization": f"Bearer {app.state.mcp_key}"})
    assert r.status_code == 403


def test_the_request_is_one_fresh_message_and_never_kept_for_later():
    pubs, up = [], [True]
    client = SimpleNamespace(is_connected=lambda: up[0], publish=lambda t, p, qos=0, retain=False: pubs.append((t, json.loads(p), qos, retain)))
    b = HABridge(client)
    assert b.power(False) is True
    (t, p, qos, retain), = pubs
    assert t == "printhub/cc2/power_request" and p["state"] == "off" and p["at"] > 0 and qos == 0 and retain is False
    up[0] = False   # a request sent later could cut the power at the wrong moment
    assert b.power(False) is False and len(pubs) == 1


def test_not_safe_on_old_news_or_while_a_print_is_on_its_way(ha):
    from printhub.power_rules import power_block
    app, c, asked = ha
    st = app.state
    st.link.state = IDLE
    assert power_block(st) is None
    st.link.heard_age = lambda: 16.0  # Wi-Fi gone, but the link only gives up after 65 s
    assert "no news" in power_block(st)
    st.link.heard_age = lambda: 11.0
    assert power_block(st) is None
    st.scheduler.starting = True
    assert "sent or started" in power_block(st) and c.post("/api/power", json={"on": False}).status_code == 409
    st.scheduler.starting = False
    now = [100.0]
    st.gate.hold.clock = lambda: now[0]
    with pytest.raises(RuntimeError), st.gate.hold:
        assert power_block(st)
        raise RuntimeError("the send failed")
    now[0] += 59
    assert power_block(st)
    now[0] += 2
    assert power_block(st) is None and asked == []


def test_sending_a_file_or_a_start_holds_the_power(ha):
    from printhub.power_rules import power_block
    app, c, _ = ha
    st, seen = app.state, []
    st.link.state = IDLE
    st.http.upload = lambda data, name: seen.append(power_block(st)) or {}
    assert c.post("/api/files/upload", files={"file": ("a.gcode", b"G1", "text/plain")}).status_code == 200
    assert seen[0] and power_block(st)
