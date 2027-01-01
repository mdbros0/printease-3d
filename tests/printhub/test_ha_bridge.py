import inspect
import json
import time

from printhub import ha_bridge
from printhub.cc2.state import PrinterState, Slot
from printhub.events import Event
from printhub.ha_bridge import HABridge
from printhub.power_rules import why_not_off


class Fake:
    def __init__(self):
        self.pubs = []

    def publish(self, topic, payload, qos=0, retain=False):
        self.pubs.append((topic, payload, retain))

    def __getattr__(self, name):
        raise AssertionError(f"bridge used client.{name}")


def mk():
    f = Fake()
    t = [0.0]
    b = HABridge(f, clock=lambda: t[0])
    return f, b, t


def state(**kw):
    return PrinterState(online=True, state=kw.pop("state", "printing"), canvas=[Slot(0, 0, "PLA", "x", "#fff", 1)], **kw)


def topics(f):
    return {t: p for t, p, _ in f.pubs}


def test_discovery_and_state():
    f, b, _ = mk()
    b.feed(state(progress=40, remaining_s=600), {0: 100})
    d = topics(f)
    assert json.loads(d["homeassistant/sensor/printhub_cc2/progress/config"])["state_topic"] == "printhub/cc2/progress"
    assert d["printhub/cc2/progress"] == "40" and d["printhub/cc2/remaining_min"] == "10"
    assert d["printhub/cc2/slot0_low"] == "ON" and d["printhub/cc2/slot0_g"] == "100"
    assert "homeassistant/image/printhub_cc2/preview/config" in d


def test_only_changes_and_throttle():
    f, b, t = mk()
    b.feed(state(progress=1))
    n = len(f.pubs)
    b.feed(state(progress=2))  # inside 2 s: skipped
    assert len(f.pubs) == n
    t[0] = 5
    b.feed(state(progress=2))
    assert [p for p in f.pubs[n:] if p[0] == "printhub/cc2/progress"]
    n = len(f.pubs)
    t[0] = 10
    b.feed(state(progress=2))  # unchanged values: nothing, not even availability
    assert f.pubs[n:] == []


def test_event_and_offline():
    f, b, _ = mk()
    b.event(Event("finished", "Print finished", "x is done"))
    d = json.loads(topics(f)["printhub/cc2/last_event_detail"])
    assert (d["kind"], d["title"], d["body"]) == ("finished", "Print finished", "x is done")
    b.event(Event("started", "s", "s"))  # not forwarded
    assert len(f.pubs) == 1
    b.feed(PrinterState.offline())
    assert topics(f)["printhub/cc2/state"] == "offline"


def test_publish_only():
    src = inspect.getsource(ha_bridge)
    for bad in (".subscribe(", "on_message", "link.", "request(", "command_topic"):
        assert bad not in src


def test_reconnect_republishes_and_state_change_bypasses_throttle():
    f, b, t = mk()
    b.feed(state(progress=1))
    n = len(f.pubs)
    b.feed(state(state="completed", progress=100))  # state changed: not throttled
    assert any(p[0] == "printhub/cc2/state" and p[1] == "completed" for p in f.pubs[n:])
    f.pubs.clear()
    f.on_connect(None, None, None, 0)
    t[0] = 1
    b.feed(state(state="completed", progress=100))
    assert any(p[0].endswith("/progress/config") for p in f.pubs) and any(p[0] == "printhub/cc2/state" for p in f.pubs)


def test_an_event_reaches_home_assistant_once():
    """force_update made HA count every message on any of the sensor's topics as a new event, and an availability
    topic made it replay the last one after each reconnect. One message per event, unique by its time."""
    f, b, _ = mk()
    b.event(Event("finished", "t", "b"))
    assert [(t, r) for t, _, r in f.pubs] == [("printhub/cc2/last_event_detail", False)]
    b.feed(state())
    cfg = json.loads(topics(f)["homeassistant/sensor/printhub_cc2/last_event/config"])
    assert "force_update" not in cfg and "availability_topic" not in cfg
    assert cfg["state_topic"] == cfg["json_attributes_topic"] == "printhub/cc2/last_event_detail"
    assert cfg["value_template"] == "{{ value_json.kind }}"
    assert cfg["unique_id"] == "printhub_cc2_last_event"  # same entity as before


def test_more_event_kinds_are_forwarded():
    f, b, _ = mk()
    want = {"finished": "finished", "error": "failed", "paused": "paused", "runout": "runout", "offline": "offline",
            "first_layer_done": "first_layer_done", "bed_cooled": "bed_cooled", "spool_low": "spool_low"}
    for k in want:
        b.event(Event(k, "t", "b"))
    assert [json.loads(p)["kind"] for _, p, _ in f.pubs] == list(want.values())


