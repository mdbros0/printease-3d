"""PrintEase 3D -> Home Assistant bridge: publish-only MQTT discovery plus state.

Hard rules: this module only PUBLISHES to a separate broker (Home Assistant's Mosquitto). It never
subscribes, so nothing in Home Assistant can control the printer through it, never touches the printer
link, and never fetches anything from the printer. `power` asks Home Assistant to switch the printer's plug. A broker problem is logged and swallowed; it can't stall PrintEase 3D.
Off unless `ha_mqtt_host` is set in printhub.toml. The password comes from HA_MQTT_PASSWORD (`_password`).
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Callable

from .cc2.state import PrinterState
from .events import Event
from .power_rules import activity, is_busy

log = logging.getLogger(__name__)

BASE = "printhub/cc2"
AVAIL = f"{BASE}/availability"
DISC = "homeassistant"
LOW_G = 150  # same as library/spools.py
MIN_GAP_S = 2.0
# PrintEase 3D event -> what the "Last event" sensor says
EVENT_KINDS = {"finished": "finished", "error": "failed", "paused": "paused", "runout": "runout", "offline": "offline",
               "first_layer_done": "first_layer_done", "bed_cooled": "bed_cooled", "spool_low": "spool_low"}
EVENT_TOPIC = f"{BASE}/last_event_detail"
POWER_TOPIC = f"{BASE}/power_off"
POWER_EXPIRES_S = 60  # sent every 10 s; when PrintEase 3D stops or hangs, HA must see "unavailable", never an old "safe"
DEVICE = {"identifiers": ["printhub_cc2"], "name": "CC2 (PrintEase 3D)", "manufacturer": "Elegoo", "model": "Centauri Carbon 2"}

# (key, name, unit, device_class)
SENSORS = [
    ("state", "Status", None, None),
    ("progress", "Progress", "%", None),
    ("layer", "Layer", None, None),
    ("total_layers", "Total layers", None, None),
    ("remaining_min", "Time left", "min", None),
    ("filename", "File", None, None),
    ("nozzle", "Nozzle", "°C", "temperature"),
    ("bed", "Bed", "°C", "temperature"),
    ("chamber", "Chamber", "°C", "temperature"),
    ("last_event", "Last event", None, None),
    ("activity", "Activity", None, None),
    ("nozzle_target", "Nozzle target", "°C", "temperature"),
    ("bed_target", "Bed target", "°C", "temperature"),
    ("next_start", "Next scheduled start", None, "timestamp"),
    ("next_print", "Next scheduled print", None, None),
]


REFUSED = (0x86, 0x87)  # MQTT: bad user name or password, not authorized


def _saved_env(name: str) -> str:
    """The user's own Windows setting as saved (setx), or ""."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return str(winreg.QueryValueEx(k, name)[0])
    except (ImportError, OSError):
        return ""


def _password() -> str:
    """From the environment, else as saved in Windows: a program started by an update can miss the user's settings."""
    return os.environ.get("HA_MQTT_PASSWORD", "") or _saved_env("HA_MQTT_PASSWORD")


def _client(host: str, port: int, user: str, password: str) -> Any:
    import paho.mqtt.client as mqtt

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="printhub-ha-bridge")
    if user:
        c.username_pw_set(user, password)
    c.will_set(AVAIL, "offline", retain=True)
    c.connect_async(host, port, keepalive=30)
    c.loop_start()
    return c


