"""Fan chat: send, rate limit, moderate, broadcast."""

from __future__ import annotations

import math

import asyncpg
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from .auth import current_user
from .config import settings
from .errors import ApiError
from .messages import dumps
from .moderation import moderate

router = APIRouter(prefix="/api/matches", tags=["chat"])
MAX_LEN = 200


class ChatIn(BaseModel):
    text: str


def _public(row, name: str) -> dict:
    return {"id": row["id"], "matchId": row["match_id"], "userId": row["user_id"], "name": name,
            "text": row["text"], "atSeq": row["at_seq"], "createdAt": row["created_at"].isoformat()}


@router.post("/{match_id}/chat", status_code=201)
async def send(match_id: str, body: ChatIn, request: Request, user: dict = Depends(current_user)):
    text = " ".join(body.text.split())
    if not 1 <= len(text) <= MAX_LEN:
        raise ApiError(400, f"Messages must be 1 to {MAX_LEN} characters.", "bad_length")
    pool: asyncpg.Pool = request.app.state.pool

    async with pool.acquire() as con, con.transaction():
        at_seq = await con.fetchval("select last_seq from matches where id = $1", match_id)
        if at_seq is None:
            raise ApiError(404, "No such match.", "no_match")
        # One fan's messages are counted one at a time, so two quick sends
        # cannot both slip under the limit. Works across instances, as the
        # lock and the count both live in Postgres.
        await con.execute("select pg_advisory_xact_lock(7, $1::int)", user["id"])
        recent = await con.fetch(
            "select created_at from chat_messages where user_id = $1 "
            "and created_at > now() - make_interval(secs => $2) order by created_at",
            user["id"], settings.chat_window)
        if len(recent) >= settings.chat_limit:
            now = await con.fetchval("select now()")
            wait = settings.chat_window - (now - recent[0]["created_at"]).total_seconds()
            retry = max(1, math.ceil(wait))
            raise ApiError(429, f"Slow down: {settings.chat_limit} messages per {int(settings.chat_window)} seconds. "
                           f"Try again in {retry} s.", "rate_limited", headers={"Retry-After": str(retry)},
                           retryAfter=retry)
        row = await con.fetchrow(
            "insert into chat_messages (match_id, user_id, text, status, at_seq) values ($1, $2, $3, 'checking', $4) "
            "returning *", match_id, user["id"], text, at_seq)

    verdict = await moderate(request.app.state.llm, text)
    if not verdict.allowed:
        await pool.execute("update chat_messages set status = 'blocked', reason = $2 where id = $1",
                           row["id"], verdict.reason)
        raise ApiError(422, f"Not sent: {verdict.reason}.", "blocked", reason=verdict.reason, by=verdict.by)

    await pool.execute("update chat_messages set status = 'sent' where id = $1", row["id"])
    message = _public(row, user["name"])
    await request.app.state.bus.publish({"kind": "event", "match": match_id,
                                         "text": dumps({"type": "chat", **message})})
    return {"message": message}


@router.get("/{match_id}/chat")
async def history(match_id: str, request: Request, limit: int = 50):
    pool: asyncpg.Pool = request.app.state.pool
    rows = await pool.fetch(
        """select c.*, u.name from chat_messages c join users u on u.id = c.user_id
           where c.match_id = $1 and c.status = 'sent' order by c.id desc limit $2""",
        match_id, max(1, min(limit, 100)))
    return {"messages": [_public(r, r["name"]) for r in reversed(rows)]}