def test_next_scheduled_print():
    f, b, _ = mk()
    b.schedule(None)
    d = topics(f)
    assert json.loads(d["homeassistant/sensor/printhub_cc2/next_start/config"])["device_class"] == "timestamp"
    assert d["printhub/cc2/next_start"] == "None" and d["printhub/cc2/next_print"] == "None"
    job = {"start_at": "2026-12-24T03:00:00+00:00", "payload": {"slice_id": "a", "name": "Miles"}}
    b.schedule(job)
    d = topics(f)
    assert d["printhub/cc2/next_start"] == "2026-12-24T03:00:00+00:00" and d["printhub/cc2/next_print"] == "Miles"
    n = len(f.pubs)
    b.schedule(job)
    assert len(f.pubs) == n  # only changes
    f.on_connect(None, None, None, 0)
    assert topics(f).keys() and [p for t, p, _ in f.pubs[n:] if t == "printhub/cc2/next_print"] == ["Miles"]
    b.schedule({"start_at": "2026-12-24T03:00:00+00:00", "payload": {"filename": "x.gcode"}})
    assert topics(f)["printhub/cc2/next_print"] == "x.gcode"


def test_connect_resends_last_state_even_if_printer_is_quiet():
    f, b, _ = mk()
    b.feed(PrinterState.offline())  # published before the broker was connected (lost)
    f.pubs.clear()
    f.on_connect(None, None, None, 0)
    assert topics(f)["printhub/cc2/state"] == "offline"


def test_picture_goes_out_before_its_event(tmp_path):
    """HA attaches the preview image when the event arrives, so the new picture must already be there."""
    import asyncio
    from dataclasses import replace
    from types import SimpleNamespace

    from printhub.app import create_app
    from printhub.cc2.http import PrinterHttp
    from printhub.config import Settings
    from printhub.app import _watch_events
    from fakes import IDLE, TOKEN, FakeLink

    link = FakeLink(IDLE)
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path), link=link, http=PrinterHttp("127.0.0.1", TOKEN, timeout=1))
    order = []
    app.state.ha = SimpleNamespace(due=lambda _s: False, event=lambda e: order.append(e.kind), preview=lambda b: order.append("picture"))
    app.state.push = SimpleNamespace(prefs=lambda: {"paused": False}, next=None)  # muted in PrintEase 3D: HA still gets both

    async def snapshot(timeout=5):
        return b"jpg"
    app.state.camera = SimpleNamespace(snapshot=snapshot)

    async def go():
        q = asyncio.Queue()
        app.state.link = SimpleNamespace(subscribe=lambda: q, unsubscribe=lambda _q: None, state=IDLE)
        printing = replace(IDLE, state="printing", filename="a.gcode", layer=5, progress=10)
        for s in (printing, replace(printing, state="paused")):
            q.put_nowait(s)
        t = asyncio.create_task(_watch_events(app))
        await asyncio.sleep(0.3)
        t.cancel()
    asyncio.run(go())
    assert order == ["picture", "paused"]


# --- power safety -------------------------------------------------------------------------------------

def cool(**kw):
    return state(**{"state": "idle", "nozzle_c": 25.0, "nozzle_target": 0, "bed_c": 24.0, "bed_target": 0, **kw})


def test_safe_to_power_off_is_repeated_never_retained_and_expires():
    f, b, _ = mk()
    b.safety(None)
    b.safety(None)
    order = [t if t.endswith("availability") else json.loads(p)["safe"] for t, p, r in f.pubs
             if t in ("printhub/cc2/power_off", "printhub/cc2/availability")]
    assert order == [False, "printhub/cc2/availability", True, True]  # a reconnect must not bring back an old "safe"
    assert not any(r for t, _, r in f.pubs if t == "printhub/cc2/power_off")
    assert abs(json.loads(topics(f)["printhub/cc2/power_off"])["at"] - time.time()) < 5
    d = topics(f)
    for k in ("binary_sensor/printhub_cc2/safe_to_power_off", "sensor/printhub_cc2/power_off_reason"):
        cfg = json.loads(d[f"homeassistant/{k}/config"])
        assert cfg["expire_after"] == 60 and cfg["availability_topic"] == "printhub/cc2/availability"


def test_heating_or_unknown_is_never_safe():
    for s in (cool(bed_target=60), cool(nozzle_target=200), cool(nozzle_c=None), cool(nozzle_c=80.0), cool(bed_target=None),
              cool(state="creating timelapse"), cool(state="printing"), PrinterState.offline()):
        assert why_not_off(s, None), s
    assert why_not_off(cool(), None) is None


def test_busy_covers_heating_and_is_kept_while_contact_is_lost():
    f, b, t = mk()

    def busy(s):
        t[0] += 5
        b.feed(s)
        return topics(f)["printhub/cc2/busy"]
    assert busy(PrinterState.offline()) == "None"  # not known yet
    assert busy(cool()) == "OFF" and busy(PrinterState.offline()) == "OFF"  # switched off after a print
    assert busy(cool(bed_target=60)) == "ON"
    assert busy(cool(state="creating timelapse")) == "ON"
    assert busy(state()) == "ON" and busy(PrinterState.offline()) == "ON"  # power cut mid-print
    assert busy(cool()) == "OFF"


