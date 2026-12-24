# Krikbuzz Live

A real-time cricket match centre. A simulated T20 match bowls a ball every 2.5 seconds, forever.
Every fan gets every ball within a second, a fan who loses network catches up without missing a
ball, and the match comes with predictions, a leaderboard, fan chat and "Ask the match".

**Live demo:** https://krikbuzz-live-j4r9.onrender.com · **Landing page:** https://ravitejhegde.github.io/krikbuzz-live/ · **Status page:** https://krikbuzz-live-j4r9.onrender.com/status

<p align="center">
  <a href="https://krikbuzz-live-j4r9.onrender.com"><img src="https://ravitejhegde.github.io/krikbuzz-live/img/live-demo.gif" width="270" alt="The live match on a phone: the score, the last balls and the commentary update as each ball is bowled"></a>
  &nbsp;
  <a href="https://krikbuzz-live-j4r9.onrender.com"><img src="https://ravitejhegde.github.io/krikbuzz-live/img/desktop.png" width="560" alt="The app on a laptop: the match on the left, the prediction card and Ask the match on the right"></a>
</p>

The live demo runs on Render's free plan (see [below](#the-live-demo-one-container-on-renders-free-plan)):
the first visit after a restart can take about a minute.

Read [ARCHITECTURE.md](ARCHITECTURE.md) for the design, and
[docs/load-test-results.md](docs/load-test-results.md) for measured numbers.

## Test logins

| Role | Email | Password |
| --- | --- | --- |
| Fan | `fan@krikbuzz.live` | `fan-pass-123` |
| Admin | `admin@krikbuzz.live` | `krikbuzz-demo-admin` on the live demo; `ADMIN_PASSWORD` from `.env` when you run it |

Anyone can also sign up. Sign-up always creates a fan; a `role` sent by the client is ignored.
The demo admin password is public on purpose, so you can test the admin-only `/simulate`. That is
the only thing an admin can do: bowl the next balls now.

## Feature status

| Requirement | Status | Where |
| --- | --- | --- |
| M1 Auth and roles | Done. bcrypt, JWT bearer tokens, admin checked in the database; 5 wrong passwords in 10 minutes pause logins for that email and IP | `backend/app/auth.py` |
| M2 Live feed | Done. Every delivery stored with seq; overs count legal balls; run rate correct to the ball | `cricket/engine.py`, `worker.py` |
| M3 Realtime | Done. One send loop per connection; reconnect with `since` replays every missed ball, in order, before live ones | `hub.py`, `frontend/src/live/matchStore.ts` |
| M4 Predictions | Done. Locked when the over starts (row lock), one per fan per over, scored 10/3/0, live leaderboard | `predictions.py` |
| M5 Fan chat | Done. Realtime, 5 messages per 10 s (429), AI moderation with 422 | `chat.py`, `moderation.py` |
| M6a AI commentary | Done. One line per ball from ball data only, checked, never blocks the feed | `commentary.py` |
| M6b Ask the match | Done. Numbers from stored data only; refuses what the data cannot answer | `ask.py` |
| M7 Product quality | Done. Navy broadcast-style score bug with white cards ("Night match"), mini scorecard (batters, bowler, partnership, last wicket), recent balls, full scorecard; phone tabs and a laptop layout with a right rail; loading, empty, error and offline states; keyboard tabs; screen reader announcements; dark mode. axe-core finds 0 problems on 22 views | `frontend/src` |
| G1 Two instances + Redis | Done and tested, including killing the instance that bowls | `bus.py`, `docker-compose.yml` |
| G2 Innings summary | Done. 3 highlights from the scorecard, reworded by AI when available | `summary.py` |
| Bonus: PWA offline scorecard | Done. App opens offline and shows the saved score and scorecard | `frontend/public/sw.js` |
| Bonus: Voice Ask | Done in browsers with speech recognition (Chrome, Edge, Safari) | `components/Ask.tsx` |
| Bonus: Wicket alerts | Done. Web Push: a notification on the phone or laptop even when the app is closed. Each alert is encrypted for that device (RFC 8291) and signed with the server's VAPID key (RFC 8292). Chrome, Edge, Firefox and Safari; iPhone and iPad after Add to Home Screen | `push.py`, `public/sw.js`, `src/push.ts` |
| Extra: While you were away | After a network drop, a locked phone or closing the app, a fan who missed an over or more gets one card: the score then and now, each wicket, fifties, boundaries, the best over and the result. Built only from the stored balls, so it cannot invent a number | `recap.ts`, `components/RecapCard.tsx`, `live/matchStore.ts` |
| Extra: Larger text | A menu switch makes all text an eighth bigger. Every size is in rem, so the browser's own text-size setting works too | `styles.css`, `ui.ts` |
| Extra: Match charts | Runs race (worm) for both innings, runs per over (Manhattan) with wickets, and partnerships, in the Scorecard tab. Hover or use the arrow keys to read them; every number is also in a table. Colours checked for colour blindness | `components/MatchCharts.tsx`, `charts.ts`, `cricket/scorecard.py` |

