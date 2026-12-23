"""Fan-out test: N WebSocket clients on one match, like the grading test.

For every ball it records when each client received it, and reports:
- delivery time: from the moment the ball was stored (its `ts`) to arrival
- spread: first client to last client, for the same ball
- missing or out-of-order balls per client
It can also drop some clients midway and reconnect them with `since`, to check
that replay fills the gap.

    python scripts/loadtest.py --url https://your-site --clients 50 --seconds 30
    python scripts/loadtest.py --url http://localhost:8080 --clients 500 --reconnect 0.2
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import time

import websockets


def pct(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    values = sorted(values)
    return values[min(len(values) - 1, int(p / 100 * len(values)))]


async def client(i: int, ws_url: str, seconds: float, drop: bool, out: dict, clock: dict) -> None:
    seqs: list[int] = []
    arrivals: dict[int, float] = {}
    since = None
    end = time.monotonic() + seconds
    dropped = False
    while time.monotonic() < end:
        url = ws_url + (f"&since={since}" if since is not None else "")
        try:
            async with websockets.connect(url, open_timeout=15, max_queue=None) as ws:
                hello = json.loads(await ws.recv())
                # Server clock minus ours. The smallest gap seen is the best
                # estimate (that message was the least delayed).
                clock["offset"] = max(clock.get("offset", -1e18), hello["serverTime"] / 1000 - time.time())
                while time.monotonic() < end:
                    if drop and not dropped and time.monotonic() > end - seconds / 2:
                        dropped = True
                        break  # go offline for a while
                    msg = json.loads(await asyncio.wait_for(ws.recv(), max(0.1, end - time.monotonic())))
                    if msg.get("serverTime"):
                        clock["offset"] = max(clock["offset"], msg["serverTime"] / 1000 - time.time())
                    if msg.get("type") == "ball":
                        seqs.append(msg["seq"])
                        arrivals[msg["seq"]] = time.monotonic()
                        out.setdefault("raw", []).append((time.time(), msg["ts"] / 1000))
                        since = msg["seq"]
        except (asyncio.TimeoutError, websockets.ConnectionClosed, OSError) as exc:
            if time.monotonic() < end - 1:
                out.setdefault("errors", []).append(f"client {i}: {exc!r}"[:120])
        if dropped and time.monotonic() < end:
            await asyncio.sleep(random.uniform(2, 5))  # offline: balls keep coming
    out.setdefault("clients", []).append((seqs, arrivals))


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--match", default="demo")
    ap.add_argument("--clients", type=int, default=50)
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--same-clock", action="store_true", help="server runs on this machine: no clock correction")
    ap.add_argument("--reconnect", type=float, default=0.0, help="share of clients that drop and reconnect")
    args = ap.parse_args()

    ws_url = args.url.replace("http", "ws", 1).rstrip("/") + f"/ws?matchId={args.match}"
    out: dict = {}
    clock: dict = {}
    droppers = set(random.sample(range(args.clients), int(args.clients * args.reconnect)))
    print(f"{args.clients} clients for {args.seconds:.0f} s on {ws_url} ({len(droppers)} will drop and reconnect)")
    started = time.monotonic()
    await asyncio.gather(*(client(i, ws_url, args.seconds, i in droppers, out, clock)
                           for i in range(args.clients)))

    clients = out.get("clients", [])
    first_seq = max(min(s) for s, _ in clients if s) if clients else 0
    last_seq = min(max(s) for s, _ in clients if s) if clients else 0
    window = set(range(first_seq, last_seq + 1))
    complete = gaps = disorder = 0
    for seqs, _ in clients:
        if window <= set(seqs):
            complete += 1
        else:
            gaps += 1
        if seqs != sorted(seqs) or len(seqs) != len(set(seqs)):
            disorder += 1
    spreads = []
    for seq in window:
        times = [arr[seq] for _, arr in clients if seq in arr]
        if len(times) == len(clients):
            spreads.append(max(times) - min(times))
    if args.same_clock:
        clock["offset"] = 0.0
    delays = [local + clock.get("offset", 0) - ts for local, ts in out.get("raw", [])]
    print(f"ran {time.monotonic() - started:.1f} s; balls {first_seq}..{last_seq} checked for every client")
    print(f"clients with every ball: {complete}/{len(clients)}; with gaps: {gaps}; out of order or repeated: {disorder}")
    if delays:
        print(f"delivery time (stored -> received): median {statistics.median(delays) * 1000:.0f} ms, "
              f"p95 {pct(delays, 95) * 1000:.0f} ms, max {max(delays) * 1000:.0f} ms")
        print(f"note: delivery times of reconnecting clients include their offline time" if droppers else "", end="")
    if spreads:
        print(f"\nspread between first and last client per ball: median {statistics.median(spreads) * 1000:.0f} ms, "
              f"max {max(spreads) * 1000:.0f} ms")
    live = [d for d in delays if d < 5]
    if live:
        print(f"live balls delivered within 1 s: {sum(1 for d in live if d < 1) / len(live) * 100:.1f}%")
    for e in out.get("errors", [])[:5]:
        print("error:", e)


if __name__ == "__main__":
    asyncio.run(main())
