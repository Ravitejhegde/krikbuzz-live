"""Contract tests: the endpoints and messages the brief requires, end to end."""

from __future__ import annotations

import asyncio
import json
import time
import uuid

import pytest
import websockets

from app.cricket.engine import overs_label, run_rate
from .conftest import INTERVAL, admin_token, bearer, new_fan, recv_until


# ---- health and auth ----------------------------------------------------------------
async def test_health(client):
    r = await client.get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_signup_login_and_roles(client):
    email = f"Role-{uuid.uuid4().hex[:8]}@Test.krikbuzz"
    r = await client.post("/api/auth/signup",
                          json={"email": email, "password": "secret-pass-1", "name": "Ravi", "role": "admin"})
    assert r.status_code == 201
    body = r.json()
    assert body["token"] and body["user"]["role"] == "fan", "signup must ignore a role sent by the client"
    assert body["user"]["email"] == email.lower()

    again = await client.post("/api/auth/signup", json={"email": email, "password": "another-pass", "name": "X"})
    assert again.status_code == 409

    ok = await client.post("/api/auth/login", json={"email": email.upper(), "password": "secret-pass-1"})
    assert ok.status_code == 200 and ok.json()["user"]["name"] == "Ravi"
    bad = await client.post("/api/auth/login", json={"email": email, "password": "wrong-pass-1"})
    assert bad.status_code == 401

    me = await client.get("/api/auth/me", headers=bearer(ok.json()["token"]))
    assert me.status_code == 200 and me.json()["user"]["email"] == email.lower()
    assert (await client.get("/api/auth/me", headers=bearer("not-a-token"))).status_code == 401


async def test_password_guessing_is_slowed_down(client):
    """After 5 wrong passwords in 10 minutes, even the right one waits (429), so guessing stops."""
    import uuid
    email = f"guess.{uuid.uuid4().hex[:8]}@example.com"
    assert (await client.post("/api/auth/signup", json={"email": email, "password": "right-pass-1", "name": "G"})).status_code == 201
    codes = [(await client.post("/api/auth/login", json={"email": email, "password": f"wrong-{i}-pass"})).status_code
             for i in range(5)]
    assert codes == [401] * 5
    blocked = await client.post("/api/auth/login", json={"email": email, "password": "right-pass-1"})
    assert blocked.status_code == 429 and blocked.json()["code"] == "too_many_attempts"
    assert 1 <= int(blocked.headers["Retry-After"]) <= 600
    # Other accounts are not affected.
    assert (await client.post("/api/auth/login", json={"email": email + ".x", "password": "nope-nope"})).status_code == 401


async def test_signup_validation(client):
    r = await client.post("/api/auth/signup", json={"email": "nope", "password": "secret-pass-1", "name": "A"})
    assert r.status_code == 400
    r = await client.post("/api/auth/signup", json={"email": "a@b.co", "password": "short", "name": "A"})
    assert r.status_code == 400
    r = await client.post("/api/auth/signup", json={"email": "a@b.co"})
    assert r.status_code == 400


# ---- matches and balls --------------------------------------------------------------
async def test_matches_list_has_demo_first(client):
    r = await client.get("/api/matches")
    ids = [m["id"] for m in r.json()["matches"]]
    assert ids[0] == "demo"


async def test_balls_since_are_ordered_and_complete(client):
    latest = (await client.get("/api/matches/demo/balls", params={"since": 0, "limit": 1})).json()["latestSeq"]
    await asyncio.sleep(INTERVAL * 3)
    since = max(latest - 5, 0)
    r = await client.get("/api/matches/demo/balls", params={"since": since})
    balls = r.json()["balls"]
    seqs = [b["seq"] for b in balls]
    assert seqs, "the demo match must keep bowling"
    assert seqs == list(range(since + 1, since + 1 + len(seqs))), "every ball after since, no gaps"
    assert all(b["type"] == "ball" for b in balls)
    assert (await client.get("/api/matches/nope/balls")).status_code == 404