## Run it

### Everything with Docker (closest to production)

```bash
cp .env.example .env        # set passwords, JWT_SECRET, DOMAIN, LLM_API_KEY
docker compose up -d --build
```

This starts Postgres, Redis, two API instances (`api1`, `api2`) and Caddy, which serves HTTPS for
`DOMAIN` and balances between the instances. Open `https://DOMAIN`.

### For development

Needs Python 3.12+, Node 22, Postgres 16 and (optionally) Redis.

```bash
createdb krikbuzz
cd backend && pip install -r requirements-dev.txt
uvicorn app.main:app --port 8000 --ws-per-message-deflate false   # API + simulator
cd ../frontend && npm install && npm run dev                      # web app on :5173, proxies /api and /ws
```

Without `REDIS_URL` a single instance passes messages to itself. Without `LLM_API_KEY` everything
works, with template commentary and rule-based Ask routing.

### On Windows (PowerShell)

Needs Python 3.12 to 3.14, Node 20 or newer, and PostgreSQL 16 from
https://www.postgresql.org/download/windows/ (remember the password you give the `postgres` user).

```powershell
cd frontend
npm install
npm run build                     # the server serves this build
cd ..\backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
$env:PGPASSWORD = 'YOUR_POSTGRES_PASSWORD'      # single quotes, so PowerShell leaves $ and ` alone
$env:DATABASE_URL = 'postgresql://postgres@localhost:5432/postgres'
.venv\Scripts\python -m uvicorn app.main:app --port 8000 --ws-per-message-deflate false
```

Open http://localhost:8000. The match starts by itself. The password goes in `PGPASSWORD` rather than
in the URL, so characters like `@`, `#` and `%` need no encoding.

### The live demo: one container on Render's free plan

The free plan gives one container with a tenth of a CPU core and 512 MB, no disk, and no free
database that lasts until 31 January. So [`deploy/one-box`](deploy/one-box) packs everything into
one image: Postgres (inside the container, on a Unix socket) and one app server on `$PORT`. Render
provides HTTPS. To set it up:

1. On render.com, sign in with GitHub, choose **New > Blueprint** and pick this repo (or paste its
   public URL). It reads [`render.yaml`](render.yaml): Docker, free plan, Singapore, health check on
   `/api/health`, and a generated `JWT_SECRET`. A repo added by its public URL is not redeployed on
   push: use **Manual Deploy** after a change.
2. Optional: add `LLM_API_KEY` (a free Gemini key) in the service's Environment tab for AI
   commentary and moderation. Without it, everything works with templates and rules.
