# Walkthrough guide

Notes for the 20-minute AI walkthrough. Read the code in the order below, then practise saying each
answer out loud in your own words, pointing at the file.

## Read the code in this order (about 3 hours)

1. `backend/app/cricket/engine.py`: what one ball does to the score. Then run `pytest tests/unit/test_engine.py`.
2. `backend/app/cricket/simulator.py` and `scorecard.py`.
3. `backend/app/worker.py`: `bowl_one()` is the most important function in the project.
4. `backend/app/hub.py`: `_send_loop()` is the answer to the reconnect question.
5. `backend/app/predictions.py`: `place()` and `score_over()`.
6. `backend/app/chat.py` and `moderation.py`.
7. `backend/app/ask.py` and `commentary.py`: the answer to the "inventing stats" question.
8. `frontend/src/live/matchStore.ts` and `ballChecker.ts`: the same story from the phone's side.
9. `backend/app/push.py`, `frontend/src/push.ts` and the `push` handler in `frontend/public/sw.js`:
   wicket alerts from the wicket to the phone.
10. `frontend/src/charts.ts` and `components/MatchCharts.tsx`: the charts, and why their colours.

## The three questions they said they will ask

### 1. How does a reconnecting fan get missed balls?

- Every ball has a seq that goes up by exactly 1, because only one worker writes balls and it takes
  the next seq inside a transaction that locks the match row (`worker.py`, `bowl_one`).
- The phone remembers the seq of the newest ball it showed and reconnects with `?since=<seq>`.
- On the server, each connection has one send loop (`hub.py`, `_send_loop`). It sends every ball
  after `last_sent`, oldest first, then sleeps until a new ball arrives. A reconnect just starts
  `last_sent` further back. Replay and live are the same loop, so nothing can fall in between.
- Recent balls come from a memory buffer; older ones from Postgres.
- Safety nets: the hub fills its own gaps from Postgres; the phone ignores repeats and fetches any gap
  over REST; a heartbeat every 3 s lets the phone detect a dead connection after 6 s.
- Show it: `test_ws_reconnect_replays_missed_balls_before_live`, and the load test with `--reconnect 0.2`.

### 2. How do you stop the AI from inventing stats?

- **Ask the match:** the AI never writes the answer. It only chooses one intent from a fixed list
  (and a player from the match roster). The answer is a fixed sentence filled from the scorecard,
  which is computed from the stored balls. Questions outside the data get a refusal.
  Most questions are routed by plain rules and never reach the AI.
- **Commentary:** written from each ball's facts only. Every line goes through `check_line()`:
  any digit not in that ball's facts, any other player's name, or words that contradict the ball
  ("four" on a dot ball) reject the line, and a template line is used instead.
- **Summary:** highlights come from the scorecard; the AI may reword them, but a new version is kept
  only if its numbers and names are a subset of the original.
- Tested: `tests/unit/test_ai_guards.py` checks every answer for every intent and only allows
  numbers that exist in the scorecard; `test_llm_paths.py` feeds a fake AI made-up numbers and
  unknown players.

### 3. What breaks first at 100,000 fans?

Use the numbers you measured (`docs/load-test-results.md`):
- First: the CPU of sending each ball to each socket in Python. 100,000 fans means 100,000 sends per
  ball. Answer: more instances (Redis already reaches all of them), then a dedicated fan-out gateway.
- Then: reconnect storms after a network blip, which hit replay and Postgres. Jittered backoff,
  memory buffer, PgBouncer.
- Then: everyone refreshing the leaderboard after an over. Cached 2 s, random client delay; next
  step a Redis sorted set.
- Mention the finding: WebSocket compression cost about 250 KB per connection, so it is off.

## Likely follow-up questions

- *Why not Kafka?* One ordered stream, one writer, small messages: Postgres plus Redis pub/sub is
  enough, and Redis loss is covered by the gap fill.
- *What if the worker dies?* The advisory lock is released with its connection; a standby instance
  takes it within about 3 s, rebuilds the state from the stored balls and continues.
- *What if two fans predict while the over starts?* Row lock ordering: show `test_prediction_and_first_ball_race`.
- *Why 400 for bad input?* Because the brief reserves 422 for moderation.
- *Why plan the innings in advance?* One AI request per innings fits the free tier; fans still only
  see released balls.
- *How is the run rate correct?* Overs count legal balls only, and run rate uses balls / 6, not the "14.3" label.
- *How did you test it beyond unit tests?* 40 fake fans at once on two instances: flaky 4G, a
  45-second tunnel, a frozen app, a late joiner, REST polling, spam, abuse, prompt injection, a fan
  hammering the next over as it starts (696 requests after seeing the first ball, all refused),
  slow 3G, keyboard only and a 320 px phone. 149 checks pass; see docs/fake-fans-test.md.
