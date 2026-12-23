"""Starts a real server for the contract tests, or uses BASE_URL.

Local run (fresh test database, fast balls):
    pytest tests/contract
Against the live site:
    BASE_URL=https://your-site ADMIN_EMAIL=... ADMIN_PASSWORD=... pytest tests/contract
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import asyncpg
import httpx
import pytest
import websockets

BACKEND = Path(__file__).resolve().parents[2]
LIVE = os.getenv("BASE_URL")
ADMIN = (os.getenv("ADMIN_EMAIL", "admin@krikbuzz.live"), os.getenv("ADMIN_PASSWORD", "admin-pass-123"))
INTERVAL = float(os.getenv("TEST_BALL_INTERVAL", "0.4")) if not LIVE else 2.5


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _reset(dsn: str) -> None:
    con = await asyncpg.connect(dsn)
    await con.execute("drop schema public cascade; create schema public;")
    await con.close()


@pytest.fixture(scope="session")
def base_url():
    if LIVE:
        yield LIVE.rstrip("/")
        return
    dsn = os.getenv("TEST_DATABASE_URL", "postgresql://postgres@localhost:5432/krikbuzz_test")
    asyncio.run(_reset(dsn))
    port = _free_port()
    env = {**os.environ, "DATABASE_URL": dsn, "BALL_INTERVAL_SECONDS": str(INTERVAL),
           "INNINGS_BREAK_SECONDS": "1", "MATCH_BREAK_SECONDS": "1", "LLM_API_KEY": "",
           "REDIS_URL": os.getenv("TEST_REDIS_URL", ""), "INSTANCE_ID": "test", "LOG_LEVEL": "WARNING",
           "STATIC_DIR": "/nonexistent",
           # Wicket alerts may also go to the fake push service the tests run on this machine.
           "PUSH_HOSTS": "fcm.googleapis.com,push.services.mozilla.com,notify.windows.com,push.apple.com,127.0.0.1"}
    log = open("/tmp/krikbuzz-test-server.log", "w")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port),
                             "--ws-per-message-deflate", "false"],
                            cwd=BACKEND, env=env, stdout=log, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(url + "/api/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.2)
    else:
        proc.kill()
        raise RuntimeError("test server did not start; see /tmp/krikbuzz-test-server.log")
    time.sleep(INTERVAL * 4)  # let a few balls exist
    yield url
    proc.terminate()
    proc.wait(10)


@pytest.fixture(scope="session")
def ws_url(base_url):
    return base_url.replace("http", "ws", 1) + "/ws"


@pytest.fixture
async def client(base_url):
    async with httpx.AsyncClient(base_url=base_url, timeout=30) as c:
        yield c


async def new_fan(client) -> tuple[dict, str]:
    email = f"fan-{uuid.uuid4().hex[:10]}@test.krikbuzz"
    r = await client.post("/api/auth/signup", json={"email": email, "password": "secret-pass-1", "name": "Test Fan"})
    assert r.status_code == 201, r.text
    body = r.json()
    return body["user"], body["token"]


async def admin_token(client) -> str:
    r = await client.post("/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def recv_until(ws, predicate, timeout: float):
    """Read messages until one matches; return it and everything read."""
    seen = []
    deadline = time.monotonic() + timeout
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError(f"no matching message in {timeout}s; saw types {[m.get('type') for m in seen]}")
        msg = json.loads(await asyncio.wait_for(ws.recv(), left))
        seen.append(msg)
        if predicate(msg):
            return msg, seen


__all__ = ["new_fan", "admin_token", "bearer", "recv_until", "INTERVAL", "websockets"]