async def test_scoreboard_matches_the_balls(client):
    m = (await client.get("/api/matches/demo")).json()["match"]
    run = m["run"]
    balls, since = [], 0
    while True:
        page = (await client.get("/api/matches/demo/balls", params={"since": since, "limit": 2000})).json()
        balls += page["balls"]
        since = page["nextSince"]
        if not page["hasMore"]:
            break
    current = [b for b in balls if b["run"] == balls[-1]["run"]]
    inn = [b for b in current if b["innings"] == current[-1]["innings"]]
    last = inn[-1]["score"]
    runs = sum(b["runs"]["total"] for b in inn)
    legal = sum(1 for b in inn if b["legal"])
    wickets = sum(1 for b in inn if b["wicket"])
    assert last["runs"] == runs and last["wickets"] == wickets and last["legalBalls"] == legal
    assert last["overs"] == overs_label(legal)
    assert last["runRate"] == run_rate(runs, legal)
    assert run >= 1


# ---- WebSocket ------------------------------------------------------------------------
async def test_ws_sends_live_balls_in_order(ws_url):
    async with websockets.connect(f"{ws_url}?matchId=demo") as ws:
        hello = json.loads(await ws.recv())
        assert hello["type"] == "hello"
        seqs = []
        while len(seqs) < 3:
            msg, _ = await recv_until(ws, lambda m: m["type"] == "ball", INTERVAL * 20)
            seqs.append(msg["seq"])
        assert seqs == list(range(seqs[0], seqs[0] + 3))


async def test_ws_reconnect_replays_missed_balls_before_live(ws_url):
    async with websockets.connect(f"{ws_url}?matchId=demo") as ws:
        await ws.recv()
        first, _ = await recv_until(ws, lambda m: m["type"] == "ball", INTERVAL * 20)
        last_seen = first["seq"]
    await asyncio.sleep(INTERVAL * 6)  # the fan is offline; balls keep coming
    async with websockets.connect(f"{ws_url}?matchId=demo&since={last_seen}") as ws:
        hello = json.loads(await ws.recv())
        missed = hello["latestSeq"] - last_seen
        assert missed >= 2
        got = []
        while len(got) < missed + 2:  # every missed ball, then live ones
            msg, _ = await recv_until(ws, lambda m: m["type"] == "ball", INTERVAL * 20)
            got.append(msg["seq"])
        assert got == list(range(last_seen + 1, last_seen + 1 + len(got)))


async def test_ws_unknown_match_is_refused(ws_url):
    with pytest.raises(Exception):
        async with websockets.connect(f"{ws_url}?matchId=nope") as ws:
            await asyncio.wait_for(ws.recv(), 3)


async def test_fifty_clients_get_every_ball_within_a_second(ws_url):
    n, want = 50, 4
    arrivals: dict[int, list[float]] = {}

    async def fan():
        async with websockets.connect(f"{ws_url}?matchId=demo") as ws:
            await ws.recv()
            got = 0
            while got < want:
                msg = json.loads(await asyncio.wait_for(ws.recv(), INTERVAL * 20))
                if msg["type"] == "ball":
                    arrivals.setdefault(msg["seq"], []).append(time.monotonic())
                    got += 1

    await asyncio.gather(*(fan() for _ in range(n)))
    full = [s for s, ts in arrivals.items() if len(ts) == n]
    assert len(full) >= want - 1, "every client must get the same balls"
    for seq in full:
        spread = max(arrivals[seq]) - min(arrivals[seq])
        assert spread < 1.0, f"seq {seq} reached clients {spread:.2f}s apart"


# ---- predictions --------------------------------------------------------------------
async def _manual_state(client):
    return (await client.get("/api/matches/manual")).json()["match"]["state"]