3. A free service sleeps after 15 minutes without visitors and wakes up with a new, empty match
   (the first visitor waits about a minute, and may see "502 Bad Gateway" meanwhile). So the app
   visits its own public address every 5 minutes (`KEEP_AWAKE_URL`, which `start.sh` takes from
   Render's `RENDER_EXTERNAL_URL`). [`keep-awake.yml`](.github/workflows/keep-awake.yml) does the
   same from GitHub as a backup, though GitHub's schedule can run hours late.
4. Put the service's address in the two workflows (or in a repository variable `LIVE_URL`).
   [`live-check.yml`](.github/workflows/live-check.yml) runs the contract tests and a 50-viewer load
   test against it every 6 hours.

What the free plan costs in behaviour (measured in [docs/free-host-test.md](docs/free-host-test.md)):

- The database lives in the container, so a restart or a new deploy starts a fresh match and
  forgets sign-ups and the leaderboard. The test logins are created again at start.
- It keeps the last 40 loops of the match (`KEEP_RUNS`), so the always-live match cannot fill the
  container.
- Passwords are hashed in one low-priority thread (`HASH_THREADS=1`). Live balls never wait for
  bcrypt; instead a rush of sign-ups queues for a few seconds each.
- `APP_SERVERS=2` runs two app servers with Redis and Caddy in the same image, for a host with more
  than a tenth of a core.
- The free plan includes 750 instance hours and 5 GB of traffic a month per workspace. One service
  kept awake uses 744 hours in January, so it has a workspace of its own. A live check uses about
  1 MB, a fan watching for an hour about 1.5 MB.

### On your own server (for example Oracle Cloud Always Free)

1. Create an Ubuntu VM, open ports 80 and 443 in the security list and in the VM firewall.
2. Install Docker, clone this repo, `cp .env.example .env` and fill it in.
3. Set `DOMAIN` to a name that points at the VM. Without your own domain,
   `<ip-with-dashes>.sslip.io` (for example `129-146-10-20.sslip.io`) points at your IP, and Caddy
   gets a certificate for it.
4. `docker compose up -d --build`, then open `https://DOMAIN/status`.
5. Everything restarts by itself after a reboot (`restart: unless-stopped`), and logs are capped
   at 30 MB per service so the disk cannot fill before the deadline.

The image also runs on any container host (Render, Railway, Fly) with an outside Postgres:
set `DATABASE_URL`, and `REDIS_URL` if you run more than one instance.

## Tests

| What | Command | Count |
| --- | --- | --- |
| Rules, simulator, scorecard, partnerships, AI guards, moderation, web files, Web Push, scorecard cache | `cd backend && pytest tests/unit` | 696 |
| Contract tests: a real server on a fresh database, and a fake push service for wicket alerts | `cd backend && pytest tests/contract` | 22 |
| Same contract tests against the live site | `BASE_URL=https://... ADMIN_EMAIL=... ADMIN_PASSWORD=... pytest tests/contract` | 20 (the pruning and push delivery tests need this machine, so they run only locally) |
| Client ball checker, backoff, scorer's notation, chart maths, push key, batter order, catch-up card (on real engine balls) | `cd frontend && npm test` | 27 |
| Speed on a phone (Lighthouse, slow 4G, balls at the live speed) | `npx lighthouse http://localhost:8000/ --only-categories=performance` | score 98, first load 109 KB (was 90 and 205 KB; see "Small and fast on a phone" in ARCHITECTURE.md) |
| Fan-out load test | `python scripts/loadtest.py --url https://... --clients 50 --reconnect 0.2` | |
| 40 fake fans in different situations (flaky 4G, tunnels, spam, abuse, races, slow 3G, keyboard only…) | `python scripts/fake_fans.py --urls http://a,http://b --browser /path/to/chrome` | 149, see [docs/fake-fans-test.md](docs/fake-fans-test.md); 148 of 148 again on 24 Dec after the new look (one instance) |
| The same 40 fans against the free-plan container, held to 0.1 CPU and 512 MB | `python scripts/fake_fans.py --urls http://127.0.0.1:10000 --signup-spread 30 ...` | 146 of 146, see [docs/free-host-test.md](docs/free-host-test.md) |

On the live site (from GitHub Actions, 23 December): 19 contract tests passed, and 50 viewers got
every ball with no gaps, median 11 ms, slowest 218 ms.

The contract tests cover the exact endpoints of the brief, the 50-client fan-out within 1 s,
reconnect replay, prediction locking under a race, chat 429 and 422, and Ask refusals. GitHub Actions
runs them on every push (`.github/workflows/ci.yml`) and against the live site every 6 hours
(`live-check.yml`; an `ADMIN_PASSWORD` secret overrides the demo admin password).

Wicket alerts were also checked end to end in Chrome: the menu switch subscribed, a wicket was
sent encrypted to a fake push service, the service worker showed it, and the switch removed it.

## API

| Method and path | Auth | Notes |
| --- | --- | --- |
| `GET /api/health` | | `{"status": "ok"}` |
| `POST /api/auth/signup` `{email,password,name}` | | 201 `{token, user}`; 409 if the email exists |
| `POST /api/auth/login` `{email,password}` | | `{token, user}`; 401 if wrong |
| `GET /api/auth/me` | fan | |
| `GET /api/matches` | | `{"matches": [...]}`, `demo` first |
| `GET /api/matches/:id` | | match state and score |
| `GET /api/matches/:id/balls?since=<seq>&limit=` | | `{"balls": [...], "latestSeq", "hasMore", "nextSince"}`, up to 2000 per page |
| `GET /api/matches/:id/scorecard` | | batting, bowling, extras, fall of wickets, runs per over, partnerships, summaries |
| `WS /ws?matchId=<id>&since=<seq>` | | `hello`, then every ball after `since` (`"type": "ball"`, increasing `seq`), then live |
| `POST /api/matches/:id/predictions` `{innings, over, bucket}` | fan | 201; 409 already predicted; 423 over started; 400 bad bucket |
| `GET /api/matches/:id/predictions/me` | fan | |
| `GET /api/matches/:id/leaderboard` | optional | top 100 plus your own row |
| `POST /api/matches/:id/chat` `{text}` | fan | 201; 422 blocked by moderation; 429 with `Retry-After` |
| `GET /api/matches/:id/chat` | | last 50 messages |
| `POST /api/matches/:id/ask` `{question}` | fan | `{"answer": "...", "asOf", "intent", "refused"}` |
| `POST /api/matches/:id/simulate` `{balls}` | admin | bowls the next 1 to 36 balls now; 401 / 403 otherwise |
| `GET /api/status` | | instances, leader, last ball age, AI calls today, wicket alerts sent |
| `GET /api/push/key` | | the server's public VAPID key, for the browser to subscribe with |
| `POST /api/push/subscribe` `{matchId, subscription}` | fan | 201; 400 if the address is not a browser push service or the keys are wrong |
| `DELETE /api/push/subscribe` `{endpoint}` | fan | 204; alerts off on that device |

Other WebSocket messages: `commentary` (a late AI line for a ball), `chat`, `over` (an over was
scored), `innings_end`, `innings_start`, `match_start`, `summary`, `gap`, `ping`.

### Decisions where the brief is open

- **Over numbers.** `over` is 0-based in balls and predictions alike: ball `14.3` has `over: 14`,
  which is the 15th over. The app shows it as "Over 15".
- **Which overs can be predicted.** Any over that has not started, including second-innings overs
  during the first innings. The app offers the next one.
- **Innings ending mid-over.** That over is scored on its runs so far; overs never bowled become void.
- **Wides and no-balls** are not legal balls. They carry the number of the next legal ball (`14.3`
  then `14.3`), as printed commentary does.
- **Replay limit.** REST pages through every ball. The WebSocket replays up to 2,000 missed balls;
  further behind, it sends `{"type": "gap"}` and the app reloads the scorecard.
- **Leaderboard** is per match and is not reset when the match loops (the free demo keeps the last 40 loops).
- **`/simulate`** releases the next balls immediately (skipping breaks). It cannot choose results.
  The `manual` match moves only on `/simulate`, which makes tests and demos predictable.
- **422** is used only for moderation; any other bad input gets 400.
- **Chat rate limit** counts every attempt, blocked ones included.

## AI usage log

The AI features use an OpenAI-compatible API (Gemini by default). How AI was used to **build** the project:

| Date | Tool | Used for | What I checked or changed |
| --- | --- | --- | --- |
| 21 Dec | Claude | Reading the brief, planning the approach, design plan and phone mockups | Chose the stack and the decisions above |
| 22 Dec | Claude | Writing the backend, frontend, tests, Docker files and these docs | *(write what you reviewed, changed and why)* |
| 22 Dec | Claude | Load testing; found that WebSocket compression cost about 250 KB per connection | Turned compression off |
| 22 Dec | Claude | Testing with 40 fake fans in different situations | Fixed what it found: reconnect attempts while offline, late focus in the sign-in dialog, no limit on password guessing, spaced-out abuse in chat, uncompressed pages |
| 22 Dec | Claude | Redesigning the frontend as a broadcast-style match centre, checked with screenshots, axe-core and a browser journey test | Found and fixed: "2 sixs" in summaries, "1 sixes" in Ask, a toss question answered with the score, fall of wickets written 16.0 instead of 15.6 |
| 23 Dec | Claude | Free hosting: the one-container image for Render, tested held to 0.1 CPU and 512 MB with the 40 fans | Found and fixed: two app servers used 743 MB; bcrypt during a sign-up rush delayed live balls by up to 5 s (now a low-priority thread); a fan leaving before the first message logged a server error; every file was gzipped again on every request |
| 23 Dec | Claude | The live link showed "502 Bad Gateway" | GitHub's scheduled visits never ran, so Render put the demo to sleep and the first visitor waited while it woke. Now the app visits itself every 5 minutes, and the empty database is made when the image is built, so a restart is ready in about half the time |
| 23 Dec | Claude | Wicket alerts by Web Push, and the match charts | Checked with unit and contract tests (a fake push service decrypts what the server sends), end to end in Chrome, axe-core (0 problems), and the dataviz colour validator. Team colours failed as chart colours (Rhinos grey, Comets teal too close), so charts use three tested hues |
| 24 Dec | Claude | A new look ("Night match": navy, cyan, white cards, less text) and a lighter first load | Measured before and after with Lighthouse (score 90 to 98, first load 205 KB to 109 KB), axe-core (0 problems) and the 40 fake fans (148 of 148). Found and fixed: the batter rows swapped at every single, the page jumped when a match ended, the scorecard cache grew by one card per match, and the leaderboard said "Match 12" while it adds up every replay |
| 24 Dec | Claude | The "While you were away" card and Larger text, from research into what fans dislike in score apps | Tested on real engine balls (a fixture made by `scripts/make_recap_fixture.py`), then in Chrome: a 7-second network drop, closing and reopening the app, and a plain reload (no card). Caught while writing it: start-up saves the match, so the last ball seen must be read before that. Found in testing and fixed: a wicket line that wrapped under its badge, and the chart code being pulled into the first load. On the live link: 50 of 50 viewers got every ball, median 12 ms |
| | | | |

Add a row whenever you use AI. The walkthrough will ask about this code, so read
[WALKTHROUGH.md](WALKTHROUGH.md) and every file it lists until you can explain each line.

## Known limits and next steps

- Wicket alerts on the free demo are forgotten when Render restarts it; the app subscribes again the next time the fan opens it signed in.
- At very large scale: a dedicated fan-out gateway and a Redis leaderboard (ARCHITECTURE.md, "What breaks first").
- Languages: all text is in English; the next step is Kannada and Hindi.
- Chat rules catch plain, spaced-out and digit-swapped abuse; subtler cases ("i d i o t umpire") need the AI check, so set an AI key in production.
- The free live demo runs one app server and forgets everything when Render restarts it. The two-instance setup with Redis is
  tested with `docker compose`; on a paid instance, set `APP_SERVERS=2` or use the Compose stack with a real database.
