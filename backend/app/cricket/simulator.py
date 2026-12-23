"""Decides what happens on each ball.

`plan_innings()` works out every remaining ball of an innings in one go, on a
copy of the innings. The worker then releases those balls one at a time, and
applies each one to the real innings. Planning ahead lets the AI write the
commentary for a whole innings in one request, which keeps us inside the free
LLM quota (see ARCHITECTURE.md, "AI commentary").

Fans cannot see the plan: only released balls are stored or sent.
"""

from __future__ import annotations

import copy
import random

from .engine import BALLS_PER_OVER, Delivery, Innings
from .teams import Team

# Chance of each result on a legal ball, by stage of the innings.
# Keys: runs off the bat, or "W" for a wicket.
WEIGHTS = {
    "powerplay": {0: 0.38, 1: 0.30, 2: 0.07, 3: 0.01, 4: 0.16, 6: 0.04, "W": 0.04},
    "middle": {0: 0.32, 1: 0.42, 2: 0.10, 3: 0.01, 4: 0.09, 6: 0.035, "W": 0.035},
    "death": {0: 0.27, 1: 0.32, 2: 0.10, 3: 0.01, 4: 0.13, 6: 0.10, "W": 0.07},
}

SHOTS = {
    0: ["defended", "beaten outside off", "left alone", "straight to cover", "blocked back to the bowler"],
    1: ["pushed to mid-on", "nudged to fine leg", "dropped and run", "worked to midwicket", "dabbed to third man"],
    2: ["driven into the gap at long-off", "flicked past square leg", "pulled to deep midwicket"],
    3: ["driven to the deep", "pushed into the outfield"],
    4: ["cover drive", "pull shot", "square cut", "flick off the pads", "straight drive", "thick edge past slip", "sweep"],
    6: ["slog over midwicket", "lofted drive over long-on", "pull over square leg", "straight hit", "reverse sweep"],
}
WICKET_KINDS = [("caught", 0.55), ("bowled", 0.20), ("lbw", 0.13), ("run out", 0.07), ("stumped", 0.05)]


def _phase(over: int, max_overs: int) -> str:
    if over < max_overs * 0.3:
        return "powerplay"
    if over >= max_overs * 0.75:
        return "death"
    return "middle"


def _weights(inn: Innings) -> dict:
    w = dict(WEIGHTS[_phase(inn.current_over, inn.max_overs)])
    if inn.target is not None and inn.balls_left > 0:
        need_rate = (inn.target - inn.runs) * BALLS_PER_OVER / inn.balls_left
        if need_rate > 10:  # chasing hard: more boundaries, more wickets
            w[1] -= 0.06
            w[4] += 0.02
            w[6] += 0.02
            w["W"] += 0.02
        elif need_rate < 6:  # cruising: rotate the strike, take fewer risks
            w[1] += 0.04
            w[6] -= 0.015
            w["W"] -= 0.015
    if inn.wickets >= 7:  # tail-enders
        w[0] += 0.04
        w[6] -= 0.02
        w[4] -= 0.02
    return w


def _pick(rng: random.Random, weights: dict):
    keys = list(weights)
    return rng.choices(keys, weights=[max(weights[k], 0.001) for k in keys])[0]


def choose_bowler(inn: Innings, bowling: Team, rng: random.Random) -> str:
    """A bowler who did not bowl the last over and has overs left."""
    limit = max(inn.max_overs // 5, 1)
    options = [b for b in bowling.bowlers if b != inn.last_bowler and inn.bowler_overs_done(b) < limit]
    if not options:
        options = [b for b in bowling.bowlers if b != inn.last_bowler] or list(bowling.bowlers)
    # Bowlers with more overs left are more likely to be picked.
    weights = [limit - inn.bowler_overs_done(b) + 0.5 for b in options]
    return rng.choices(options, weights=weights)[0]


def next_delivery(inn: Innings, bowler: str, bowling: Team, rng: random.Random) -> Delivery:
    r = rng.random()
    if r < 0.03:
        extra = 1 + rng.choice([0, 0, 0, 0, 0, 0, 1, 4])
        return Delivery(bowler, extra_type="wide", extra_runs=extra, shot="sprayed down the leg side")
    if r < 0.036:
        bat = rng.choice([0, 0, 1, 1, 2, 4, 6])
        return Delivery(bowler, bat_runs=bat, extra_type="noball", extra_runs=1, shot="overstepped")
    if r < 0.054:
        return Delivery(bowler, extra_type="legbye", extra_runs=rng.choice([1, 1, 1, 2, 4]), shot="off the pad")
    if r < 0.058:
        return Delivery(bowler, extra_type="bye", extra_runs=rng.choice([1, 1, 4]), shot="past the keeper")

    result = _pick(rng, _weights(inn))
    if result == "W":
        kind = rng.choices([k for k, _ in WICKET_KINDS], weights=[p for _, p in WICKET_KINDS])[0]
        fielder = None
        if kind == "caught":
            fielder = rng.choice(bowling.players)
        elif kind == "stumped":
            fielder = bowling.keeper
        elif kind == "run out":
            fielder = rng.choice(bowling.players)
        shot = {
            "caught": "mistimed lofted shot",
            "bowled": "played all around it",
            "lbw": "trapped in front",
            "run out": "went for a risky single",
            "stumped": "came down the track and missed",
        }[kind]
        return Delivery(bowler, wicket_kind=kind, fielder=fielder, shot=shot)
    return Delivery(bowler, bat_runs=result, shot=rng.choice(SHOTS[result]))


def plan_innings(
    inn: Innings,
    bowling: Team,
    rng: random.Random,
    current_bowler: str | None = None,
) -> list[Delivery]:
    """Every remaining ball of the innings, worked out on a copy of it.

    `current_bowler` is needed only when an over is already under way,
    for example after the server restarts in the middle of an over.
    """
    sim = copy.deepcopy(inn)
    plan: list[Delivery] = []
    bowler = current_bowler if sim.legal_balls % BALLS_PER_OVER else None
    while not sim.finished:
        if bowler is None:
            bowler = choose_bowler(sim, bowling, rng)
        d = next_delivery(sim, bowler, bowling, rng)
        facts = sim.apply(d)
        plan.append(d)
        if facts["overEnded"]:
            bowler = None
    return plan
