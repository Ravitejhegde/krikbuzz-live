"""Wicket alerts by Web Push: they reach a fan's phone or laptop even when the app is closed.

How it works:
1. The server has one VAPID key pair, made on first start and kept in the database,
   so every app server signs with the same key. The browser gets the public half
   (GET /api/push/key) and subscribes with it at its push service (Google for
   Chrome, Mozilla for Firefox, Apple for Safari, Microsoft for Edge).
2. The browser sends us its subscription: an address at that push service and two
   keys (POST /api/push/subscribe). We keep it in push_subscriptions.
3. When a wicket falls, the ball writer calls `Pusher.wicket`. For each subscription
   of that match we encrypt the message for that browser only (RFC 8291, with
   http_ece), sign a short token that proves it is us (VAPID, RFC 8292, with
   py_vapid) and POST it to the push service, which delivers it to the device.
   A push service that says the subscription is gone (404 or 410) gets it deleted.

The encryption runs in a low-priority thread, never on the event loop, so sending
alerts to many fans cannot delay the next ball.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import asyncpg
import http_ece
import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from py_vapid import Vapid02

from .auth import _lower_priority, current_user
from .config import settings
from .errors import ApiError

log = logging.getLogger("krikbuzz.push")
router = APIRouter(prefix="/api/push", tags=["push"])

MAX_PER_FAN = 5  # devices one fan can get alerts on
TTL_SECONDS = 120  # a wicket alert that cannot be delivered within 2 minutes is old news
_crypto_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="push", initializer=_lower_priority)


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# ---- the server's key pair --------------------------------------------------------
async def load_keys(pool: asyncpg.Pool) -> tuple[str, str]:
    """(private key PEM, public key for browsers). Made once, then shared by all servers."""
    row = await pool.fetchrow("select private_pem, public_key from push_keys where id = 1")
    if row is None:
        v = Vapid02()
        v.generate_keys()
        public = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        # Two servers starting together: the first insert wins and both read it back.
        await pool.execute("insert into push_keys (id, private_pem, public_key) values (1, $1, $2) "
                           "on conflict (id) do nothing", v.private_pem().decode(), b64url(public))
        row = await pool.fetchrow("select private_pem, public_key from push_keys where id = 1")
    return row["private_pem"], row["public_key"]


# ---- checking a subscription --------------------------------------------------------
def allowed_endpoint(endpoint: str) -> bool:
    """Only real push services. We POST to this address on every wicket, so an address of
    the fan's choosing would let anyone point our server at any site (or at our own
    network)."""
    try:
        parts = urlsplit(endpoint)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    listed = any(host == h or host.endswith("." + h) for h in settings.push_hosts)
    if not listed:
        return False
    # Plain http only for a fake push service on this machine, in tests.
    return parts.scheme == "https" or (parts.scheme == "http" and host in ("127.0.0.1", "localhost"))


def valid_keys(p256dh: str, auth: str) -> bool:
    """The browser's public key is a P-256 point (65 bytes, starting with 4); auth is 16 bytes."""
    try:
        key, secret = b64url_decode(p256dh), b64url_decode(auth)
    except (binascii.Error, ValueError):
        return False
    return len(key) == 65 and key[0] == 4 and len(secret) == 16


# ---- the message ----------------------------------------------------------------------
def _surname(name: str) -> str:
    return name.split(". ")[-1]


def dismissal(ball: dict) -> str:
    """How a scorecard writes the wicket: "c Das b Reddy", "lbw b Shah", "run out (Iyer)"."""
    w, bowler = ball["wicket"], ball["bowler"]
    kind, fielder = w["kind"], w.get("fielder")
    if kind == "bowled":
        return f"b {bowler}"
    if kind == "lbw":
        return f"lbw b {bowler}"
    if kind == "caught":
        return f"c & b {bowler}" if fielder == bowler else f"c {fielder} b {bowler}"
    if kind == "stumped":
        return f"st {fielder} b {bowler}"
    if kind == "run out":
        return f"run out ({fielder})" if fielder else "run out"
    return kind


def wicket_alert(match_id: str, ball: dict) -> dict:
    """What the notification says. Only facts from the ball: nothing is made up here."""
    w, s = ball["wicket"], ball["score"]
    return {
        "title": f"Wicket: {_surname(w['playerOut'])} {dismissal(ball)}",
        "body": f"{w['playerOut']} {w['runs']} ({w['balls']}). "
                f"{s['battingTeam']} {s['runs']}/{s['wickets']} after {s['overs']} overs.",
        # One notification per match: the next wicket replaces the last one.
        "tag": f"wicket-{match_id}",
        "url": "/" if match_id == "demo" else f"/?match={match_id}",
        "seq": ball.get("seq"),
    }


