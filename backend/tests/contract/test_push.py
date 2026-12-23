"""Wicket alerts by Web Push, end to end: a fake push service on this machine receives
what the server sends, and only the subscribed browser's key can read it."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import http_ece
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from .conftest import LIVE, admin_token, bearer, new_fan

pytestmark = pytest.mark.asyncio


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Browser:
    """The keys a browser makes when it subscribes."""

    def __init__(self, endpoint: str) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.secret = os.urandom(16)
        public = self.key.public_key().public_bytes(serialization.Encoding.X962,
                                                    serialization.PublicFormat.UncompressedPoint)
        self.sub = {"endpoint": endpoint, "keys": {"p256dh": b64(public), "auth": b64(self.secret)}}

    def read(self, body: bytes) -> dict:
        return json.loads(http_ece.decrypt(body, private_key=self.key, auth_secret=self.secret, version="aes128gcm"))


class FakePushService:
    """Answers like a push service: 201, or 410 for addresses with "gone" in them."""

    def __init__(self) -> None:
        self.received: list[tuple[str, dict, bytes]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                outer.received.append((self.path, dict(self.headers), body))
                self.send_response(410 if "gone" in self.path else 201)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def to(self, path: str) -> list:
        return [r for r in self.received if r[0] == path]

    def close(self) -> None:
        self.server.shutdown()


async def test_push_key_and_subscription_checks(client):
    key = (await client.get("/api/push/key")).json()["publicKey"]
    assert len(base64.urlsafe_b64decode(key + "==")) == 65

    fake = Browser("https://fcm.googleapis.com/fcm/send/" + uuid.uuid4().hex)
    r = await client.post("/api/push/subscribe", json={"matchId": "demo", "subscription": fake.sub})
    assert r.status_code == 401
    _, token = await new_fan(client)
    for endpoint in ("https://example.com/hook", "http://fcm.googleapis.com/x", "http://10.0.0.1/x"):
        bad = {**fake.sub, "endpoint": endpoint}
        r = await client.post("/api/push/subscribe", json={"subscription": bad}, headers=bearer(token))
        assert r.status_code == 400 and r.json()["code"] == "bad_subscription", endpoint
    bad_keys = {**fake.sub, "keys": {"p256dh": "AAAA", "auth": fake.sub["keys"]["auth"]}}
    r = await client.post("/api/push/subscribe", json={"subscription": bad_keys}, headers=bearer(token))
    assert r.status_code == 400
    r = await client.post("/api/push/subscribe", json={"matchId": "nope", "subscription": fake.sub},
                          headers=bearer(token))
    assert r.status_code == 404


@pytest.mark.skipif(bool(LIVE), reason="the live site cannot reach a push service on this machine")
async def test_a_wicket_reaches_subscribed_browsers_only(client):
    service = FakePushService()
    try:
        _, token = await new_fan(client)
        kept, dropped, gone = (Browser(f"{service.url}/push/{name}-{uuid.uuid4().hex}")
                               for name in ("kept", "dropped", "gone"))
        for b in (kept, dropped, gone):
            r = await client.post("/api/push/subscribe", json={"matchId": "manual", "subscription": b.sub},
                                  headers=bearer(token))
            assert r.status_code == 201, r.text
        admin = await admin_token(client)
        server_key = (await client.get("/api/push/key")).json()["publicKey"]

        async def bowl_until(check, rounds=12):
            for _ in range(rounds):
                r = await client.post("/api/matches/manual/simulate", json={"balls": 36}, headers=bearer(admin))
                assert r.status_code == 200, r.text
                for _ in range(20):
                    if check():
                        return
                    await asyncio.sleep(0.1)
            raise AssertionError("no wicket alert arrived")

        path = lambda b: b.sub["endpoint"].removeprefix(service.url)  # noqa: E731
        await bowl_until(lambda: service.to(path(kept)) and service.to(path(gone)))
        _, headers, body = service.to(path(kept))[0]
        alert = kept.read(body)
        assert alert["title"].startswith("Wicket: ") and alert["tag"] == "wicket-manual"
        assert alert["url"] == "/?match=manual" and "after" in alert["body"]
        assert headers["Content-Encoding"] == "aes128gcm" and headers["TTL"] == "120"
        assert headers["Authorization"].startswith("vapid t=") and headers["Authorization"].endswith(f",k={server_key}")
        with pytest.raises(Exception):
            dropped.read(body)  # another browser's key cannot read it

        # Turned off on one device; the push service said the other is gone (410).
        r = await client.request("DELETE", "/api/push/subscribe", json={"endpoint": dropped.sub["endpoint"]},
                                 headers=bearer(token))
        assert r.status_code == 204
        before = {b: len(service.to(path(b))) for b in (kept, dropped, gone)}
        await bowl_until(lambda: len(service.to(path(kept))) > before[kept])
        assert len(service.to(path(dropped))) == before[dropped], "alerts went on after turning them off"
        assert len(service.to(path(gone))) == before[gone], "alerts went on to a subscription that was gone"
    finally:
        service.close()
