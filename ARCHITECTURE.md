# Krikbuzz Live architecture

One rule shapes everything: **there is one ordered stream of balls, and every screen is a view of it.**
Scores, the scorecard, predictions, chat timing and AI answers all come from that stream, so they
cannot disagree with each other.

## Diagram

```mermaid
flowchart LR
    subgraph Fans
        P1[Phone / browser]
        P2[Phone / browser]
    end
    C[Caddy<br/>HTTPS + load balancer]
    subgraph API["API instances (same code)"]
        A1["api-1<br/>REST + WebSocket hub<br/>+ ball worker (leader)"]
        A2["api-2<br/>REST + WebSocket hub<br/>(standby worker)"]
    end
    R[(Redis<br/>pub/sub)]
    PG[(Postgres<br/>users, balls, predictions,<br/>chat, AI budget)]
    L[LLM<br/>Gemini / Groq / any<br/>OpenAI-compatible]

    P1 & P2 -->|HTTPS + WSS| C --> A1 & A2
    A1 -- "1. store ball (one transaction)" --> PG
    A1 -- "2. publish after commit" --> R
    R -- "3. every instance receives" --> A1 & A2
    A2 -. "replay and gap fill" .-> PG
    A1 -. "commentary, Ask routing,<br/>moderation, summaries<br/>(never in the ball path)" .-> L
```

## Parts

| Part | File | Job |
| --- | --- | --- |
| Cricket rules | `backend/app/cricket/engine.py` | Applies one delivery: runs, extras, legal balls, strike, wickets, innings end. No I/O, fully unit tested. |
| Simulator | `backend/app/cricket/simulator.py` | Decides each ball with realistic T20 odds (average about 170 runs). Plans the rest of an innings at once. |
| Scorecard | `backend/app/cricket/scorecard.py` | Rebuilds batting, bowling, extras and fall of wickets from stored balls. |
| Ball worker | `backend/app/worker.py` | The only writer of balls. Leader-elected with a Postgres advisory lock. |
| Hub | `backend/app/hub.py` | One send loop per WebSocket: replay and live are the same code. |
| Bus | `backend/app/bus.py` | Redis pub/sub between instances, or an in-process queue for one instance. |
| Predictions | `backend/app/predictions.py` | Locking, scoring and the leaderboard. |
| Chat | `backend/app/chat.py`, `moderation.py` | Rate limit in Postgres, rules + AI moderation, 422 on abuse. |
| AI | `llm.py`, `commentary.py`, `ask.py`, `summary.py` | Every AI output is checked against the data, with a fallback that needs no AI. |
| Web app | `frontend/src` | React. `live/matchStore.ts` owns the connection; screens only read from it. |

## Data model

| Table | Key | What it holds |
| --- | --- | --- |
| `users` | `id`, unique `email` | name, bcrypt hash, role `fan` or `admin` |
| `matches` | `id` (`demo`, `manual`) | `run` (which loop), `last_seq`, `status`, `state` (JSON: score, innings, `lastOver`) |
| `balls` | (`match_id`, `seq`) | the ball exactly as sent (JSON), `commentary`, `commentary_source` |
| `predictions` | unique (`match_id`, `run`, `user_id`, `innings`, `over_no`) | `bucket`, `status` open/scored/void, `points` |
| `chat_messages` | `id` | `text`, `status` checking/sent/blocked, `at_seq` (newest ball when sent) |
| `innings_summaries` | (`match_id`, `run`, `innings`) | title and 3 highlights, `source` ai/facts |
| `llm_usage` | (`day`, `feature`) | calls and failures, the shared daily AI budget |
| `ask_log` | `id` | every question, its intent, router and answer, for checking |
| `instances` | `id` | connections and leader flag, for the status page |
| `push_keys` | one row (`id` = 1) | the site's VAPID key pair for wicket alerts, made on first start |
| `push_subscriptions` | `endpoint` | one browser that wants wicket alerts: `user_id`, `match_id`, its keys `p256dh` and `auth` |

