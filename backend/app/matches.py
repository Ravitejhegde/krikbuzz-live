"""Matches, balls, scorecard, admin simulate, and the public status page."""

from __future__ import annotations

import time

import asyncpg
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from .auth import admin_user
from .cricket.scorecard import build_scorecard
from .errors import ApiError
from .messages import BALL_COLUMNS, row_to_ball

router = APIRouter(prefix="/api", tags=["matches"])
MAX_PAGE = 2000


def match_summary(row) -> dict:
    st = row["state"] or {}
    return {"id": row["id"], "title": row["title"], "mode": row["mode"], "status": row["status"],
            "run": row["run"], "lastSeq": row["last_seq"], "teams": st.get("teams"),
            "score": st.get("score"), "firstInnings": st.get("firstInnings"), "result": st.get("result"),
            "state": st}


async def get_match(pool: asyncpg.Pool, match_id: str):
    row = await pool.fetchrow("select * from matches where id = $1", match_id)
    if row is None:
        raise ApiError(404, "No such match.", "no_match")
    return row


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.get("/matches")
async def list_matches(request: Request):
    rows = await request.app.state.pool.fetch(
        "select * from matches order by case when id = 'demo' then 0 else 1 end, id")
    return {"matches": [match_summary(r) for r in rows]}


@router.get("/matches/{match_id}")
async def match_detail(match_id: str, request: Request):
    return {"match": match_summary(await get_match(request.app.state.pool, match_id))}


@router.get("/matches/{match_id}/balls")
async def balls(match_id: str, request: Request, since: int = 0, limit: int = 500):
    """Every ball after `since`, oldest first, in pages of up to 2000.

    When there are more, `hasMore` is true: ask again with `since=nextSince`.
    """
    pool: asyncpg.Pool = request.app.state.pool
    m = await get_match(pool, match_id)
    limit = max(1, min(limit, MAX_PAGE))
    rows = await pool.fetch(
        f"select {BALL_COLUMNS} from balls where match_id = $1 and seq > $2 order by seq limit $3",
        match_id, max(since, 0), limit)
    out = [row_to_ball(r) for r in rows]
    next_since = out[-1]["seq"] if out else max(since, 0)
    return {"balls": out, "latestSeq": m["last_seq"], "nextSince": next_since,
            "hasMore": next_since < m["last_seq"]}


_cards: dict[tuple[str, int], tuple[int, dict]] = {}


@router.get("/matches/{match_id}/scorecard")
async def scorecard(match_id: str, request: Request, response: Response, run: int | None = None):
    pool: asyncpg.Pool = request.app.state.pool
    m = await get_match(pool, match_id)
    run = run or m["run"]
    # Fans refresh the card after new balls, so it is computed once per ball
    # and shared, not once per fan. A CDN may also keep it for a second.
    cached = _cards.get((match_id, run))
    if cached and cached[0] == m["last_seq"]:
        card = cached[1]
    else:
        rows = await pool.fetch("select data from balls where match_id = $1 and run = $2 order by seq", match_id, run)
        card = build_scorecard([r["data"] for r in rows])
        _cards[(match_id, run)] = (m["last_seq"], card)
    response.headers["Cache-Control"] = "public, max-age=1"
    summaries = await pool.fetch(
        "select innings, summary, source from innings_summaries where match_id = $1 and run = $2 order by innings",
        match_id, run)
    return {"matchId": match_id, "run": run, "state": m["state"], **card,
            "summaries": [{"innings": s["innings"], "source": s["source"], **s["summary"]} for s in summaries]}


class SimulateIn(BaseModel):
    balls: int = 6


@router.post("/matches/{match_id}/simulate")
async def simulate(match_id: str, request: Request, body: SimulateIn | None = None,
                   _admin: dict = Depends(admin_user)):
    """Admin only: bowl the next balls right now (1 to 36)."""
    await get_match(request.app.state.pool, match_id)
    count = max(1, min((body.balls if body else 6), 36))
    seqs = await request.app.state.runner.simulate(match_id, count)
    if seqs is None:
        raise ApiError(503, "The ball worker did not answer. Try again in a few seconds.", "worker_unavailable")
    return {"bowled": len(seqs), "seqs": seqs, "lastSeq": seqs[-1] if seqs else None}


@router.get("/status")
async def status(request: Request):
    """Public health page data: is the match moving, and who serves it."""
    pool: asyncpg.Pool = request.app.state.pool
    now = time.time()
    matches = await pool.fetch("""
        select m.id, m.status, m.last_seq, m.run, extract(epoch from now() - b.created_at) as age
        from matches m left join balls b on b.match_id = m.id and b.seq = m.last_seq order by m.id""")
    instances = await pool.fetch(
        "select id, connections, is_leader, extract(epoch from now() - seen_at) as age "
        "from instances where seen_at > now() - interval '30 seconds' order by id")
    usage = await pool.fetch("select feature, calls, failures from llm_usage where day = current_date order by feature")
    devices = await pool.fetchval("select count(*) from push_subscriptions")
    state = request.app.state
    return {
        "status": "ok", "time": now, "instance": state.settings.instance_id,
        "redis": "connected" if getattr(state.bus, "healthy", True) and state.settings.redis_url else (
            "not used" if not state.settings.redis_url else "reconnecting"),
        "ai": "on" if state.llm.enabled else "off (template commentary)",
        "matches": [{"id": m["id"], "status": m["status"], "lastSeq": m["last_seq"], "run": m["run"],
                     "lastBallSecondsAgo": round(float(m["age"]), 1) if m["age"] is not None else None}
                    for m in matches],
        "instances": [{"id": i["id"], "connections": i["connections"], "leader": i["is_leader"],
                       "seenSecondsAgo": round(float(i["age"]), 1)} for i in instances],
        "llmToday": [dict(u) for u in usage],
        # Wicket alerts: devices signed up, and what this instance sent since it started.
        "push": {"devices": devices, "sent": state.pusher.sent, "gone": state.pusher.gone,
                 "failed": state.pusher.failed},
    }