# ---- sending ------------------------------------------------------------------------
class Pusher:
    def __init__(self, pool: asyncpg.Pool, private_pem: str, public_key: str) -> None:
        self.pool, self.public_key = pool, public_key
        self.vapid = Vapid02.from_pem(private_pem.encode())
        self.client = httpx.AsyncClient(timeout=10)
        self._tokens: dict[str, tuple[float, dict]] = {}  # push service -> (expires, header)
        self.sent = self.gone = self.failed = 0  # for the status page and tests

    def _vapid_header(self, endpoint: str) -> dict:
        """Signing costs CPU, so one token per push service is reused for 12 hours."""
        parts = urlsplit(endpoint)
        audience = f"{parts.scheme}://{parts.netloc}"
        hit = self._tokens.get(audience)
        if hit and hit[0] > time.time() + 600:
            return hit[1]
        expires = int(time.time()) + 12 * 3600
        header = self.vapid.sign({"aud": audience, "exp": expires, "sub": settings.push_contact})
        self._tokens[audience] = (expires, header)
        return header

    def _prepare(self, sub: dict, payload: bytes) -> tuple[bytes, dict]:
        """Encrypt for one browser and sign. Runs in the push thread: this is the CPU work."""
        body = http_ece.encrypt(payload, salt=os.urandom(16), private_key=ec.generate_private_key(ec.SECP256R1()),
                                dh=b64url_decode(sub["p256dh"]), auth_secret=b64url_decode(sub["auth"]),
                                version="aes128gcm")
        headers = {**self._vapid_header(sub["endpoint"]), "Content-Encoding": "aes128gcm",
                   "Content-Type": "application/octet-stream", "TTL": str(TTL_SECONDS), "Urgency": "high"}
        return body, headers

    async def send(self, sub: dict, alert: dict) -> int:
        """Send one alert to one browser. Returns the push service's status, or 0 if unreachable."""
        payload = json.dumps(alert, separators=(",", ":")).encode()
        loop = asyncio.get_running_loop()
        body, headers = await loop.run_in_executor(_crypto_pool, self._prepare, sub, payload)
        try:
            r = await self.client.post(sub["endpoint"], content=body, headers=headers)
        except httpx.HTTPError as e:
            self.failed += 1
            log.info("push to %s failed: %r", urlsplit(sub["endpoint"]).hostname, e)
            return 0
        if r.status_code in (404, 410):  # the fan turned alerts off or the browser dropped them
            self.gone += 1
            await self.pool.execute("delete from push_subscriptions where endpoint = $1", sub["endpoint"])
        elif r.status_code >= 400:
            self.failed += 1
            log.info("push service %s answered %s", urlsplit(sub["endpoint"]).hostname, r.status_code)
        else:
            self.sent += 1
        return r.status_code

    async def wicket(self, match_id: str, ball: dict) -> None:
        """Called by the ball writer after a wicket is stored. Never raises."""
        try:
            subs = await self.pool.fetch(
                "select endpoint, p256dh, auth from push_subscriptions where match_id = $1", match_id)
            if not subs:
                return
            alert = wicket_alert(match_id, ball)
            gate = asyncio.Semaphore(10)  # at most 10 requests to push services at once

            async def one(row) -> None:
                async with gate:
                    await self.send(dict(row), alert)

            await asyncio.gather(*(one(r) for r in subs))
        except Exception:
            log.exception("wicket alerts for %s failed", match_id)

    async def close(self) -> None:
        await self.client.aclose()


# ---- routes -------------------------------------------------------------------------
class Keys(BaseModel):
    p256dh: str
    auth: str


class Subscription(BaseModel):
    endpoint: str
    keys: Keys


class SubscribeIn(BaseModel):
    matchId: str = "demo"  # noqa: N815
    subscription: Subscription


class UnsubscribeIn(BaseModel):
    endpoint: str


@router.get("/key")
async def public_key(request: Request):
    """The key a browser needs to subscribe."""
    return {"publicKey": request.app.state.pusher.public_key}


@router.post("/subscribe", status_code=201)
async def subscribe(body: SubscribeIn, request: Request, user: dict = Depends(current_user)):
    pool: asyncpg.Pool = request.app.state.pool
    sub = body.subscription
    if len(sub.endpoint) > 1000 or not allowed_endpoint(sub.endpoint):
        raise ApiError(400, "That is not a browser push service address.", "bad_subscription")
    if not valid_keys(sub.keys.p256dh, sub.keys.auth):
        raise ApiError(400, "The subscription keys are not valid.", "bad_subscription")
    if not await pool.fetchval("select 1 from matches where id = $1", body.matchId):
        raise ApiError(404, "No such match.", "no_match")
    async with pool.acquire() as con, con.transaction():
        await con.execute(
            """insert into push_subscriptions (endpoint, user_id, match_id, p256dh, auth)
               values ($1, $2, $3, $4, $5)
               on conflict (endpoint) do update set user_id = $2, match_id = $3, p256dh = $4, auth = $5""",
            sub.endpoint, user["id"], body.matchId, sub.keys.p256dh, sub.keys.auth)
        # A fan's oldest devices make room for new ones.
        await con.execute(
            """delete from push_subscriptions where user_id = $1 and endpoint not in (
                   select endpoint from push_subscriptions where user_id = $1
                   order by created_at desc limit $2)""", user["id"], MAX_PER_FAN)
    return {"ok": True, "matchId": body.matchId}


@router.delete("/subscribe", status_code=204)
async def unsubscribe(body: UnsubscribeIn, request: Request, user: dict = Depends(current_user)):
    await request.app.state.pool.execute(
        "delete from push_subscriptions where endpoint = $1 and user_id = $2", body.endpoint, user["id"])
