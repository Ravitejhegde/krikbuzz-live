"""Wicket alerts by Web Push: who we send to, what we say, and that only that browser can read it."""
import asyncio
import dataclasses
import json
import os

import http_ece
import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid02

from app import push


def browser():
    """What a browser makes when it subscribes: a key pair and a 16-byte secret."""
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    secret = os.urandom(16)
    return key, secret, {"endpoint": "https://fcm.googleapis.com/fcm/send/abc123",
                         "p256dh": push.b64url(public), "auth": push.b64url(secret)}


def server_keys():
    v = Vapid02()
    v.generate_keys()
    public = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return v.private_pem().decode(), push.b64url(public), v.public_key


class FakePool:
    def __init__(self, subs=()):
        self.subs, self.ran = list(subs), []

    async def fetch(self, sql, *args):
        return self.subs

    async def execute(self, sql, *args):
        self.ran.append((sql, args))


def ball(kind="caught", fielder="R. Das"):
    return {"seq": 412, "bowler": "K. Reddy",
            "wicket": {"kind": kind, "playerOut": "D. Kulkarni", "fielder": fielder, "runs": 38, "balls": 24},
            "score": {"battingTeam": "Tigers", "runs": 97, "wickets": 4, "overs": "11.2"}}


# ---- only real push services -------------------------------------------------------
def test_only_real_push_services_are_accepted():
    ok = ["https://fcm.googleapis.com/fcm/send/x", "https://updates.push.services.mozilla.com/wpush/v2/x",
          "https://wns2-par02p.notify.windows.com/w/?token=x", "https://web.push.apple.com/QAbc"]
    bad = ["http://fcm.googleapis.com/fcm/send/x",            # not encrypted in transit
           "https://fcm.googleapis.com.evil.example/x",       # looks alike, is not
           "https://evilfcm.googleapis.com/x",
           "https://127.0.0.1:5432/x", "http://localhost/x",  # our own network
           "https://example.com/hook", "not a url", "ftp://fcm.googleapis.com/x"]
    assert all(push.allowed_endpoint(u) for u in ok)
    assert not any(push.allowed_endpoint(u) for u in bad)


def test_a_local_fake_push_service_needs_to_be_listed(monkeypatch):
    assert not push.allowed_endpoint("http://127.0.0.1:9999/push/x")
    listed = dataclasses.replace(push.settings, push_hosts=push.settings.push_hosts + ["127.0.0.1"])
    monkeypatch.setattr(push, "settings", listed)
    assert push.allowed_endpoint("http://127.0.0.1:9999/push/x")
    assert not push.allowed_endpoint("http://127.0.0.2:9999/push/x")


def test_subscription_keys_must_have_the_right_shape():
    _, _, sub = browser()
    assert push.valid_keys(sub["p256dh"], sub["auth"])
    assert not push.valid_keys(sub["p256dh"][:-4], sub["auth"])           # short key
    assert not push.valid_keys(sub["p256dh"], push.b64url(os.urandom(8)))  # short secret
    assert not push.valid_keys("not base64 !!", sub["auth"])


# ---- what the alert says -----------------------------------------------------------
def test_the_alert_reads_like_a_scorecard():
    a = push.wicket_alert("demo", ball())
    assert a["title"] == "Wicket: Kulkarni c R. Das b K. Reddy"
    assert a["body"] == "D. Kulkarni 38 (24). Tigers 97/4 after 11.2 overs."
    assert a["tag"] == "wicket-demo" and a["url"] == "/"
    assert push.wicket_alert("manual", ball())["url"] == "/?match=manual"
    assert push.dismissal(ball("bowled", None)) == "b K. Reddy"
    assert push.dismissal(ball("lbw", None)) == "lbw b K. Reddy"
    assert push.dismissal(ball("caught", "K. Reddy")) == "c & b K. Reddy"
    assert push.dismissal(ball("stumped", "A. Iyer")) == "st A. Iyer b K. Reddy"
    assert push.dismissal(ball("run out", "A. Iyer")) == "run out (A. Iyer)"


# ---- only that browser can read it, and the push service knows it is us -------------
def test_the_message_is_encrypted_for_that_browser_and_signed():
    pem, public, vapid_public = server_keys()
    key, secret, sub = browser()
    p = push.Pusher(FakePool(), pem, public)
    body, headers = p._prepare(sub, b'{"title":"Wicket"}')

    assert http_ece.decrypt(body, private_key=key, auth_secret=secret, version="aes128gcm") == b'{"title":"Wicket"}'
    other, other_secret, _ = browser()
    try:
        http_ece.decrypt(body, private_key=other, auth_secret=other_secret, version="aes128gcm")
        raise AssertionError("another browser could read it")
    except Exception as e:
        assert not isinstance(e, AssertionError)

    assert headers["Content-Encoding"] == "aes128gcm" and headers["Urgency"] == "high"
    assert headers["TTL"] == str(push.TTL_SECONDS)
    token, k = headers["Authorization"].removeprefix("vapid t=").split(",k=")
    assert k == public
    claims = jwt.decode(token, vapid_public, algorithms=["ES256"], audience="https://fcm.googleapis.com")
    assert claims["sub"] == push.settings.push_contact


def test_one_signature_per_push_service_is_reused():
    pem, public, _ = server_keys()
    p = push.Pusher(FakePool(), pem, public)
    a = p._vapid_header("https://fcm.googleapis.com/fcm/send/1")
    b = p._vapid_header("https://fcm.googleapis.com/fcm/send/2")
    c = p._vapid_header("https://web.push.apple.com/abc")
    assert a is b and a != c


# ---- sending -------------------------------------------------------------------------
def test_gone_subscriptions_are_deleted_and_others_counted():
    pem, public, _ = server_keys()
    subs = []
    for code in (201, 410, 404, 500):
        _, _, s = browser()
        s["endpoint"] = f"https://fcm.googleapis.com/fcm/send/{code}"
        subs.append(s)
    pool = FakePool(subs)
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(int(str(request.url).rsplit("/", 1)[1]))

    async def run():
        p = push.Pusher(pool, pem, public)
        await p.client.aclose()
        p.client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
        await p.wicket("demo", ball())
        await p.close()
        return p

    p = asyncio.run(run())
    assert len(seen) == 4 and all(r.headers["content-encoding"] == "aes128gcm" for r in seen)
    deleted = sorted(args[0] for sql, args in pool.ran if sql.startswith("delete"))
    assert deleted == ["https://fcm.googleapis.com/fcm/send/404", "https://fcm.googleapis.com/fcm/send/410"]
    assert (p.sent, p.gone, p.failed) == (1, 2, 1)


def test_a_failing_alert_never_raises():
    pem, public, _ = server_keys()

    class Broken(FakePool):
        async def fetch(self, sql, *args):
            raise RuntimeError("database went away")

    async def run():
        p = push.Pusher(Broken(), pem, public)
        await p.wicket("demo", ball())  # logged, not raised
        await p.close()

    asyncio.run(run())


def test_the_payload_fits_in_one_push_message():
    alert = push.wicket_alert("demo", ball())
    assert len(json.dumps(alert)) < 1000  # push services accept about 4 KB