- *What stops password guessing?* 5 wrong passwords in 10 minutes for one email from one IP gives
  429 with Retry-After, checked before bcrypt (`login` in `auth.py`). Keyed by IP so nobody can
  lock others out of an account.
- *Why does the screen look like this?* It follows how fans already read cricket: a TV score bug
  for the state of the game, and scorecard tables in cards for detail. Colour only marks events,
  teams and what is live, so a wicket stands out. See "Frontend design" in ARCHITECTURE.md.
- *How did you make it faster?* Measured first with Lighthouse on a slow phone: fonts were more than
  half of the first load. Text now uses the phone's own font and only one score font ships; secondary
  screens load on demand and are fetched in the background when the page is idle (so offline still
  works); commentary rows are memoised. Score 90 to 98, first load 205 KB to 109 KB. See "Small and
  fast on a phone" in ARCHITECTURE.md.
- *Why does code-splitting not break the offline scorecard?* After the page is idle, `warmScreens` in
  `App.tsx` imports every screen, and the service worker caches built files as they are fetched. An
  offline test opened the Scorecard tab with the network off: it loaded from the cache and showed
  the saved card.
- *How does the "While you were away" card know what I missed?* Because every ball has a number.
  A fan who reconnects is sent every missed ball in order (the replay), and the card is built from
  those same balls. A fan who closed the app has the last ball number saved on the phone, so the
  first page of balls starts there. `buildRecap` in `recap.ts` only reads stored balls: no AI.
- *Why rem instead of px?* So the phone's own text-size setting works. The Larger text switch then
  only changes one value on `<html>`.
- *Where do the batters' figures in the mini scorecard come from?* The engine adds them to every
  ball (`Innings.crease()` in `cricket/engine.py`); the client never adds anything up.
- *Where does the live link run?* One container on Render's free plan (a tenth of a CPU core,
  512 MB): Postgres inside it on a Unix socket, and one app server; Render's proxy does HTTPS
  (`deploy/one-box`, `render.yaml`). Render's free Postgres expires after 30 days, before 31
  January, so the database lives in the container and a restart begins a fresh match. The app
  visits its own public address every 5 minutes so the free plan never puts it to sleep: on the
  first day, GitHub's scheduled visits did not run for two hours, it slept, and the next visitor
  saw "502 Bad Gateway" while it woke. Two instances with Redis are tested with `docker compose`,
  and the same image runs them with `APP_SERVERS=2` on a bigger host.
- *How do wicket alerts reach a closed app?* Web Push. The browser subscribes at its own push service
  with our public VAPID key and sends us the subscription. After a wicket is stored, the ball writer
  encrypts the alert for each subscribed browser (`http_ece`, RFC 8291), signs a VAPID token
  (`py_vapid`, RFC 8292) and POSTs it to the push service, which wakes the service worker. A 404 or
  410 deletes the subscription. Show `tests/contract/test_push.py`: a fake push service decrypts it.
- *Is it safe to POST to an address a browser gives you?* Only to known push services over HTTPS
  (`allowed_endpoint` in `push.py`); otherwise anyone could aim our server at another site or at our
  own network (SSRF).
- *Why are the chart colours not the team colours?* The colour-blindness validator failed them as
  chart colours (Rhinos grey, Comets teal too close to it). Three tested hues pass in every pairing;
  each team keeps the hue of its crest, and Rhinos take the one their opponent is not using.
- *How do you know it copes with a tenth of a core?* The container was held to 0.1 CPU and 512 MB
  with Linux cgroups and the 40 fake fans ran against it: 146 of 146 checks
  (docs/free-host-test.md). That test found that bcrypt during a sign-up rush made balls up to 5 s
  late, so hashing threads now lower their own priority (`_lower_priority` in `auth.py`): sign-ups
  wait, balls do not.

## A 5-minute demo

1. Open the live link on a phone: the score shows before anything else loads.
2. Predict the next over; sign in with the demo fan from the sheet; see "Locked in".
3. Turn on airplane mode for 20 seconds, turn it off: "Catching up", then every missed ball in order.
4. Chat: send 6 messages quickly (countdown), then an abusive one (blocked, text kept).
5. Ask: "Who is the top scorer?", then "Who won the toss?" (refused: the toss is not in the data).
   Scorecard tab: the runs race and runs per over; hover, or tab to a chart and use the arrow keys.
   Menu: turn on wicket alerts, close the app, wait for a wicket.
6. Open `/status`: the instance that bowls (the leader), last ball age. The free live demo has one
   instance; `docker compose` shows two.