`seq` belongs to the match, not to a loop of it: it only ever goes up, by exactly 1. `run` tells
loops apart, so predictions from one loop never clash with the next.

## How one ball travels

1. The worker's clock fires (every 2.5 s) or an admin calls `/simulate`.
2. In **one transaction**: lock the `matches` row (`FOR UPDATE`), take `last_seq + 1`, insert the
   ball, save the new match state, and, if the over ended, score its predictions.
3. **After the commit**, publish the ball to Redis. A fan never sees a ball that is not stored.
4. Every instance receives it. Its room for that match appends it to a memory buffer and wakes
   every connection's send loop.
5. Each send loop sends every ball after its own `last_sent`, in order.

Measured: 3,000 clients on two instances, every ball to every client, all within 1 s
(`docs/load-test-results.md`).

## How a reconnecting fan gets missed balls

The client always knows the seq of the newest ball it showed. It reconnects with
`/ws?matchId=demo&since=<that seq>`. The server starts that connection's `last_sent` there and the
same send loop does the rest: first every missed ball from the memory buffer (or Postgres, if
older), then live balls. There is no separate "replay mode", so there is no moment where a ball can
fall between replay and live.

Extra safety nets:
- **On the server:** if the hub sees seq 105 after 103 (a lost Redis message), it reads 104 from
  Postgres first. A watchdog asks Postgres for the newest seq if the match goes quiet.
- **On the client:** `live/ballChecker.ts` ignores repeats and, on a gap, fetches the missing balls
  over REST before drawing the later one.
- **Silent connections:** the server sends a heartbeat every 3 s. After 6 s without any message
  the client treats the connection as dead and reconnects with jitter (1, 2, 4, 8, 15 s, plus up to
  50%), so phones do not all come back in the same second.
- **Too far behind:** replay is capped at 2,000 balls. Beyond that the server sends a `gap`
  message and the client shows the current scorecard instead.

## Predictions: locking and scoring

The match state holds `lastOver`, the over of the newest ball. An over is open while
`(innings, over)` is after `(innings, lastOver)`.

- Adding a ball locks the `matches` row `FOR UPDATE`.
- Placing a prediction locks it `FOR SHARE`, checks the over is still open, then inserts.

So a prediction and the first ball of its over are always ordered: if the prediction commits
first, it counts; if the ball commits first, the prediction sees the new `lastOver` and gets
**423 Locked**. Predictions do not block each other (shared locks). The unique key blocks a second
prediction for the same over (**409**). Scoring runs inside the transaction of the ball that ends
the over: 10 for the right bucket, 3 for the bucket next to it. If an innings ends mid-over, that
over is scored on its runs so far, and overs never bowled become `void`.

## AI: grounded, budgeted, never in the ball path

| Feature | What the AI does | What stops it inventing things | Without AI |
| --- | --- | --- | --- |
| Commentary | Writes one line per ball, a whole innings per request | `check_line()` rejects a line with any digit not in that ball's facts, a player not in that ball, or words that contradict it (a "four" on a dot ball) | Template line, marked `template` |
| Ask the match | Only picks an intent from a fixed list, plus a player name from the roster | It never writes the answer. Answers are fixed sentences filled from the scorecard. Unknown intents and players are refused | Rule-based router handles most questions anyway |
| Moderation | Classifies messages the rules let through | Rules run first and catch obvious abuse instantly | Rules only (fails open, see trade-offs) |
| Innings summary | Rewords 3 highlights built from the scorecard | A reworded highlight is kept only if its numbers and names are a subset of the original's | The plain highlights |

Commentary never blocks the feed: a ball goes out with or without its line. If the line is not
ready, the client keeps its space reserved, and a `commentary` message fills it in later.

**Budget.** Free tiers allow a few hundred requests a day, but the match bowls about 34,000 balls
a day. One request per innings instead of per ball needs about 260 requests a day. Every call is
counted in `llm_usage`, per feature per day, shared by all instances. When a feature's budget is
used up, it falls back to the version without AI.

## Wicket alerts (Web Push)

