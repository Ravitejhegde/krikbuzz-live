"""Krikbuzz Live API: start-up, routes, the WebSocket, and the web app."""

from __future__ import annotations

import asyncio
import gzip
import json
import logging
import mimetypes
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from . import ask, auth, chat, db, errors, matches, predictions, push
from .bus import make_bus
from .config import settings
from .hub import Hub
from .llm import LLM
from .worker import Runner

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request is noise; failures are logged by us
log = logging.getLogger("krikbuzz")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.env == "production":
        if settings.jwt_secret.startswith("dev-only") or settings.jwt_secret == "change-me":
            raise RuntimeError("Set JWT_SECRET in production")
        if settings.admin_password in ("admin-pass-123", "change-me-too"):
            raise RuntimeError("Set ADMIN_PASSWORD in production: the default is public")
    pool = await db.create_pool()
    await db.migrate(pool)
    await db.seed_users(pool)
    llm = LLM(pool)
    bus = make_bus(settings.redis_url)
    hub = Hub(pool)
    pusher = push.Pusher(pool, *await push.load_keys(pool))
    runner = Runner(pool, bus, llm, pusher)

    async def on_bus(msg: dict) -> None:
        await hub.on_bus(msg)
        await runner.on_bus(msg)

    await bus.start(on_bus)
    app.state.settings, app.state.pool, app.state.llm = settings, pool, llm
    app.state.bus, app.state.hub, app.state.runner, app.state.pusher = bus, hub, runner, pusher

    tasks = [asyncio.create_task(report_instance(app))]
    if settings.run_simulator:
        tasks.append(asyncio.create_task(runner.run_forever()))
    if settings.keep_awake_url:
        tasks.append(asyncio.create_task(keep_awake(settings.keep_awake_url, settings.keep_awake_seconds)))
        log.info("keep-awake: visiting %s/api/health every %.0f s", settings.keep_awake_url.rstrip("/"),
                 settings.keep_awake_seconds)
    log.info("instance %s ready (redis: %s, ai: %s)", settings.instance_id,
             "yes" if settings.redis_url else "no", "on" if llm.enabled else "off")
    try:
        yield
    finally:
        for t in tasks:
            t.cancel()
        await hub.stop()
        await bus.stop()
        await llm.close()
        await pusher.close()
        await pool.close()


async def keep_awake(url: str, every: float, client: httpx.AsyncClient | None = None) -> None:
    """Visit our own health page through the public address every few minutes.

    Render's free plan puts a service to sleep after 15 minutes without a request from
    outside, and a sleeping demo wakes up with a new, empty match. A visit through the
    public address comes in from outside like a fan's, so the service stays awake. It
    does not depend on an outside scheduler: GitHub's scheduled workflows can run late.
    """
    target = url.rstrip("/") + "/api/health"
    own = client is None
    client = client or httpx.AsyncClient(timeout=30)
    try:
        while True:
            await asyncio.sleep(every)
            try:
                r = await client.get(target)
                if r.status_code != 200:
                    log.warning("keep-awake: %s answered %s", target, r.status_code)
            except Exception as e:  # a missed visit must never stop the app
                log.warning("keep-awake: could not reach %s: %r", target, e)
    finally:
        if own:
            await client.aclose()


async def report_instance(app: FastAPI) -> None:
    """Tell the status page this instance is alive, and how many fans it serves."""
    while True:
        try:
            await app.state.pool.execute(
                """insert into instances (id, connections, is_leader, seen_at) values ($1, $2, $3, now())
                   on conflict (id) do update set connections = $2, is_leader = $3, seen_at = now()""",
                settings.instance_id, app.state.hub.connections, app.state.runner.is_leader)
        except Exception:
            log.warning("could not report instance status")
        await asyncio.sleep(5)


app = FastAPI(title="Krikbuzz Live", version="1.0.0", lifespan=lifespan)
errors.install(app)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class ApiGZip(GZipMiddleware):
    """Compresses API answers. The web app's files are compressed once, in web_app below,
    instead of on every request: that matters on a host with a fraction of a CPU core."""

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/api/"):
            await super().__call__(scope, receive, send)
        else:
            await self.app(scope, receive, send)


