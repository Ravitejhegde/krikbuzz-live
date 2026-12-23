"""The WebSocket hub: sends every ball to every fan of a match, in order.

How a fan gets every ball, including the ones missed while offline:

1. Each connection remembers `last_sent`, the seq of the newest ball it has
   sent. A reconnecting fan passes `?since=<seq>`, which starts it there.
2. One loop per connection sends every ball after `last_sent`, oldest first,
   then sleeps until the room wakes it. Replay and live use this same loop,
   so there is no moment where a ball can slip between "catching up" and
   "live".
3. Recent balls sit in a memory buffer. Older ones are read from Postgres.

How the hub never misses a ball itself:

- New balls arrive from the bus. If seq 105 arrives after 103, the room
  reads 104 from Postgres before accepting 105.
- A watchdog asks Postgres for the newest seq when nothing has arrived for a
  while, in case the last message of a burst was lost.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque

import asyncpg
from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketState

from .config import settings
from .messages import BALL_COLUMNS, dumps, now_ms, row_to_ball

log = logging.getLogger("krikbuzz.hub")


class Conn:
    __slots__ = ("ws", "last_sent", "wake", "events", "closed")

    def __init__(self, ws: WebSocket, last_sent: int) -> None:
        self.ws = ws
        self.last_sent = last_sent
        self.wake = asyncio.Event()
        # Chat and other non-ball events. Bounded, so a stuck phone cannot
        # make the server hold an endless queue for it.
        self.events: deque[str] = deque(maxlen=200)
        self.closed = False


class Room:
    """Everyone watching one match on this instance."""

    def __init__(self, match_id: str, pool: asyncpg.Pool) -> None:
        self.match_id = match_id
        self.pool = pool
        self.conns: set[Conn] = set()
        self.latest = 0
        # Contiguous run of recent balls: self.buf[i] is seq self.buf_lo + i.
        self.buf: list[str] = []
        self.buf_lo = 1
        self.last_ball_at = 0.0
        self._lock = asyncio.Lock()

    # ---- loading balls ------------------------------------------------------
    async def load(self) -> None:
        rows = await self.pool.fetch(
            f"select {BALL_COLUMNS} from balls where match_id = $1 order by seq desc limit $2",
            self.match_id, settings.buffer_size // 2,
        )
        rows = list(reversed(rows))
        if rows:
            self.buf = [dumps(row_to_ball(r)) for r in rows]
            self.buf_lo = rows[0]["data"]["seq"]
            self.latest = rows[-1]["data"]["seq"]
        else:
            latest = await self.pool.fetchval("select last_seq from matches where id = $1", self.match_id)
            self.latest = latest or 0
            self.buf_lo = self.latest + 1
        self.last_ball_at = asyncio.get_running_loop().time()

    async def fetch(self, after: int, limit: int) -> list[tuple[int, str]]:
        rows = await self.pool.fetch(
            f"select {BALL_COLUMNS} from balls where match_id = $1 and seq > $2 order by seq limit $3",
            self.match_id, after, limit,
        )
        return [(r["data"]["seq"], dumps(row_to_ball(r))) for r in rows]

    def _append(self, seq: int, text: str) -> None:
        if not self.buf:
            self.buf_lo = seq
        self.buf.append(text)
        self.latest = seq
        self.last_ball_at = asyncio.get_running_loop().time()
        # Trim in chunks, not on every ball, so trimming stays cheap.
        if len(self.buf) > settings.buffer_size * 1.5:
            drop = len(self.buf) - settings.buffer_size
            del self.buf[:drop]
            self.buf_lo += drop

    async def on_ball(self, seq: int, text: str) -> None:
        async with self._lock:
            if seq <= self.latest:
                return  # a repeat
            if seq > self.latest + 1:
                # A ball went missing on the bus. Read it from Postgres.
                for s, t in await self.fetch(self.latest, seq - self.latest - 1):
                    if s == self.latest + 1:
                        self._append(s, t)
                if seq != self.latest + 1:
                    log.warning("room %s: gap before seq %s not in db yet", self.match_id, seq)
                    return
            self._append(seq, text)
        self.wake_all()

    def replace(self, seq: int, text: str) -> None:
        """A ball changed after it was sent, e.g. its AI commentary arrived."""
        i = seq - self.buf_lo
        if 0 <= i < len(self.buf):
            self.buf[i] = text

    def after(self, since: int) -> list[tuple[int, str]] | None:
        """Buffered balls after `since`, or None if they must come from Postgres."""
        if since >= self.latest:
            return []
        if since < self.buf_lo - 1:
            return None
        start = since - self.buf_lo + 1
        return [(self.buf_lo + i, self.buf[i]) for i in range(start, len(self.buf))]

    # ---- fan-out --------------------------------------------------------------
    def wake_all(self) -> None:
        for c in self.conns:
            c.wake.set()

    def broadcast(self, text: str) -> None:
        for c in self.conns:
            c.events.append(text)
            c.wake.set()

    async def watchdog(self) -> None:
        """Catch balls whose bus message was lost (see module docstring)."""
        loop = asyncio.get_running_loop()
        while True:
            await asyncio.sleep(2)
            if not self.conns:
                continue
            if loop.time() - self.last_ball_at < settings.ball_interval * 2 + 1:
                continue
            try:
                newest = await self.pool.fetchval("select last_seq from matches where id = $1", self.match_id)
                if newest and newest > self.latest:
                    for s, t in await self.fetch(self.latest, newest - self.latest):
                        await self.on_ball(s, t)
                else:
                    self.last_ball_at = loop.time()
            except Exception:
                log.exception("watchdog failed for %s", self.match_id)


class Hub:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool
        self.rooms: dict[str, Room] = {}
        self._tasks: list[asyncio.Task] = []
        self._room_lock = asyncio.Lock()

    @property
    def connections(self) -> int:
        return sum(len(r.conns) for r in self.rooms.values())

    async def room(self, match_id: str) -> Room:
        if match_id in self.rooms:
            return self.rooms[match_id]
        async with self._room_lock:
            if match_id not in self.rooms:
                room = Room(match_id, self.pool)
                await room.load()
                self.rooms[match_id] = room
                self._tasks.append(asyncio.create_task(room.watchdog()))
        return self.rooms[match_id]

    async def on_bus(self, msg: dict) -> None:
        """Called for every bus message, in publish order."""
        room = self.rooms.get(msg.get("match", ""))
        if room is None:
            return  # nobody here watches that match
        kind = msg.get("kind")
        if kind == "ball":
            await room.on_ball(msg["seq"], msg["text"])
        elif kind == "ball_update":
            room.replace(msg["seq"], msg["text"])
            if msg.get("event"):
                room.broadcast(msg["event"])
        elif kind == "event":
            room.broadcast(msg["text"])

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()

    # ---- one fan --------------------------------------------------------------
    async def serve(self, ws: WebSocket, match_id: str, since: int | None, state: dict) -> None:
        room = await self.room(match_id)
        await ws.accept()
        gap = None
        if since is None or since < 0:
            start = room.latest  # no `since`: live balls only
        else:
            start = min(since, room.latest)
            oldest_allowed = room.latest - settings.replay_max
            if start < oldest_allowed:
                gap = {"from": start, "to": oldest_allowed}
                start = oldest_allowed
        conn = Conn(ws, start)
        room.conns.add(conn)
        try:
            await self._send(conn, dumps({
                "type": "hello", "matchId": match_id, "latestSeq": room.latest, "since": since,
                "replaying": room.latest - start, "instance": settings.instance_id,
                "state": state, "serverTime": now_ms(),
            }))
            if gap:
                # Too far behind to replay ball by ball; the client loads the
                # scorecard instead. See README, "Replay limit".
                await self._send(conn, dumps({"type": "gap", **gap}))
            reader = asyncio.create_task(self._read(conn))
            sender = asyncio.create_task(self._send_loop(conn, room))
            done, pending = await asyncio.wait({reader, sender}, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            for t in done:
                if t.exception() and not isinstance(t.exception(), (WebSocketDisconnect, ConnectionError)):
                    log.debug("connection ended: %r", t.exception())
        except (WebSocketDisconnect, OSError, asyncio.TimeoutError) as e:
            # The fan left before the greeting went out (a dropped phone, a closed
            # tab). Nothing is lost: they reconnect with their last seq.
            log.debug("connection ended before hello: %r", e)
        finally:
            conn.closed = True
            room.conns.discard(conn)
            if ws.application_state != WebSocketState.DISCONNECTED:
                try:
                    await ws.close()
                except Exception:
                    pass

    async def _send(self, conn: Conn, text: str) -> None:
        # A phone that stops reading must not hold up the server forever.
        # Closing it is safe: it reconnects with its last seq and catches up.
        await asyncio.wait_for(conn.ws.send_text(text), settings.send_timeout)

    async def _send_loop(self, conn: Conn, room: Room) -> None:
        while True:
            conn.wake.clear()
            # 1. Every ball after last_sent, in order: replay and live alike.
            while True:
                batch = room.after(conn.last_sent)
                if batch is None:
                    batch = await room.fetch(conn.last_sent, 500)
                if not batch:
                    break
                for seq, text in batch:
                    await self._send(conn, text)
                    conn.last_sent = seq
            # 2. Then chat and other events. They come after the balls, so a
            #    chat message never reveals a ball the fan has not seen.
            while conn.events:
                await self._send(conn, conn.events.popleft())
            # 3. Sleep until something new arrives, with a heartbeat so the
            #    client can tell a quiet match from a dead connection.
            try:
                await asyncio.wait_for(conn.wake.wait(), settings.heartbeat)
            except asyncio.TimeoutError:
                await self._send(conn, dumps({"type": "ping", "latestSeq": room.latest, "serverTime": now_ms()}))

    async def _read(self, conn: Conn) -> None:
        """Clients may send {"type":"ping"}; we only need to notice closes."""
        while True:
            msg = await conn.ws.receive()
            if msg["type"] == "websocket.disconnect":
                return
            if msg.get("text") and '"ping"' in msg["text"]:
                # Queue it for the send loop: only one task writes to a socket.
                conn.events.append(dumps({"type": "pong", "serverTime": now_ms()}))
                conn.wake.set()