async def test_predictions_lock_score_and_leaderboard(client):
    admin = await admin_token(client)
    user, token = await new_fan(client)
    st = await _manual_state(client)
    if st["status"] != "live":  # get a live innings first
        await client.post("/api/matches/manual/simulate", json={"balls": 1}, headers=bearer(admin))
        st = await _manual_state(client)
    innings, over = st["innings"], st["lastOver"] + 1
    if over >= st["maxOvers"] - 1:
        pytest.skip("manual match is at the end of an innings")

    body = {"innings": innings, "over": over, "bucket": "6-10"}
    assert (await client.post("/api/matches/manual/predictions", json=body)).status_code == 401
    bad = await client.post("/api/matches/manual/predictions", json={**body, "bucket": "7"}, headers=bearer(token))
    assert bad.status_code == 400
    r = await client.post("/api/matches/manual/predictions", json=body, headers=bearer(token))
    assert r.status_code == 201, r.text
    dup = await client.post("/api/matches/manual/predictions", json={**body, "bucket": "0-5"}, headers=bearer(token))
    assert dup.status_code == 409

    # Bowl until that over is finished.
    for _ in range(20):
        mine = (await client.get("/api/matches/manual/predictions/me", headers=bearer(token))).json()
        p = next(x for x in mine["predictions"] if x["over"] == over and x["innings"] == innings)
        if p["status"] != "open":
            break
        await client.post("/api/matches/manual/simulate", json={"balls": 3}, headers=bearer(admin))
    assert p["status"] in ("scored", "void")
    if p["status"] == "scored":
        runs = p["runsInOver"]
        expected = 10 if 6 <= runs <= 10 else 3
        assert p["points"] == expected

        board = (await client.get("/api/matches/manual/leaderboard", headers=bearer(token))).json()
        assert board["me"]["points"] == expected
        assert any(e["userId"] == user["id"] for e in board["leaderboard"])

    # That over has started (and ended), so it is locked now.
    late = await client.post("/api/matches/manual/predictions", headers=bearer(token),
                             json={"innings": innings, "over": over, "bucket": "11+"})
    assert late.status_code in (409, 423)
    _, token2 = await new_fan(client)
    locked = await client.post("/api/matches/manual/predictions", headers=bearer(token2),
                               json={"innings": innings, "over": over, "bucket": "11+"})
    assert locked.status_code == 423


async def _bowl_to_over_end(client, admin) -> dict:
    """Bowl single balls on the manual match until an over has just ended."""
    for _ in range(8):
        latest = (await client.get("/api/matches/manual/balls", params={"since": 0, "limit": 1})).json()["latestSeq"]
        last = (await client.get("/api/matches/manual/balls", params={"since": latest - 1})).json()["balls"]
        st = await _manual_state(client)
        if st["status"] == "live" and (not last or last[-1]["overEnded"] or st["lastOver"] == -1):
            return st
        await client.post("/api/matches/manual/simulate", json={"balls": 1}, headers=bearer(admin))
    return await _manual_state(client)


async def test_prediction_and_first_ball_race(client):
    """Fans predict while the first ball of their over is bowled. Each one is
    either accepted (and later scored) or locked: never lost, never both."""
    admin = await admin_token(client)
    st = await _bowl_to_over_end(client, admin)
    if st["status"] != "live" or st["lastOver"] + 1 >= st["maxOvers"]:
        pytest.skip("manual match is between innings")
    innings, over = st["innings"], st["lastOver"] + 1
    fans = [await new_fan(client) for _ in range(12)]

    async def predict(token):
        r = await client.post("/api/matches/manual/predictions", headers=bearer(token),
                              json={"innings": innings, "over": over, "bucket": "0-5"})
        return r.status_code

    results = await asyncio.gather(
        *(predict(t) for _, t in fans[:6]),
        client.post("/api/matches/manual/simulate", json={"balls": 1}, headers=bearer(admin)),
        *(predict(t) for _, t in fans[6:]),
    )
    codes = [c for c in results if isinstance(c, int)]
    assert set(codes) <= {201, 423} and len(codes) == 12
    assert codes[0] == 201, "a prediction sent well before the ball must be accepted"

    await client.post("/api/matches/manual/simulate", json={"balls": 8}, headers=bearer(admin))
    for (_, token), code in zip(fans, codes):
        mine = (await client.get("/api/matches/manual/predictions/me", headers=bearer(token))).json()
        stored = [p for p in mine["predictions"] if p["innings"] == innings and p["over"] == over]
        assert len(stored) == (1 if code == 201 else 0)
        if stored:
            assert stored[0]["status"] in ("scored", "void")


# ---- admin -----------------------------------------------------------------------------
async def test_simulate_is_admin_only(client):
    assert (await client.post("/api/matches/manual/simulate", json={"balls": 1})).status_code == 401
    _, fan = await new_fan(client)
    assert (await client.post("/api/matches/manual/simulate", json={"balls": 1}, headers=bearer(fan))).status_code == 403
    admin = await admin_token(client)
    before = (await client.get("/api/matches/manual")).json()["match"]["lastSeq"]
    r = await client.post("/api/matches/manual/simulate", json={"balls": 2}, headers=bearer(admin))
    assert r.status_code == 200, r.text
    assert r.json()["seqs"] == [before + 1, before + 2]