class HABridge:
    def __init__(self, client: Any, clock: Callable[[], float] = time.monotonic) -> None:
        self.c = client
        self.clock = clock
        self._sent: dict[str, str] = {}
        self._last_t = 0.0
        self._discovered = False
        self._slots = 0
        self._state = None
        self._last: tuple | None = None
        self._busy: bool | None = None  # kept while offline: a print that lost contact still counts as busy
        self._next: dict[str, str] | None = None  # the scheduled print, once known
        self.refused = False  # the broker did not accept the user name or password
        client.on_connect = self._on_connect  # republish everything on every (re)connect

    def _on_connect(self, *args) -> None:
        """Called for every answer from the broker, also a refusal: (client, userdata, flags, reason_code, properties)."""
        code = args[3] if len(args) > 3 else 0
        if getattr(code, "is_failure", False):
            refused = getattr(code, "value", None) in REFUSED
            if refused and not self.refused:  # once: it tries again every two minutes
                log.warning("Home Assistant's broker refused the user name or password (ha_mqtt_user, HA_MQTT_PASSWORD)")
            self.refused = refused
            return
        self.refused = False
        self._discovered = False
        self._slots = 0
        self._sent.clear()
        self._last_t = 0.0
        if self._last:  # a quiet (e.g. offline) printer sends no new state, so resend the last one now
            self.feed(*self._last)
        self._send_next()

    def due(self, s: PrinterState | None = None) -> bool:
        """`s`: the new state. A change such as "offline" is published only once, so it never waits."""
        return (s is not None and (s.state if s.online else "offline") != self._state) or not self._discovered or self.clock() - self._last_t >= MIN_GAP_S

    @classmethod
    def from_settings(cls, s) -> "HABridge | None":
        if not getattr(s, "ha_mqtt_host", ""):
            return None
        try:
            return cls(_client(str(s.ha_mqtt_host), int(s.ha_mqtt_port), str(s.ha_mqtt_user), _password()))
        except Exception:  # noqa: BLE001 - a broken bridge must never stop PrintEase 3D starting
            log.warning("HA bridge disabled: could not start", exc_info=True)
            return None

    def _pub(self, topic: str, payload: str | bytes, retain: bool = True) -> None:
        try:
            self.c.publish(topic, payload, qos=0, retain=retain)
        except Exception:  # noqa: BLE001 - never stall PrintEase 3D
            log.warning("HA bridge publish failed", exc_info=True)

    def _discover(self, slots: int) -> None:
        for key, name, unit, dc in SENSORS:
            cfg = {"name": name, "unique_id": f"printhub_cc2_{key}", "state_topic": f"{BASE}/{key}",
                   "availability_topic": AVAIL, "device": DEVICE}
            if key == "last_event":
                # One message per event, unique by its "at". No force_update: HA then counts every message on any of
                # the sensor's topics as an event. No availability: HA would replay the last event on each reconnect.
                del cfg["availability_topic"]
                cfg.update(state_topic=EVENT_TOPIC, value_template="{{ value_json.kind }}", json_attributes_topic=EVENT_TOPIC)
            if unit:
                cfg.update(unit_of_measurement=unit, state_class="measurement")
            if dc:
                cfg["device_class"] = dc
            self._pub(f"{DISC}/sensor/printhub_cc2/{key}/config", json.dumps(cfg))
        base = {"availability_topic": AVAIL, "device": DEVICE}
        self._pub(f"{DISC}/binary_sensor/printhub_cc2/busy/config", json.dumps(
            {**base, "name": "Busy", "unique_id": "printhub_cc2_busy", "state_topic": f"{BASE}/busy",
             "payload_on": "ON", "payload_off": "OFF", "device_class": "running"}))
        self._pub(f"{DISC}/binary_sensor/printhub_cc2/safe_to_power_off/config", json.dumps(
            {**base, "name": "Safe to power off", "unique_id": "printhub_cc2_safe_to_power_off", "state_topic": POWER_TOPIC,
             "value_template": "{{ 'ON' if value_json.safe and (as_timestamp(now()) - value_json.at) | abs < 30 else 'OFF' }}", "expire_after": POWER_EXPIRES_S}))
        self._pub(f"{DISC}/sensor/printhub_cc2/power_off_reason/config", json.dumps(
            {**base, "name": "Power off reason", "unique_id": "printhub_cc2_power_off_reason", "state_topic": POWER_TOPIC,
             "value_template": "{{ value_json.reason }}", "expire_after": POWER_EXPIRES_S}))
        for i in range(self._slots, slots):
            self._pub(f"{DISC}/sensor/printhub_cc2/slot{i}_g/config", json.dumps(
                {**base, "name": f"Slot {i + 1} grams", "unique_id": f"printhub_cc2_slot{i}_g",
                 "state_topic": f"{BASE}/slot{i}_g", "unit_of_measurement": "g", "state_class": "measurement"}))
            self._pub(f"{DISC}/binary_sensor/printhub_cc2/slot{i}_low/config", json.dumps(
                {**base, "name": f"Slot {i + 1} low", "unique_id": f"printhub_cc2_slot{i}_low",
                 "state_topic": f"{BASE}/slot{i}_low", "payload_on": "ON", "payload_off": "OFF", "device_class": "problem"}))
        if not self._discovered:
            self._pub(f"{DISC}/image/printhub_cc2/preview/config", json.dumps(
                {"name": "Print preview", "unique_id": "printhub_cc2_preview", "image_topic": f"{BASE}/preview",
                 "content_type": "image/jpeg", "availability_topic": AVAIL, "device": DEVICE}))
        self._discovered = True
        self._slots = max(self._slots, slots)

    def feed(self, s: PrinterState, slot_grams: dict[int, float] | None = None) -> None:
        """slot_grams: tray_id -> grams left (from Spools); optional."""
        self._last = (s, slot_grams)
        try:
            self._feed(s, slot_grams or {})
        except Exception:  # noqa: BLE001
            log.warning("HA bridge feed failed", exc_info=True)

    def _feed(self, s: PrinterState, grams: dict[int, float]) -> None:
        now = self.clock()
        if self._discovered and now - self._last_t < MIN_GAP_S and (s.state if s.online else "offline") == self._state:
            return
        self._last_t = now
        self._state = s.state if s.online else "offline"
        if not self._discovered or len(s.canvas) > self._slots:
            self._discover(len(s.canvas))
        self._online()
        busy = is_busy(s)
        if busy is not None:
            self._busy = busy
        vals: dict[str, Any] = {
            "busy": None if self._busy is None else "ON" if self._busy else "OFF", "activity": activity(s),
            "nozzle_target": s.nozzle_target, "bed_target": s.bed_target,
            "state": s.state if s.online else "offline", "progress": s.progress, "layer": s.layer,
            "total_layers": s.total_layers, "filename": s.filename,
            "remaining_min": None if s.remaining_s is None else round(s.remaining_s / 60),
            "nozzle": s.nozzle_c, "bed": s.bed_c, "chamber": s.chamber_c,
        }
        for i, slot in enumerate(s.canvas):
            g = grams.get(slot.tray_id)
            vals[f"slot{i}_g"] = None if g is None else round(g)
            vals[f"slot{i}_low"] = "ON" if g is not None and g < LOW_G else "OFF"
        self._changed(vals)

    def _online(self) -> None:
        if self._sent.get("availability") != "online":  # once per connection, not with every state
            self._sent["availability"] = "online"
            self._power(False, "PrintEase 3D just connected")  # before "online": HA must not bring back an old "safe"
            self._pub(AVAIL, "online")

    def _changed(self, vals: dict[str, Any]) -> None:
        for k, v in vals.items():
            out = "None" if v is None else str(v)  # HA reads "None" as unknown
            if self._sent.get(k) != out:
                self._sent[k] = out
                self._pub(f"{BASE}/{k}", out)

    def _power(self, safe: bool, reason: str) -> None:
        self._pub(POWER_TOPIC, json.dumps({"safe": safe, "reason": reason, "at": time.time()}), retain=False)

    def safety(self, why: str | None) -> None:
        """Whether the plug may be cut now: `why` not, or None. Repeated by the caller and not retained, so it can't go stale."""
        try:
            if not self._discovered:
                self._discover(self._slots)
            self._online()
            self._power(why is None, why or "safe")
        except Exception:  # noqa: BLE001 - never stall PrintEase 3D
            log.warning("HA bridge safety failed", exc_info=True)

    def schedule(self, job: dict | None) -> None:
        """The waiting scheduled print (Scheduler.waiting()), so HA can switch the printer on before it."""
        p = (job or {}).get("payload") or {}
        self._next = {"next_start": job["start_at"] if job else None, "next_print": p.get("name") or p.get("filename")}
        self._send_next()

    def _send_next(self) -> None:
        if self._next is None:
            return
        try:
            if not self._discovered:
                self._discover(self._slots)
            self._online()
            self._changed(self._next)
        except Exception:  # noqa: BLE001 - never stall PrintEase 3D
            log.warning("HA bridge schedule failed", exc_info=True)

    def preview(self, snap: bytes) -> None:
        self._pub(f"{BASE}/preview", snap)

    def event(self, e: Event) -> None:
        """The kinds in EVENT_KINDS go out as the 'Last event' sensor (HA automations trigger on it)."""
        kind = EVENT_KINDS.get(e.kind)
        try:
            if kind:
                # not retained: a restarted HA must not replay an old "finished"
                self._pub(EVENT_TOPIC, json.dumps({"kind": kind, "title": e.title, "body": e.body, "at": time.time()}), retain=False)
        except Exception:  # noqa: BLE001
            log.warning("HA bridge event failed", exc_info=True)

    def power(self, on: bool) -> bool:
        """Ask HA to switch the printer's plug (its guarded scripts decide). False when the broker is not connected:
        the request is dropped, never kept for later."""
        try:
            if not self.c.is_connected():
                return False
            self.c.publish(f"{BASE}/power_request", json.dumps({"state": "on" if on else "off", "at": time.time()}), qos=0, retain=False)
            return True
        except Exception:  # noqa: BLE001
            log.warning("HA bridge power request failed", exc_info=True)
            return False

    def stop(self) -> None:
        self._power(False, "PrintEase 3D is stopping")
        try:
            info = self.c.publish(AVAIL, "offline", qos=0, retain=True)
            info.wait_for_publish(2)
            self.c.disconnect()
            self.c.loop_stop()
        except Exception:  # noqa: BLE001
            pass
