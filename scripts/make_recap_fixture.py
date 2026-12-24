"""Writes frontend/src/fixtures/match-slices.json for the catch-up card's tests.

It plays one simulated T20 match through the real engine and keeps three slices of it,
ball by ball, in the shape the API sends: a stretch with a fifty and a wicket, the end of
the first innings into the start of the second, and the last balls of the match. So the
tests read real engine output (crease, over totals, labels), not balls typed by hand.

    python scripts/make_recap_fixture.py
"""
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.cricket.engine import Innings  # noqa: E402
from app.cricket.simulator import plan_innings  # noqa: E402
from app.cricket.teams import TEAMS  # noqa: E402
from app.summary import result_text  # noqa: E402

RUN = 3


def play(seed: int) -> list[dict]:
    rng = random.Random(seed)
    first, second = TEAMS[0], TEAMS[1]
    balls: list[dict] = []

    def bowl(inn: Innings, bowling) -> None:
        for d in plan_innings(inn, bowling, rng):
            facts = inn.apply(d)
            balls.append({"type": "ball", "matchId": "demo", "seq": len(balls) + 1, "run": RUN,
                          "ts": 1_766_000_000_000 + len(balls) * 2500, **facts,
                          "commentary": None, "commentarySource": None})

    inn1 = Innings(1, first.name, second.name, list(first.players))
    bowl(inn1, second)
    inn2 = Innings(2, second.name, first.name, list(second.players), target=inn1.runs + 1)
    bowl(inn2, first)
    balls[-1]["result"] = result_text(inn1, inn2)
    return balls


def fifty_ball(balls: list[dict]) -> int:
    """Index of the first ball on which a batter reached 50."""
    for i, b in enumerate(balls):
        me = next((x for x in b["crease"]["batters"] if x["name"] == b["batter"]), None)
        if me and me["runs"] >= 50 > me["runs"] - b["runs"]["bat"]:
            return i
    return -1


def main() -> None:
    for seed in range(1, 500):
        balls = play(seed)
        i = fifty_ball(balls)
        if i < 0:
            continue
        window = balls[max(0, i - 12): i + 7]
        if not any(b["wicket"] for b in window):
            continue
        end1 = max(k for k, b in enumerate(balls) if b["innings"] == 1)
        slices = {
            "seed": seed,
            "fifty": window,
            "inningsChange": balls[end1 - 7: end1 + 9],
            "finish": balls[-10:],
        }
        out = ROOT / "frontend" / "src" / "fixtures" / "match-slices.json"
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps(slices, separators=(",", ":")))
        print(f"seed {seed}: wrote {out.relative_to(ROOT)} ({out.stat().st_size // 1024} KB)")
        return
    raise SystemExit("no seed gave a fifty next to a wicket")


if __name__ == "__main__":
    main()