```mermaid
sequenceDiagram
    participant B as Browser (service worker)
    participant A as App server
    participant P as Push service (Google, Mozilla, Apple, Microsoft)
    B->>A: GET /api/push/key
    B->>P: subscribe with that key
    P-->>B: an address at the push service, and keys
    B->>A: POST /api/push/subscribe (signed in)
    Note over A: a wicket is stored and sent to fans
    A->>P: alert encrypted for that browser + VAPID signature
    P-->>B: push, even with the app closed
    B->>B: show the notification; a tap opens the match
```

- **One key pair for the site**, made on first start and kept in `push_keys`, so every app server signs
  with the same key and existing subscriptions keep working.
- **Only the ball writer sends**, right after the wicket is stored, in the background: the next ball
  never waits. Encryption runs in a low-priority thread; at most 10 requests go to push services at once.
- **Each alert is encrypted for one browser** (RFC 8291, `aes128gcm`): the push service carries it but
  cannot read it. A VAPID token (RFC 8292) proves it comes from us; one token per push service is reused
  for 12 hours, because signing costs CPU.
- **Only real push services.** The server POSTs to the address a browser gives it, so an address of a
  fan's choosing would let anyone aim the server at another site or at its own network. Addresses must
  be HTTPS at Google, Mozilla, Apple or Microsoft (`PUSH_HOSTS`).
- **Old news is dropped**: a TTL of 2 minutes, urgency high. A push service that answers 404 or 410
  (the fan turned alerts off, or the browser dropped them) gets the subscription deleted.
- **One notification per match**: the tag is the match, so the next wicket replaces the last one
  instead of piling up.

At 100,000 fans the cost is the encryption, one per device per wicket. It would move to a queue and a
pool of senders; the ball writer would only enqueue.

## What breaks first at 100,000 fans

Measured on this code: about 50 KB of memory per connection (with WebSocket compression off) and
3,000 clients on two instances with every ball under 0.6 s.

1. **Fan-out CPU on each instance.** Python sends each message to each socket one by one. At 100,000
   fans one ball is 100,000 sends. Fix: more instances behind the load balancer (Redis already
   spreads balls to all of them), or a dedicated WebSocket gateway (for example, a Go or Rust service
   that only fans out).
2. **Reconnect storms.** When a mobile network blips, many fans return at once and replay from
   memory or Postgres. Jittered backoff spreads them out. Next: serve recent replays only from the
   memory buffer and protect Postgres with a connection pooler (PgBouncer).
3. **The leaderboard after each over.** Every fan refreshes it together. The top 100 is cached for
   2 s and clients wait a random 0-2.5 s. Next: keep the leaderboard in a Redis sorted set.
4. **The prediction lock.** Every prediction takes a shared lock on one row. Fine for thousands per
   second; beyond that, check the over against an "over started at" time instead of a row lock.
5. **Redis pub/sub** is fine up to many instances; it is at-most-once, which the gap fill already
   handles.
6. **Bandwidth.** A ball message is about 1 KB, 400 bytes of it the crease figures (batters, bowler,
   partnership). At 100,000 fans that is about 100 MB per ball, 40 MB/s at one ball every 2.5 s.
   Next: send the crease only when it changes shape (new batter or bowler) and let clients add up
   the rest, or turn compression back on at the gateway once memory is not the limit.

## Where the live demo runs

The diagram above is the production shape (`docker-compose.yml`). The live demo is the same code
squeezed into one container on Render's free plan, which has a tenth of a CPU core, 512 MB and no disk:

```mermaid
flowchart LR
    F[Fans] -->|HTTPS + WSS| RP[Render's proxy<br/>HTTPS]
    subgraph Box["One container on Render's free plan: 0.1 CPU, 512 MB"]
        A["app server<br/>REST + WebSocket hub<br/>+ ball worker"]
        PG[(Postgres<br/>Unix socket only)]
        A --> PG
    end
    RP --> A
    A -.->|"every 5 min: its own /api/health,<br/>so the free plan never puts it to sleep"| RP
    GH[GitHub Actions] -->|"every 6 h: contract tests + 50 viewers<br/>every 5 min: /api/health, a backup"| RP
```