# ---- chat (on the practice match, so test runs never spam the live demo chat) ---------
async def test_chat_is_realtime(client, ws_url):
    _, token = await new_fan(client)
    async with websockets.connect(f"{ws_url}?matchId=manual") as ws:
        await ws.recv()
        text = f"what a shot {uuid.uuid4().hex[:6]}"
        r = await client.post("/api/matches/manual/chat", json={"text": text}, headers=bearer(token))
        assert r.status_code == 201, r.text
        msg, _ = await recv_until(ws, lambda m: m.get("type") == "chat" and m["text"] == text, 5)
        assert msg["name"] == "Test Fan" and msg["atSeq"] >= 0
    history = (await client.get("/api/matches/manual/chat")).json()["messages"]
    assert any(m["text"] == text for m in history)


async def test_chat_rate_limit(client):
    _, token = await new_fan(client)
    codes = []
    for i in range(6):
        r = await client.post("/api/matches/manual/chat", json={"text": f"msg {i}"}, headers=bearer(token))
        codes.append(r.status_code)
    assert codes[:5] == [201] * 5
    assert codes[5] == 429 and int(r.headers["Retry-After"]) >= 1


async def test_chat_blocks_abuse_with_422(client):
    _, token = await new_fan(client)
    r = await client.post("/api/matches/manual/chat", json={"text": "you are an idiot"}, headers=bearer(token))
    assert r.status_code == 422 and r.json()["code"] == "blocked"
    r = await client.post("/api/matches/manual/chat", json={"text": "f*ck this team"}, headers=bearer(token))
    assert r.status_code == 422
    ok = await client.post("/api/matches/manual/chat", json={"text": "terrible shot, but what a game"},
                           headers=bearer(token))
    assert ok.status_code == 201
    assert (await client.post("/api/matches/manual/chat", json={"text": ""}, headers=bearer(token))).status_code == 400
    assert (await client.post("/api/matches/manual/chat", json={"text": "hi"})).status_code == 401


# ---- ask the match ------------------------------------------------------------------
async def test_ask_answers_from_the_data(client):
    _, token = await new_fan(client)
    card = (await client.get("/api/matches/demo/scorecard")).json()
    rows = sorted((r for c in card["innings"] for r in c["batting"]), key=lambda r: (-r["runs"], r["balls"]))
    r = await client.post("/api/matches/demo/ask", json={"question": "Who is the top scorer?"}, headers=bearer(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["answer"] and body["intent"] == "top_batters"
    if rows and rows[0]["runs"] > 0:
        # Balls may have been bowled in between, so the top scorer's runs can only have grown.
        assert any(x["name"] in body["answer"] for x in rows[:3])


async def test_ask_refuses_what_the_data_cannot_answer(client):
    _, token = await new_fan(client)
    for q in ("What did the captain eat for breakfast?", "Who will win the IPL this year?"):
        body = (await client.post("/api/matches/demo/ask", json={"question": q}, headers=bearer(token))).json()
        assert body["refused"] is True and "data" in body["answer"]
    assert (await client.post("/api/matches/demo/ask", json={"question": "score?"})).status_code == 401


async def test_old_matches_are_pruned_when_keep_runs_is_set(base_url):
    """KEEP_RUNS keeps the last N matches; older balls, predictions and summaries go."""
    import os

    import asyncpg
    from app.db import prune_old_runs
    if os.getenv("BASE_URL"):
        pytest.skip("needs direct access to the test database, not a live site")
    dsn = os.getenv("TEST_DATABASE_URL", "postgresql://postgres@localhost:5432/krikbuzz_test")
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=2)
    try:
        async with pool.acquire() as con:
            await con.execute("insert into matches (id, title, mode) values ('prune_test', 'Prune test', 'manual') "
                              "on conflict (id) do nothing")
            for run in range(1, 6):
                await con.execute("insert into balls (match_id, seq, run, innings, over_no, legal, data) "
                                  "values ('prune_test', $1, $2, 1, 0, true, '{}'::jsonb)", run, run)
        assert await prune_old_runs(pool, "prune_test", 5, 0) == 0          # 0 keeps everything
        assert await prune_old_runs(pool, "prune_test", 5, 2) == 3          # runs 1-3 go
        left = await pool.fetch("select run from balls where match_id = 'prune_test' order by run")
        assert [r["run"] for r in left] == [4, 5]
    finally:
        async with pool.acquire() as con:
            await con.execute("delete from balls where match_id = 'prune_test'")
            await con.execute("delete from matches where id = 'prune_test'")
        await pool.close()
