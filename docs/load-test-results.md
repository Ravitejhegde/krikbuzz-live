# Load test results

Run on 22 December 2026 in a cloud workspace (16 vCPU), with Postgres 16 and Redis 7 on the
same machine, using `scripts/loadtest.py`. The load generator also ran on that machine, so these
numbers are a floor for the server, not a ceiling.

| Test | Clients | Every client got every ball, in order | Delivery time (stored to received) |
| --- | --- | --- | --- |
| Two instances + Redis, 20% of clients drop and reconnect | 500 | 500 of 500 | median 22-34 ms, p95 about 70 ms |
| Two instances + Redis | 3,000 (1,500 each) | 3,000 of 3,000 | 100% within 1 s, max 516 ms |
| One instance, compression off | 1,500 | 1,500 of 1,500 | median 62-72 ms, p95 under 260 ms |
| The live demo on Render's free plan (0.1 CPU), from GitHub Actions in the US to Singapore | 50 | 50 of 50 | median 11 ms, p95 205 ms, max 218 ms |
| The free-plan container held to 0.1 CPU and 512 MB in a cgroup | 50 | 50 of 50 | median 6 ms, p95 324 ms, max 498 ms |

## What we found: WebSocket compression costs memory

Uvicorn turns on per-message compression for WebSockets by default. Each connection then keeps its
own compression buffers. With it on, one instance used about 516 MB after 1,500 clients, and memory
kept rising over repeated rounds (562, 670, 719, 733 MB). With `--ws-per-message-deflate false`:

| | After 1,500 clients | After 4 rounds |
| --- | --- | --- |
| Compression on | 516 MB | 733 MB, still rising |
| Compression off | 145 MB | 156 MB, flat |

A ball message is about 700 bytes, so compression saved little bandwidth. It is now off in the
Dockerfile and every run command. That is roughly 50 KB per connection instead of about 300 KB.

## Fail-over

With two instances running, the instance acting as ball worker was killed with SIGKILL. The other
instance took the Postgres advisory lock, rebuilt the match state from the stored balls, and kept
bowling. A fan connected to the surviving instance saw seq 18 to 34 with no gap.
