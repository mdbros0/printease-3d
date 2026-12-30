"""Web Push: VAPID key made locally, subscriptions in SQLite, notifications for events."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import secrets
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid02

from .db import now_iso
from .events import KINDS, Event

log = logging.getLogger(__name__)

# Browsers' push services. The backend POSTs to the endpoint, so only these hosts are accepted.
PUSH_HOSTS = ("fcm.googleapis.com", "push.services.mozilla.com", "push.apple.com", "notify.windows.com")
CONTACT = "mailto:printhub@example.com"  # VAPID "sub"; no personal address is sent to push services
SNAP_DAYS = 7
# A failed send is tried again after these pauses (about an hour in all); after LATE_S the text says when it happened.
RETRY_S = (5, 15, 40, 60, 120, 300, 600, 900, 1500)
LATE_S = 60
_TOKEN = re.compile(r"^[0-9a-f]{32}$")

Sender = Callable[[dict, str, Vapid02, dict], int]


def webpush_sender(sub: dict, data: str, vapid: Vapid02, claims: dict) -> int:
    from pywebpush import WebPushException, webpush

    try:
        r = webpush(sub, data, vapid_private_key=vapid, vapid_claims=dict(claims), ttl=3600, timeout=10)
        return r.status_code
    except WebPushException as e:
        return e.response.status_code if e.response is not None else 0


def _check(sub: dict) -> dict:
    ep = sub.get("endpoint") if isinstance(sub, dict) else None
    keys = sub.get("keys") if isinstance(sub, dict) else None
    if not isinstance(ep, str) or not isinstance(keys, dict):
        raise ValueError("subscription needs endpoint and keys")
    u = urlsplit(ep)
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not any(host == h or host.endswith("." + h) for h in PUSH_HOSTS):
        raise ValueError("endpoint is not a known browser push service")
    if not all(isinstance(keys.get(k), str) and keys[k] for k in ("p256dh", "auth")):
        raise ValueError("subscription keys need p256dh and auth")
    return {"endpoint": ep, "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]}}


class PushService:
    def __init__(self, db: sqlite3.Connection, vapid_dir: Path, sender: Sender = webpush_sender,
                 contact: str = CONTACT) -> None:
        self.db, self.dir, self.sender, self.contact = db, Path(vapid_dir), sender, contact
        self.sleep = asyncio.sleep  # tests replace it
        self._retries: dict[tuple[str, str], asyncio.Task] = {}  # (endpoint, tag) -> the retry in progress
        self.dir.mkdir(parents=True, exist_ok=True)
        key = self.dir / "vapid_private.pem"
        if not key.is_file():
            v = Vapid02()
            v.generate_keys()
            v.save_key(str(key))
        self.vapid = Vapid02.from_file(str(key))

    def public_key(self) -> str:
        raw = self.vapid.public_key.public_bytes(serialization.Encoding.X962,
                                                 serialization.PublicFormat.UncompressedPoint)
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    def subscribe(self, sub: dict) -> None:
        s = _check(sub)
        self.db.execute("insert into push_subs (endpoint, keys_json, created) values (?, ?, ?) "
                        "on conflict(endpoint) do update set keys_json = excluded.keys_json",
                        (s["endpoint"], json.dumps(s["keys"]), now_iso()))

    def unsubscribe(self, endpoint: str) -> None:
        self.db.execute("delete from push_subs where endpoint = ?", (endpoint,))

    def subscriptions(self) -> list[dict]:
        return [{"endpoint": e, "keys": json.loads(k)}
                for e, k in self.db.execute("select endpoint, keys_json from push_subs order by created")]

    def prefs(self) -> dict[str, bool]:
        row = self.db.execute("select v from settings where k = 'push_prefs'").fetchone()
        stored = json.loads(row[0]) if row else {}
        return {k: bool(stored.get(k, True)) for k in KINDS}

    def set_prefs(self, changes: dict) -> dict[str, bool]:
        if not isinstance(changes, dict) or any(k not in KINDS or not isinstance(v, bool) for k, v in changes.items()):
            raise ValueError(f"prefs take event kinds ({', '.join(KINDS)}) mapped to true/false")
        merged = {**self.prefs(), **changes}
        self.db.execute("insert into settings (k, v) values ('push_prefs', ?) "
                        "on conflict(k) do update set v = excluded.v", (json.dumps(merged),))
        return merged

    def snapshot_path(self, token: str) -> Path | None:
        return self.dir / "snaps" / f"{token}.jpg" if _TOKEN.match(token or "") else None

    def _save_snapshot(self, jpeg: bytes) -> str:
        d = self.dir / "snaps"
        d.mkdir(exist_ok=True)
        cutoff = time.time() - SNAP_DAYS * 86400
        for old in d.glob("*.jpg"):
            if old.stat().st_mtime < cutoff:
                old.unlink(missing_ok=True)
        token = secrets.token_hex(16)  # unguessable: the OS fetches the image without our cookie
        (d / f"{token}.jpg").write_bytes(jpeg)
        return token

    async def notify(self, event: Event, snapshot: bytes | None) -> dict:
        if event.kind != "test" and not self.prefs().get(event.kind, True):
            return {"sent": 0, "removed": 0, "muted": True}
        payload = {"title": event.title, "body": event.body, "tag": event.kind, "url": event.url or "/#live"}
        if snapshot:
            payload["image"] = f"/api/push/snap/{self._save_snapshot(snapshot)}.jpg"
        sent = removed = 0
        for sub in self.subscriptions():
            old = self._retries.pop((sub["endpoint"], event.kind), None)
            if old:
                old.cancel()  # a newer alert of the same kind replaces it on the phone anyway
            result = await self._send(sub, payload)
            sent += result == "sent"
            removed += result == "removed"
            if result == "retry" and event.kind != "test":
                self._retry_later(sub, payload)
        return {"sent": sent, "removed": removed}

    async def _send(self, sub: dict, payload: dict) -> str:
        """One attempt: "sent", "removed" (the browser dropped the subscription), "retry" or "failed"."""
        host = urlsplit(sub["endpoint"]).hostname
        try:
            status = await asyncio.to_thread(self.sender, sub, json.dumps(payload), self.vapid, {"sub": self.contact})
        except Exception as e:  # noqa: BLE001 - one bad endpoint must not stop the others
            log.warning("push to %s failed: %s", host, type(e).__name__)  # the message would hold the secret endpoint
            return "retry"
        if status in (404, 410):
            log.warning("push to %s answered %s: subscription removed", host, status)
            self.unsubscribe(sub["endpoint"])
            return "removed"
        if 200 <= status < 300:
            return "sent"
        log.warning("push to %s answered %s", host, status)
        return "retry" if status == 0 or status == 429 or status >= 500 else "failed"

    def _retry_later(self, sub: dict, payload: dict) -> None:
        key = (sub["endpoint"], payload["tag"])
        at = datetime.now().astimezone().strftime("%I:%M %p").lstrip("0")

        async def go() -> None:
            waited = 0.0
            for pause in RETRY_S:
                await self.sleep(pause)
                waited += pause
                if all(s["endpoint"] != sub["endpoint"] for s in self.subscriptions()):
                    return  # turned off meanwhile
                if not self.prefs().get(payload["tag"], True):
                    return
                late = {**payload, "body": f"{payload['body']} (at {at})"} if waited >= LATE_S else payload
                if await self._send(sub, late) != "retry":
                    return
            log.warning("gave up sending the %s alert", payload["tag"])

        old = self._retries.pop(key, None)
        if old:
            old.cancel()
        task = asyncio.create_task(go(), name=f"push-retry-{payload['tag']}")
        self._retries[key] = task
        task.add_done_callback(lambda t: self._retries.pop(key, None) if self._retries.get(key) is t else None)

    def stop(self) -> None:
        for t in list(self._retries.values()):
            t.cancel()
