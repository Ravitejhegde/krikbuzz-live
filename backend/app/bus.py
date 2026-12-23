"""Messages between instances: new balls, chat, commands.

With REDIS_URL set, every instance publishes to one Redis channel and every
instance (itself included) receives everything, in order. Without Redis, a
single instance passes messages to itself through a queue. Both have the same
interface, so the rest of the code does not care which one it gets.

Redis pub/sub can lose a message if an instance is disconnected for a moment.
That is safe here: the hub notices the missing seq and reads it from Postgres
(see hub.Room.on_ball and Room.watchdog).
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Awaitable, Callable

log = logging.getLogger("krikbuzz.bus")

Handler = Callable[[dict], Awaitable[None]]
CHANNEL = "krikbuzz:events"


class LocalBus:
    def __init__(self) -> None:
        self._queue: asyncio.Queue[dict] = asyncio.Queue()
        self._task: asyncio.Task | None = None
        self.healthy = True

    async def start(self, handler: Handler) -> None:
        async def consume() -> None:
            while True:
                msg = await self._queue.get()
                try:
                    await handler(msg)
                except Exception:  # one bad message must not stop the bus
                    log.exception("bus handler failed")

        self._task = asyncio.create_task(consume())

    async def publish(self, msg: dict) -> None:
        await self._queue.put(msg)

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()


class RedisBus:
    def __init__(self, url: str) -> None:
        import redis.asyncio as redis

        self._redis = redis.from_url(url, decode_responses=True, health_check_interval=10)
        self._task: asyncio.Task | None = None
        self.healthy = False

    async def start(self, handler: Handler) -> None:
        async def consume() -> None:
            while True:
                try:
                    pubsub = self._redis.pubsub()
                    await pubsub.subscribe(CHANNEL)
                    self.healthy = True
                    log.info("subscribed to redis channel %s", CHANNEL)
                    async for item in pubsub.listen():
                        if item.get("type") != "message":
                            continue
                        try:
                            await handler(json.loads(item["data"]))
                        except Exception:
                            log.exception("bus handler failed")
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.healthy = False
                    log.warning("redis subscription lost (%s), retrying in 1s", exc)
                    await asyncio.sleep(1)

        self._task = asyncio.create_task(consume())

    async def publish(self, msg: dict) -> None:
        try:
            await self._redis.publish(CHANNEL, json.dumps(msg, separators=(",", ":")))
        except Exception as exc:
            # The ball is already in Postgres; hubs will pick it up from there.
            self.healthy = False
            log.warning("redis publish failed: %s", exc)

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        await self._redis.aclose()


def make_bus(redis_url: str):
    return RedisBus(redis_url) if redis_url else LocalBus()