- **One app server.** With one instance, the in-process bus does Redis's job and Render's proxy does
  HTTPS, so Redis and Caddy stay off. `APP_SERVERS=2` turns both on in the same image.
- **Postgres inside the container.** Render's free Postgres expires after 30 days, before the demo
  must end, so the database lives in the container. A restart starts a fresh match; the test logins
  are created again at start. The empty database is made when the image is built, so a restart only
  starts Postgres.
- **It keeps itself awake.** The free plan puts a service to sleep after 15 minutes without a
  request from outside. On the first day it fell asleep, because GitHub's scheduled visits had not
  started running after two hours, and the next visitor got "502 Bad Gateway" while it woke. Now the
  app requests its own public address every 5 minutes (`keep_awake` in `main.py`); the request comes
  in through Render's proxy like a fan's, so it counts as a visit.
- **Three changes made it fit, all found by running the 40 fake fans on a tenth of a core:** two
  app servers used 743 MB, so one runs; bcrypt during a sign-up rush delayed live balls by up to 5 s,
  so passwords are hashed in a low-priority thread; and every file was gzipped again on every
  request, so the web app's files are gzipped once and kept.
- **Measured** held to 0.1 CPU and 512 MB ([docs/free-host-test.md](docs/free-host-test.md)): 50
  viewers got every ball, p95 324 ms, slowest 498 ms. 40 fans signing up over 30 seconds: 146 of 146
  checks, live balls p95 201 ms and at most 502 ms, memory peak 141 MB. A lone sign-up takes about
  0.8 s, because bcrypt gets a tenth of a core. On the real site, 50 viewers from GitHub Actions got
  every ball, slowest 218 ms.

## Trade-offs

| Choice | Why | Cost |
| --- | --- | --- |
| Postgres advisory lock for the single writer | No extra service; fail-over in seconds; seq can never fork | A short pause in balls while a new leader takes over |
| Balls published after commit | Fans never see a ball that could be lost | A few milliseconds more latency |
| Plan a whole innings at once | One AI request per innings fits the free quota | The plan sits in memory; a restart replans from the stored balls |
| Scorecard recomputed from balls | Cannot drift from the feed | Some CPU; cached per seq |
| Moderation fails open when the AI is down | Chat keeps working; the rules still block obvious abuse | Subtle abuse may pass during an outage |
| Chat rate limit in Postgres | Correct across instances without more Redis code | One small query per message |
| No sticky sessions | Any instance can replay any fan | Needs the shared buffer or Postgres for replay |
| WebSocket compression off | About 6 times less memory per connection | A little more bandwidth on tiny messages |
| Login pause keyed by email and IP | Slows password guessing without letting a stranger lock out the shared demo account | Guessing from many IPs is only slowed by bcrypt; a WAF or CAPTCHA would be next |
| Each ball carries the crease figures | The mini scorecard is exact after every ball, with no extra request | About 400 more bytes per ball for every fan |
| Live demo: one container with Postgres inside, on a free plan | Free until 31 January with no card, one thing to deploy | A restart forgets sign-ups and the leaderboard; one app server, not two |
| Passwords hashed in a low-priority thread | Live balls stay on time while many fans sign up | In a sign-up rush on a small host, each sign-up waits its turn |

## Frontend design

The look is "Night match": a navy TV score bug on top, white cards on a cool grey page below.

- **One navy score bug** on every screen: both teams with crests, the chase ("need 38 in 23") in
  cyan, CRR, RRR and the connection state (a red LIVE pill, or Reconnecting, Catching up, Offline).
  A wicket replaces the chase line for two seconds. Its height never changes, so the page under it
  does not jump when a match ends or starts.
- **Cards below**: rounded white cards with a soft shadow, not boxes drawn with lines; tables with
  tabular figures and scorecard conventions (c), †, "c & b", fall of wickets, O-M-R-W. Colour is used
  only for what happened: blue fours, violet sixes, red wickets, each team's colour, and cyan for
  what is live or chosen.
