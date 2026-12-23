"""Krikbuzz Live API: start-up, routes, the WebSocket, and the web app."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from . import ask, auth, chat, db, errors, matches, predictions
from .bus import make_bus
from .config import settings
from .hub import Hub
from .llm import LLM
from .worker import Runner

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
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
    runner = Runner(pool, bus, llm)

    async def on_bus(msg: dict) -> None:
        await hub.on_bus(msg)
        await runner.on_bus(msg)

    await bus.start(on_bus)
    app.state.settings, app.state.pool, app.state.llm = settings, pool, llm
    app.state.bus, app.state.hub, app.state.runner = bus, hub, runner

    tasks = [asyncio.create_task(report_instance(app))]
    if settings.run_simulator:
        tasks.append(asyncio.create_task(runner.run_forever()))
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
        await pool.close()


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
# Compress pages and JSON (WebSockets are not touched). Caddy also compresses in
# production; this covers running the app on its own, for example on a PaaS.
app.add_middleware(GZipMiddleware, minimum_size=1000)
for module in (auth, matches, predictions, chat, ask):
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
_index_cache: dict = {"html": None, "snap": None, "at": 0.0}


async def _index_html(request: Request) -> str:
    """index.html with the current score inside, so it shows before any JavaScript runs."""
    mtime = (STATIC / "index.html").stat().st_mtime
    if _index_cache["html"] is None or _index_cache.get("mtime") != mtime:
        _index_cache["html"], _index_cache["mtime"] = (STATIC / "index.html").read_text(), mtime
    if time.monotonic() - _index_cache["at"] > 1:
        row = await request.app.state.pool.fetchrow("select id, last_seq, state from matches where id = 'demo'")
        snap = {"matchId": row["id"], "lastSeq": row["last_seq"], "state": row["state"]} if row else None
        _index_cache["snap"] = json.dumps(snap).replace("</", "<\\/")
        _index_cache["at"] = time.monotonic()
    return _index_cache["html"].replace(
        "</head>", f"<script>window.__SNAPSHOT__={_index_cache['snap']}</script></head>", 1)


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
        return FileResponse(file, headers=headers)
    return HTMLResponse(await _index_html(request), headers={"Cache-Control": "no-cache"})