# WebSockets are not touched. Caddy also compresses in production; this covers the
# app running on its own, for example on a PaaS.
app.add_middleware(ApiGZip, minimum_size=1000, compresslevel=6)
for module in (auth, matches, predictions, chat, ask, push):
    app.include_router(module.router)


@app.websocket("/ws")
async def websocket(ws: WebSocket, matchId: str = "demo", since: int | None = None):  # noqa: N803
    row = await ws.app.state.pool.fetchrow("select state from matches where id = $1", matchId)
    if row is None:
        await ws.close(code=4404, reason="no such match")
        return
    await ws.app.state.hub.serve(ws, matchId, since, row["state"])


# ---- the web app (built React files) -------------------------------------------
STATIC = Path(settings.static_dir).resolve()
_index_cache: dict = {"html": None, "page": "", "gz": b"", "at": 0.0}
# Text files are gzipped once and kept in memory (the whole app is under 1 MB).
# Fonts and images are already compressed, so they are sent as they are.
COMPRESSIBLE = {".js", ".css", ".html", ".svg", ".json", ".webmanifest", ".txt", ".map"}
_gz_files: dict[Path, tuple[float, bytes]] = {}


def _gzipped(file: Path) -> bytes:
    mtime = file.stat().st_mtime
    hit = _gz_files.get(file)
    if hit is None or hit[0] != mtime:
        hit = (mtime, gzip.compress(file.read_bytes(), compresslevel=9, mtime=0))
        _gz_files[file] = hit
    return hit[1]


def _accepts_gzip(request: Request) -> bool:
    return "gzip" in request.headers.get("accept-encoding", "").lower()


async def _index_page(request: Request) -> tuple[str, bytes]:
    """index.html with the current score inside, so it shows before any JavaScript runs,
    and the same page gzipped. Rebuilt at most once a second, however many fans arrive."""
    mtime = (STATIC / "index.html").stat().st_mtime
    if _index_cache["html"] is None or _index_cache.get("mtime") != mtime:
        _index_cache.update(html=(STATIC / "index.html").read_text(), mtime=mtime, at=0.0)
    if time.monotonic() - _index_cache["at"] > 1:
        row = await request.app.state.pool.fetchrow("select id, last_seq, state from matches where id = 'demo'")
        snap = {"matchId": row["id"], "lastSeq": row["last_seq"], "state": row["state"]} if row else None
        snap_js = json.dumps(snap).replace("</", "<\\/")
        page = _index_cache["html"].replace("</head>", f"<script>window.__SNAPSHOT__={snap_js}</script></head>", 1)
        _index_cache.update(page=page, gz=gzip.compress(page.encode(), compresslevel=6, mtime=0),
                            at=time.monotonic())
    return _index_cache["page"], _index_cache["gz"]


@app.get("/{path:path}", include_in_schema=False)
async def web_app(path: str, request: Request):
    if path.startswith(("api/", "ws")):
        return JSONResponse({"detail": "Not found", "code": "not_found"}, status_code=404)
    if not (STATIC / "index.html").exists():
        return HTMLResponse("<h1>Krikbuzz Live API</h1><p>The web app is not built. Run npm run build in frontend/.</p>")
    file = (STATIC / path).resolve()
    if path and file.is_file() and STATIC in file.parents:
        headers = {"Cache-Control": "public, max-age=31536000, immutable"} if path.startswith("assets/") else {
            "Cache-Control": "no-cache"}
        if file.suffix in COMPRESSIBLE:
            headers["Vary"] = "Accept-Encoding"
            if _accepts_gzip(request) and file.stat().st_size >= 1000:
                media = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
                return Response(_gzipped(file), media_type=media, headers={**headers, "Content-Encoding": "gzip"})
        return FileResponse(file, headers=headers)
    page, gz = await _index_page(request)
    headers = {"Cache-Control": "no-cache", "Vary": "Accept-Encoding"}
    if _accepts_gzip(request):
        return Response(gz, media_type="text/html; charset=utf-8", headers={**headers, "Content-Encoding": "gzip"})
    return HTMLResponse(page, headers=headers)