- **Little text**: headings in sentence case, no small capitals, and no sentences explaining the app.
- **Phone**: five tabs in the score bug. **Laptop**: Live and Scorecard on the left; the prediction
  box and a card with chat, leaderboard and Ask on the right, so fans can predict while reading.
- Dark mode has its own navy colours, not an inverted light mode. Every colour pair is checked for
  4.5:1 contrast in both; axe-core finds 0 problems on 22 views.
- **Match charts** in the Scorecard tab: the runs race (both innings' running totals on one axis, a dot
  for each wicket), runs per over (one column per team per over, wickets on top) and partnerships.
  They are plain SVG drawn from the scorecard the server already sends: no chart library and no extra
  request. A crosshair (or the arrow keys) reads every team at that over; every number is also in a
  table under "Show the numbers".
- **Chart colours are tested, not picked.** The team colours failed the colour-blindness validator as
  chart colours (Rhinos are grey, and Comets' teal sits too close to it), so charts use three hues
  that pass in every pairing, in light and dark mode: Tigers orange, Kites blue, Comets teal, and
  Rhinos take whichever of the three their opponent is not using (`teamHues` in `charts.ts`).
  They were checked again on the navy dark-mode card (#0F1A2B) and still pass.

### Small and fast on a phone

Lighthouse on a phone (slow 4G, a 4 times slower CPU), balls at the live speed, median of 5 runs:

| | Before (23 Dec) | After (24 Dec) |
| --- | --- | --- |
| Performance score | 90 | 98 |
| First paint | 2.2 s | 1.4 s |
| Largest paint | 2.7 s | 2.0 s |
| Layout shift | 0.087 | 0.009 |
| First load | 205 KB | 109 KB |

- **One font file.** Text uses the phone's own font (San Francisco, Roboto, Segoe UI), so there is
  nothing to download. Only Barlow Condensed bold ships, for scores: 22 KB instead of five files
  (111 KB). It is part of the app, so scores look the same offline.
- **Screens load when needed.** Scorecard, Chat, Leaderboard, Ask and the status page are separate
  files (7 KB less JavaScript before the first paint). When the page is idle they are fetched in the
  background, so tabs open at once and the service worker keeps them for offline use. A screen that
  cannot load shows a Reload button instead of a blank app.
- **A new ball renders one row.** Commentary rows are memoised, and rows off screen are not laid out
  or painted (`content-visibility`).
- **Nothing jumps.** Placeholders are as tall as the cards they stand for, the two batters keep their
  rows when the strike changes (`stableOrder` in `format.ts`), and the recent-balls row is there
  before the balls arrive.
- **Start-up asks in parallel.** The scorecard is fetched at the same time as the match and kept for
  offline use, so the offline scorecard works even for a fan who never opened that tab.
- **Bounded server memory.** The shared scorecard cache keeps the newest 8 cards (`CardCache` in
  `matches.py`). It used to keep one per match, which grows for weeks on a demo that plays match
  after match.

### While you were away

Score apps make a returning fan scroll back through the commentary. Here, a fan who missed an over
or more gets one card instead. It reuses the replay: the balls a reconnecting fan is sent, or, for a
fan who closed the app, every ball since the last one this device showed (saved when the page is
hidden or closed, and fetched with the first page of balls). `buildRecap` in `recap.ts` turns them
into the score then and now, each wicket, fifties, boundaries, the best whole over and the result.
It reads only the stored balls, with no AI, so it cannot show a number that did not happen. It is
tested on balls from the real engine (`scripts/make_recap_fixture.py`).

### Text size

Every font size and text line height is in rem, so the browser's own text-size setting works. The
menu's Larger text switch puts one class on `<html>` that adds an eighth on top. Boxes sized by a
line of text (team rows, the status line) are in rem too, so they grow with it. Checked with text
on and off on a 360 px phone and a laptop: nothing overflows, and axe-core finds 0 problems.
