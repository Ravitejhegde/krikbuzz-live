"""The ball worker: the only code that ever writes a ball.

Every instance runs a Runner, but only one of them is the leader at a time.
The leader holds a Postgres advisory lock on a dedicated connection. If that
instance dies, its connection closes, Postgres releases the lock, and another
instance takes over within a few seconds. One writer means seq numbers come
from one place and always increase by exactly 1.

For each match the leader runs a MatchLoop:
    new match -> innings 1 -> break -> innings 2 -> result -> break -> new match ...
Each step that adds a ball is one transaction: lock the match row, take the
next seq, store the ball, update the match state, score predictions if an
over ended. Only after the commit is the ball published to fans.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import random
import uuid
from dataclasses import dataclass, field

import asyncpg

from . import commentary, db, predictions, summary
from .config import settings
from .cricket.engine import Delivery, Innings
from .cricket.simulator import plan_innings
from .cricket.teams import TEAMS_BY_NAME, Team, pairing_for_run
from .llm import LLM
from .messages import ball_message, dumps, now_ms

log = logging.getLogger("krikbuzz.worker")

LEADER_LOCK = 4_242_002


def delivery_from_ball(b: dict) -> Delivery:
    """Turn a stored ball back into a Delivery, to rebuild state after a restart."""
    w = b.get("wicket") or {}
    return Delivery(bowler=b["bowler"], bat_runs=b["runs"]["bat"], extra_type=b.get("extraType"),
                    extra_runs=b["runs"]["extras"], wicket_kind=w.get("kind"), fielder=w.get("fielder"),
                    shot=b.get("shot"))


@dataclass
class Waiter:
    req: str
    remaining: int
    seqs: list[int] = field(default_factory=list)


class MatchLoop:
    def __init__(self, runner: "Runner", match_id: str, mode: str) -> None:
        self.runner = runner
        self.pool: asyncpg.Pool = runner.pool
        self.match_id = match_id
        self.mode = mode
        self.commands: asyncio.Queue[dict] = asyncio.Queue()
        self.waiters: list[Waiter] = []
        self.rng = random.Random()

        self.run = 0
        self.teams: tuple[Team, Team] | None = None
        self.batting_first: Team | None = None
        self.inn1: Innings | None = None
        self.inn2: Innings | None = None
        self.status = "live"
        self.result: str | None = None
        self.last_over = -1
        self.over_bowler: str | None = None  # bowler of an unfinished over
        self.next_at = 0.0
        self.break_until: int | None = None

        self.plan: list[Delivery] = []
        self.plan_facts: list[dict] = []
        self.plan_pos = 0
        self.plan_id = 0
        self.lines: dict[int, tuple[str, str]] = {}
        # (plan id, plan index) -> (seq, data) of balls sent before their AI line was ready
        self.waiting: dict[tuple[int, int], tuple[int, dict]] = {}
        self._bg: set[asyncio.Task] = set()

    # ---- helpers ------------------------------------------------------------------
    @property
    def innings(self) -> Innings | None:
        return self.inn2 or self.inn1

    @property
    def burst(self) -> int:
        return sum(w.remaining for w in self.waiters)

    def _team(self, name: str) -> Team:
        return TEAMS_BY_NAME[name]

    def _spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._bg.add(t)
        t.add_done_callback(self._bg.discard)

    def state(self) -> dict:
        inn = self.innings
        home, away = self.teams
        return {
            "run": self.run, "mode": self.mode, "status": self.status,
            "teams": [home.name, away.name], "battingFirst": self.batting_first.name,
            "innings": inn.number, "lastOver": self.last_over, "maxOvers": settings.overs_per_innings,
            "score": inn.score(),
            "firstInnings": self.inn1.score() if self.inn2 else None,
            "striker": inn.striker, "nonStriker": inn.non_striker, "crease": inn.crease(),
            "result": self.result, "breakUntil": self.break_until,
            "ballInterval": settings.ball_interval,
        }

    async def _save_state(self, con=None) -> None:
        q = "update matches set run = $2, status = $3, state = $4, updated_at = now() where id = $1"
        args = (self.match_id, self.run, self.status, self.state())
        await (con.execute(q, *args) if con else self.pool.execute(q, *args))

    async def _event(self, payload: dict) -> None:
        await self.runner.bus.publish({"kind": "event", "match": self.match_id, "text": dumps(payload)})

    # ---- starting and restoring ------------------------------------------------------
    async def restore(self) -> None:
        row = await self.pool.fetchrow("select run, status, state from matches where id = $1", self.match_id)
        st = row["state"] or {}
        if row["run"] == 0 or not st.get("teams"):
            await self.new_run(row["run"] + 1)
            return
        self.run = row["run"]
        self.teams = (self._team(st["teams"][0]), self._team(st["teams"][1]))
        self.batting_first = self._team(st["battingFirst"])
        self.result, self.break_until = st.get("result"), st.get("breakUntil")
        bat1 = self.batting_first
        bowl1 = self.teams[1] if bat1 is self.teams[0] else self.teams[0]
        self.inn1 = Innings(1, bat1.name, bowl1.name, list(bat1.players), settings.overs_per_innings)
        self.inn2 = None
        self.last_over, self.over_bowler = -1, None
        balls = await self.pool.fetch("select data, commentary from balls where match_id = $1 and run = $2 "
                                      "order by seq", self.match_id, self.run)
        for r in balls:
            b = r["data"]
            if b["innings"] == 2 and self.inn2 is None:
                self.inn2 = Innings(2, bowl1.name, bat1.name, list(bowl1.players), settings.overs_per_innings,
                                    target=self.inn1.runs + 1)
                self.last_over = -1
            facts = self.innings.apply(delivery_from_ball(b))
            if facts["batter"] != b["batter"]:
                log.warning("replay mismatch at seq %s", b["seq"])
            self.last_over = facts["over"]
            self.over_bowler = None if facts["overEnded"] else facts["bowler"]
        if self.inn2 is None and self.inn1.finished and st.get("innings") == 2:
            self._start_innings_two_state()  # innings 2 had started, but no ball yet
        if self.inn2 is not None:
            self.status = "finished" if self.inn2.finished else "live"
            if self.inn2.finished:
                self.result = self.result or summary.result_text(self.inn1, self.inn2)
        else:
            self.status = "innings_break" if self.inn1.finished else "live"
        self.plan, self.plan_pos = [], 0
        # Balls whose AI line was still being written when the old leader
        # stopped get a template line, so no ball is left without one.
        for r in balls:
            b = r["data"]
            if r["commentary"] is None:
                text = commentary.template_line(b)
                await self.pool.execute("update balls set commentary = $3, commentary_source = 'template' "
                                        "where match_id = $1 and seq = $2", self.match_id, b["seq"], text)
                await self.runner.bus.publish({
                    "kind": "ball_update", "match": self.match_id, "seq": b["seq"],
                    "text": dumps(ball_message(b, text, "template")),
                    "event": dumps({"type": "commentary", "seq": b["seq"], "commentary": text,
                                    "commentarySource": "template"})})
        log.info("match %s restored: run %s, %s balls, status %s", self.match_id, self.run, len(balls), self.status)

    async def new_run(self, run: int) -> None:
        home, away = pairing_for_run(run)
        self.run, self.teams = run, (home, away)
        self.batting_first = home if self.rng.random() < 0.5 else away
        bowl = away if self.batting_first is home else home
        self.inn1 = Innings(1, self.batting_first.name, bowl.name, list(self.batting_first.players),
                            settings.overs_per_innings)
        self.inn2 = None
        self.status, self.result, self.break_until = "live", None, None
        self.last_over, self.over_bowler = -1, None
        self.plan, self.plan_pos = [], 0
        async with self.pool.acquire() as con, con.transaction():
            await con.execute("select 1 from matches where id = $1 for update", self.match_id)
            # Anything still open from the old run can never be scored.
            await con.execute("update predictions set status = 'void', scored_at = now() "
                              "where match_id = $1 and run < $2 and status = 'open'", self.match_id, run)
            await self._save_state(con)
        self.next_at = asyncio.get_running_loop().time() + settings.ball_interval
        await self._event({"type": "match_start", "run": run, "teams": [home.name, away.name],
                           "battingFirst": self.batting_first.name, "state": self.state()})
        log.info("match %s: run %s, %s v %s", self.match_id, run, home.name, away.name)
        if settings.keep_runs:
            try:
                gone = await db.prune_old_runs(self.pool, self.match_id, run, settings.keep_runs)
                if gone:
                    log.info("match %s: removed %s balls from matches before the last %s",
                             self.match_id, gone, settings.keep_runs)
            except Exception:  # noqa: BLE001 - pruning must never stop the match
                log.exception("pruning old matches failed")

    def _start_innings_two_state(self) -> None:
        bowl1 = self._team(self.inn1.bowling_team)
        self.inn2 = Innings(2, bowl1.name, self.inn1.batting_team, list(bowl1.players),
                            settings.overs_per_innings, target=self.inn1.runs + 1)
        self.status, self.break_until = "live", None
        self.last_over, self.over_bowler = -1, None
        self.plan, self.plan_pos = [], 0

    async def start_innings_two(self) -> None:
        self._start_innings_two_state()
        await self._save_state()
        self.next_at = asyncio.get_running_loop().time() + settings.ball_interval
        await self._event({"type": "innings_start", "innings": 2, "target": self.inn2.target,
                           "state": self.state()})

    # ---- planning and commentary ----------------------------------------------------
    def make_plan(self) -> None:
        inn = self.innings
        bowling = self._team(inn.bowling_team)
        self.plan = plan_innings(inn, bowling, self.rng, self.over_bowler)
        sim = copy.deepcopy(inn)
        self.plan_facts = [sim.apply(d) for d in self.plan]
        self.plan_pos = 0
        self.plan_id += 1
        if self.runner.llm.enabled:
            self.lines = {}
            self._spawn(self._write_commentary(self.plan_id, self.plan_facts))
        else:
            self.lines = {i: (commentary.template_line(f), "template") for i, f in enumerate(self.plan_facts)}

    async def _write_commentary(self, plan_id: int, facts: list[dict]) -> None:
        try:
            lines = await commentary.generate(self.runner.llm, facts)
        except Exception:
            log.exception("commentary generation failed")
            lines = [(commentary.template_line(f), "template") for f in facts]
        if plan_id == self.plan_id:
            self.lines = dict(enumerate(lines))
        # Balls already sent without a line get theirs now.
        for key in sorted(k for k in self.waiting if k[0] == plan_id):
            seq, data = self.waiting.pop(key)
            await self._attach(seq, data, lines[key[1]])

    async def _attach(self, seq: int, data: dict, line: tuple[str, str]) -> None:
        """Store and send a commentary line for a ball that went out without one."""
        text, source = line
        try:
            await self.pool.execute("update balls set commentary = $3, commentary_source = $4 "
                                    "where match_id = $1 and seq = $2", self.match_id, seq, text, source)
            await self.runner.bus.publish({
                "kind": "ball_update", "match": self.match_id, "seq": seq,
                "text": dumps(ball_message(data, text, source)),
                "event": dumps({"type": "commentary", "seq": seq, "commentary": text, "commentarySource": source}),
            })
        except Exception:
            log.exception("could not attach late commentary to seq %s", seq)

    async def _write_summary(self, run: int, innings: int, result: str | None) -> None:
        try:
            rows = await self.pool.fetch("select data from balls where match_id = $1 and run = $2 order by seq",
                                         self.match_id, run)
            data, source = await summary.innings_summary(self.runner.llm, [r["data"] for r in rows], innings, result)
            await self.pool.execute(
                "insert into innings_summaries (match_id, run, innings, summary, source) values ($1, $2, $3, $4, $5) "
                "on conflict (match_id, run, innings) do update set summary = excluded.summary, source = excluded.source",
                self.match_id, run, innings, data, source)
            await self._event({"type": "summary", "run": run, "innings": innings, "source": source, **data})
        except Exception:
            log.exception("innings summary failed")

    # ---- bowling ------------------------------------------------------------------------
    async def bowl_one(self) -> int:
        idx = self.plan_pos
        d = self.plan[idx]
        self.plan_pos += 1
        inn = self.innings
        facts = inn.apply(d)
        self.last_over = facts["over"]
        self.over_bowler = None if facts["overEnded"] else d.bowler
        if facts["inningsComplete"]:
            if inn.number == 1:
                self.status = "innings_break"
                self.break_until = now_ms() + int(settings.innings_break * 1000)
            else:
                self.status = "finished"
                self.result = summary.result_text(self.inn1, self.inn2)
                self.break_until = now_ms() + int(settings.match_break * 1000)

        data = {"type": "ball", "matchId": self.match_id, "seq": 0, "run": self.run, "ts": now_ms(), **facts}
        if self.status == "finished":
            data["result"] = self.result
        line = self.lines.get(idx)
        over_event = None
        async with self.pool.acquire() as con, con.transaction():
            seq = await con.fetchval("select last_seq + 1 from matches where id = $1 for update", self.match_id)
            data["seq"] = seq
            await con.execute(
                """insert into balls (match_id, seq, run, innings, over_no, legal, data, commentary, commentary_source)
                   values ($1, $2, $3, $4, $5, $6, $7, $8, $9)""",
                self.match_id, seq, self.run, facts["innings"], facts["over"], facts["legal"], data,
                line[0] if line else None, line[1] if line else None)
            await con.execute("update matches set last_seq = $2 where id = $1", self.match_id, seq)
            await self._save_state(con)
            if facts["overEnded"]:
                over_event = await predictions.score_over(con, self.match_id, self.run, facts["innings"],
                                                          facts["over"], facts["overRuns"])
            if facts["inningsComplete"]:
                await predictions.void_unplayed(con, self.match_id, self.run, facts["innings"], facts["over"])

        # Published only after the commit: fans never see a ball that is not stored.
        msg = ball_message(data, *(line or (None, None)))
        await self.runner.bus.publish({"kind": "ball", "match": self.match_id, "seq": seq, "text": dumps(msg)})
        if line is None:
            if idx in self.lines:  # the AI finished while this ball was being stored
                await self._attach(seq, data, self.lines[idx])
            else:
                self.waiting[(self.plan_id, idx)] = (seq, data)
        if facts.get("wicket") and self.runner.pusher:
            # Alerts go out in the background: the next ball never waits for them.
            self._spawn(self.runner.pusher.wicket(self.match_id, data))
        if over_event:
            await self._event({**over_event, "seq": seq})
        if facts["inningsComplete"]:
            await self._event({"type": "innings_end", "innings": inn.number, "seq": seq, "score": inn.score(),
                               "result": self.result, "state": self.state()})
            self._spawn(self._write_summary(self.run, inn.number, self.result))
        return seq

    # ---- waiting: the clock, or an admin's /simulate ------------------------------------
    def _take(self, cmd: dict) -> None:
        self.waiters.append(Waiter(cmd["req"], max(1, min(int(cmd.get("count", 1)), 120))))

    async def _wait(self, seconds: float | None) -> bool:
        """Sleep, but wake early for a command. True if a command arrived."""
        if self.burst:
            return True
        try:
            if seconds is None:
                cmd = await self.commands.get()
            elif seconds <= 0:
                return False
            else:
                cmd = await asyncio.wait_for(self.commands.get(), seconds)
        except asyncio.TimeoutError:
            return False
        self._take(cmd)
        return True

    async def _credit(self, seq: int) -> None:
        if not self.waiters:
            return
        w = self.waiters[0]
        w.seqs.append(seq)
        w.remaining -= 1
        if w.remaining == 0:
            self.waiters.pop(0)
            await self.runner.bus.publish({"kind": "ack", "req": w.req, "seqs": w.seqs, "match": self.match_id})

    async def run_loop(self) -> None:
        await self.restore()
        loop = asyncio.get_running_loop()
        manual = self.mode == "manual"
        while True:
            try:
                if self.status == "finished":
                    await self._wait(None if manual else settings.match_break)
                    await self.new_run(self.run + 1)
                    continue
                if self.status == "innings_break":
                    await self._wait(None if manual else settings.innings_break)
                    await self.start_innings_two()
                    continue
                if self.plan_pos >= len(self.plan):
                    self.make_plan()
                await self._wait(None if manual else self.next_at - loop.time())
                seq = await self.bowl_one()
                self.next_at = loop.time() + settings.ball_interval
                await self._credit(seq)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("match %s loop failed; restoring from the database", self.match_id)
                await asyncio.sleep(2)
                await self.restore()


class Runner:
    def __init__(self, pool: asyncpg.Pool, bus, llm: LLM, pusher=None) -> None:
        self.pool, self.bus, self.llm = pool, bus, llm
        self.pusher = pusher  # sends wicket alerts (push.Pusher); only the ball writer uses it
        self.is_leader = False
        self.loops: dict[str, MatchLoop] = {}
        self._acks: dict[str, asyncio.Future] = {}

    async def run_forever(self) -> None:
        while True:
            conn = None
            tasks: list[asyncio.Task] = []
            try:
                conn = await asyncpg.connect(settings.database_url)
                if not await conn.fetchval("select pg_try_advisory_lock($1)", LEADER_LOCK):
                    await conn.close()
                    await asyncio.sleep(3)
                    continue
                self.is_leader = True
                log.info("this instance (%s) is now the ball worker", settings.instance_id)
                matches = await self.pool.fetch("select id, mode from matches order by id")
                self.loops = {m["id"]: MatchLoop(self, m["id"], m["mode"]) for m in matches}
                tasks = [asyncio.create_task(lp.run_loop(), name=f"match-{mid}") for mid, lp in self.loops.items()]
                while True:
                    await asyncio.sleep(3)
                    await conn.fetchval("select 1")  # still holding the lock?
                    for t in tasks:
                        if t.done():
                            raise RuntimeError(f"{t.get_name()} stopped: {t.exception()!r}")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("ball worker stopped (%s); retrying", exc)
                await asyncio.sleep(2)
            finally:
                self.is_leader = False
                for t in tasks:
                    t.cancel()
                self.loops = {}
                if conn is not None and not conn.is_closed():
                    await conn.close()

    async def on_bus(self, msg: dict) -> None:
        kind = msg.get("kind")
        if kind == "cmd" and self.is_leader:
            loop = self.loops.get(msg.get("match"))
            if loop:
                loop.commands.put_nowait(msg)
        elif kind == "ack":
            fut = self._acks.pop(msg.get("req"), None)
            if fut and not fut.done():
                fut.set_result(msg)

    async def simulate(self, match_id: str, count: int, timeout: float = 20) -> list[int] | None:
        """Ask the leader, wherever it runs, to bowl `count` balls now."""
        req = uuid.uuid4().hex
        fut = asyncio.get_running_loop().create_future()
        self._acks[req] = fut
        await self.bus.publish({"kind": "cmd", "cmd": "simulate", "match": match_id, "count": count, "req": req})
        try:
            return (await asyncio.wait_for(fut, timeout))["seqs"]
        except asyncio.TimeoutError:
            self._acks.pop(req, None)
            return None
