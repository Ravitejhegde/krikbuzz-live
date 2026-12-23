"""Over predictions: placing, locking, scoring and the leaderboard.

Locking works through the `matches` row:
- Adding a ball locks that row with FOR UPDATE and records `lastOver`.
- Placing a prediction locks it with FOR SHARE and checks `lastOver`.
So a prediction and the first ball of its over can never both "win": one
waits for the other, and the second one sees the first one's result.
The unique key on (match, run, user, innings, over) blocks double predictions.
"""

from __future__ import annotations

import time

import asyncpg
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from .auth import current_user, optional_user
from .cricket.engine import BUCKETS, runs_bucket
from .errors import ApiError

router = APIRouter(prefix="/api/matches", tags=["predictions"])


class PredictionIn(BaseModel):
    innings: int
    over: int
    bucket: str


def _public(row) -> dict:
    return {"id": row["id"], "run": row["run"], "innings": row["innings"], "over": row["over_no"],
            "overLabel": f"Over {row['over_no'] + 1}", "bucket": row["bucket"], "status": row["status"],
            "runsInOver": row["runs_in_over"], "points": row["points"],
            "createdAt": row["created_at"].isoformat()}


def open_overs(state: dict) -> tuple[int, int] | None:
    """The first (innings, over) still open for predictions, or None."""
    status = state.get("status")
    if status not in ("live", "innings_break"):
        return None
    innings = state.get("innings", 1)
    if status == "innings_break":
        return (2, 0)
    return (innings, state.get("lastOver", -1) + 1)


@router.post("/{match_id}/predictions", status_code=201)
async def place(match_id: str, body: PredictionIn, request: Request, user: dict = Depends(current_user)):
    if body.bucket not in BUCKETS:
        raise ApiError(400, "Bucket must be 0-5, 6-10 or 11+.", "bad_bucket")
    pool: asyncpg.Pool = request.app.state.pool
    async with pool.acquire() as con, con.transaction():
        m = await con.fetchrow("select run, state from matches where id = $1 for share", match_id)
        if m is None:
            raise ApiError(404, "No such match.", "no_match")
        state = m["state"]
        max_overs = state.get("maxOvers", 20)
        if body.innings not in (1, 2) or not 0 <= body.over < max_overs:
            raise ApiError(400, f"Over must be from 0 to {max_overs - 1} in innings 1 or 2.", "bad_over")
        first_open = open_overs(state)
        if first_open is None:
            raise ApiError(423, "This match has ended. Predictions open when the next one starts.", "match_over")
        if (body.innings, body.over) < first_open:
            raise ApiError(423, f"Over {body.over + 1} has already started, so it is locked.",
                           "prediction_locked", nextOpen={"innings": first_open[0], "over": first_open[1]})
        row = await con.fetchrow(
            """insert into predictions (match_id, run, user_id, innings, over_no, bucket)
               values ($1, $2, $3, $4, $5, $6)
               on conflict (match_id, run, user_id, innings, over_no) do nothing
               returning *""",
            match_id, m["run"], user["id"], body.innings, body.over, body.bucket,
        )
    if row is None:
        raise ApiError(409, f"You already predicted over {body.over + 1}.", "already_predicted")
    return {"prediction": _public(row)}


@router.get("/{match_id}/predictions/me")
async def mine(match_id: str, request: Request, user: dict = Depends(current_user)):
    pool: asyncpg.Pool = request.app.state.pool
    run = await pool.fetchval("select run from matches where id = $1", match_id)
    if run is None:
        raise ApiError(404, "No such match.", "no_match")
    rows = await pool.fetch(
        "select * from predictions where match_id = $1 and run = $2 and user_id = $3 order by innings, over_no",
        match_id, run, user["id"])
    return {"run": run, "predictions": [_public(r) for r in rows]}


# ---- called by the ball worker, inside the transaction that adds the ball --------
async def score_over(con: asyncpg.Connection, match_id: str, run: int, innings: int, over: int, runs: int) -> dict:
    actual = runs_bucket(runs)
    i = BUCKETS.index(actual)
    near = [BUCKETS[j] for j in (i - 1, i + 1) if 0 <= j < len(BUCKETS)]
    rows = await con.fetch(
        """update predictions
           set status = 'scored', runs_in_over = $5, scored_at = now(),
               points = case when bucket = $6 then 10 when bucket = any($7::text[]) then 3 else 0 end
           where match_id = $1 and run = $2 and innings = $3 and over_no = $4 and status = 'open'
           returning points""",
        match_id, run, innings, over, runs, actual, near,
    )
    return {"type": "over", "innings": innings, "over": over, "overLabel": f"Over {over + 1}",
            "runs": runs, "bucket": actual, "predictions": len(rows),
            "correct": sum(1 for r in rows if r["points"] == 10)}


async def void_unplayed(con: asyncpg.Connection, match_id: str, run: int, innings: int, last_over: int) -> None:
    """The innings ended early: overs never bowled score nothing."""
    await con.execute(
        """update predictions set status = 'void', scored_at = now()
           where match_id = $1 and run = $2 and innings = $3 and over_no > $4 and status = 'open'""",
        match_id, run, innings, last_over,
    )


# ---- leaderboard -------------------------------------------------------------------
_cache: dict[str, tuple[float, list[dict]]] = {}
CACHE_SECONDS = 2.0

RANKED = """
with totals as (
    select p.user_id, u.name, sum(p.points)::int as points,
           count(*) filter (where p.points = 10)::int as exact,
           count(*)::int as played
    from predictions p join users u on u.id = p.user_id
    where p.match_id = $1 and p.status = 'scored'
    group by p.user_id, u.name
)
select *, rank() over (order by points desc, exact desc)::int as rank,
          row_number() over (order by points desc, exact desc, user_id) as pos
from totals
"""


def _entry(r) -> dict:
    return {"rank": r["rank"], "userId": r["user_id"], "name": r["name"], "points": r["points"],
            "exact": r["exact"], "predictions": r["played"]}


@router.get("/{match_id}/leaderboard")
async def leaderboard(match_id: str, request: Request, limit: int = 100, user: dict | None = Depends(optional_user)):
    pool: asyncpg.Pool = request.app.state.pool
    limit = max(1, min(limit, 100))
    if not await pool.fetchval("select 1 from matches where id = $1", match_id):
        raise ApiError(404, "No such match.", "no_match")
    # Everyone asks for the leaderboard right after an over ends, so the top
    # of it is cached for two seconds instead of computed for every fan.
    cached = _cache.get(match_id)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS and len(cached[1]) >= limit:
        top = cached[1][:limit]
    else:
        rows = await pool.fetch(f"select * from ({RANKED}) t where pos <= 100 order by pos", match_id)
        full = [_entry(r) for r in rows]
        _cache[match_id] = (time.monotonic(), full)
        top = full[:limit]
    me = None
    if user:
        me = next((e for e in top if e["userId"] == user["id"]), None)
        if me is None:
            r = await pool.fetchrow(f"select * from ({RANKED}) t where user_id = $2", match_id, user["id"])
            me = _entry(r) if r else {"rank": None, "userId": user["id"], "name": user["name"],
                                      "points": 0, "exact": 0, "predictions": 0}
    return {"leaderboard": top, "me": me}