def test_activity_words_match_the_app():
    from printhub.power_rules import activity
    assert activity(PrinterState.offline()) == "Offline"
    assert activity(cool()) == "Idle" and activity(cool(bed_target=60)) == "Heating bed"
    assert activity(cool(bed_target=60, nozzle_target=200)) == "Heating nozzle & bed"
    assert activity(state(layer=0, sub_state=2901)) == "Auto leveling" and activity(state(layer=0, sub_state=2801)) == "Homing"
    assert activity(state(layer=0)) == "Starting" and activity(state(layer=3)) == "Printing"
    assert activity(state(state="loading filament")) == "Loading filament"


def test_a_long_outage_reaches_home_assistant_without_a_new_state(tmp_path, monkeypatch):
    """The link publishes "offline" once; the held alert must still go out."""
    import asyncio
    from dataclasses import replace
    from types import SimpleNamespace

    from fakes import IDLE, TOKEN, FakeLink
    from printhub import events
    from printhub.app import _watch_events, create_app
    from printhub.cc2.http import PrinterHttp
    from printhub.config import Settings

    monkeypatch.setattr(events, "OFFLINE_HOLD_S", 0.2)
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path), link=FakeLink(IDLE), http=PrinterHttp("127.0.0.1", TOKEN, timeout=1))
    got = []
    app.state.ha = SimpleNamespace(due=lambda _s: False, event=lambda e: got.append(e.kind), preview=lambda b: None)
    app.state.push = SimpleNamespace(prefs=lambda: {"offline": False, "started": False})

    async def go():
        q = asyncio.Queue()
        app.state.link = SimpleNamespace(subscribe=lambda: q, unsubscribe=lambda _q: None, state=IDLE)
        printing = replace(IDLE, state="printing", filename="a.gcode", layer=5, progress=10)
        for s in (printing, PrinterState.offline()):
            q.put_nowait(s)
        t = asyncio.create_task(_watch_events(app))
        await asyncio.sleep(0.1)
        assert got == []
        await asyncio.sleep(0.4)
        t.cancel()
    asyncio.run(go())
    assert got == ["offline"]


def test_a_state_change_right_after_a_feed_is_not_skipped():
    f, b, t = mk()
    b.feed(state())
    assert not b.due() and not b.due(state(progress=3))
    assert b.due(PrinterState.offline()) and b.due(cool())


def _code(value):
    from types import SimpleNamespace

    return SimpleNamespace(value=value, is_failure=value >= 0x80)


def test_refused_login_is_remembered_logged_once_and_cleared(caplog):
    f, b, _ = mk()
    b.feed(state(progress=1))
    n = len(f.pubs)
    for _ in range(3):
        b._on_connect(f, None, None, _code(0x87), None)
    assert b.refused and len(f.pubs) == n  # nothing is sent over a refused connection
    assert len([r for r in caplog.records if "refused" in r.getMessage()]) == 1
    b._on_connect(f, None, None, _code(0), None)
    assert not b.refused and len(f.pubs) > n


def test_other_connect_failure_is_not_a_refused_login():
    f, b, _ = mk()
    b._on_connect(f, None, None, _code(0x88), None)  # server unavailable
    assert not b.refused and f.pubs == []


def test_password_from_environment_then_saved_setting(monkeypatch):
    monkeypatch.setattr(ha_bridge, "_saved_env", lambda name: "saved")
    monkeypatch.setenv("HA_MQTT_PASSWORD", "given")
    assert ha_bridge._password() == "given"
    monkeypatch.delenv("HA_MQTT_PASSWORD")
    assert ha_bridge._password() == "saved"


def test_saved_env_reads_the_users_windows_settings(monkeypatch):
    import sys

    import pytest

    if sys.platform != "win32":
        assert ha_bridge._saved_env("HA_MQTT_PASSWORD") == ""
        return
    assert ha_bridge._saved_env("PRINTEASE_NO_SUCH_SETTING") == ""
    if not ha_bridge._saved_env("TEMP"):
        pytest.skip("no saved TEMP for this user")


def test_bridge_starts_with_the_saved_password(monkeypatch):
    from types import SimpleNamespace

    got = []
    monkeypatch.delenv("HA_MQTT_PASSWORD", raising=False)
    monkeypatch.setattr(ha_bridge, "_saved_env", lambda name: "saved")
    monkeypatch.setattr(ha_bridge, "_client", lambda *a: got.append(a) or Fake())
    HABridge.from_settings(SimpleNamespace(ha_mqtt_host="h", ha_mqtt_port=1883, ha_mqtt_user="u"))
    assert got == [("h", 1883, "u", "saved")]
