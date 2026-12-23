"""Builds full scorecards from stored balls.

The scorecard is always worked out again from the balls, never kept as a
second copy, so it cannot drift from the ball feed. "Ask the match" reads
its facts from here too.
"""

from __future__ import annotations

from .engine import overs_label, run_rate
from .teams import TEAMS_BY_NAME


def how_out(w: dict | None, bowler: str) -> str:
    if not w:
        return "not out"
    kind, fielder = w["kind"], w.get("fielder")
    if kind == "bowled":
        return f"b {bowler}"
    if kind == "lbw":
        return f"lbw b {bowler}"
    if kind == "caught":
        return f"c & b {bowler}" if fielder == bowler else f"c {fielder} b {bowler}"
    if kind == "stumped":
        return f"st {fielder} b {bowler}"
    if kind == "run out":
        return f"run out ({fielder})" if fielder else "run out"
    return kind


def _innings_card(balls: list[dict]) -> dict:
    first, last = balls[0], balls[-1]
    batting: dict[str, dict] = {}
    bowling: dict[str, dict] = {}
    extras = {"wides": 0, "noballs": 0, "legbyes": 0, "byes": 0}
    fall: list[dict] = []
    overs: dict[int, dict] = {}
    since_wicket_runs = since_wicket_balls = 0
    partnerships: list[dict] = []
    stand: dict | None = None  # the partnership in progress

    def bat_row(name: str) -> dict:
        if name and name not in batting:
            batting[name] = {"name": name, "runs": 0, "balls": 0, "fours": 0, "sixes": 0, "out": None}
        return batting.get(name)

    for b in balls:
        bat_row(b["batter"])
        bat_row(b["nonStriker"])
        runs, extra_type = b["runs"], b.get("extraType")
        row = batting[b["batter"]]
        if extra_type != "wide":
            row["balls"] += 1
        if extra_type in (None, "noball"):
            row["runs"] += runs["bat"]
            row["fours"] += 1 if b.get("isFour") else 0
            row["sixes"] += 1 if b.get("isSix") else 0

        bw = bowling.setdefault(b["bowler"], {"name": b["bowler"], "balls": 0, "runs": 0, "wickets": 0,
                                              "wides": 0, "noballs": 0, "dots": 0})
        if b["legal"]:
            bw["balls"] += 1
        if extra_type in ("legbye", "bye"):
            extras["legbyes" if extra_type == "legbye" else "byes"] += runs["extras"]
        else:
            bw["runs"] += runs["total"]
        if extra_type == "wide":
            extras["wides"] += runs["extras"]
            bw["wides"] += runs["extras"]
        elif extra_type == "noball":
            extras["noballs"] += runs["extras"]
            bw["noballs"] += 1
        if b["legal"] and runs["total"] == 0 and not b.get("wicket"):
            bw["dots"] += 1

        ov = overs.setdefault(b["over"], {"over": b["over"], "runs": 0, "wickets": 0, "bowler": b["bowler"],
                                          "balls": [], "conceded": 0, "legal": 0})
        ov["runs"] += runs["total"]
        ov["conceded"] += 0 if extra_type in ("legbye", "bye") else runs["total"]
        ov["legal"] += 1 if b["legal"] else 0
        ov["balls"].append(_ball_symbol(b))

        since_wicket_runs += runs["total"]
        since_wicket_balls += 1 if b["legal"] else 0
        if stand is None:  # a new pair: both batters are listed, even one who faces no ball
            stand = {"wicket": len(partnerships) + 1, "runs": 0, "balls": 0, "unbroken": True,
                     "batters": {n: {"name": n, "runs": 0, "balls": 0} for n in (b["batter"], b["nonStriker"]) if n}}
        stand["runs"] += runs["total"]
        stand["balls"] += 1 if b["legal"] else 0
        share = stand["batters"].setdefault(b["batter"], {"name": b["batter"], "runs": 0, "balls": 0})
        if extra_type != "wide":
            share["balls"] += 1
        if extra_type in (None, "noball"):
            share["runs"] += runs["bat"]
        if b.get("wicket"):
            stand["unbroken"] = False
            partnerships.append(stand)
            stand = None
            w = b["wicket"]
            ov["wickets"] += 1
            out_row = bat_row(w["playerOut"])
            out_row["out"] = how_out(w, b["bowler"])
            if w.get("bowlerCredited"):
                bw["wickets"] += 1
            fall.append({
                "wicket": b["score"]["wickets"],
                "runs": b["score"]["runs"],
                "overs": b.get("label") or b["score"]["overs"],  # the ball it fell on: "15.6"
                "player": w["playerOut"],
                "seq": b.get("seq"),
            })
            since_wicket_runs = since_wicket_balls = 0

    if stand is not None:  # still batting, or the innings ended with this pair not out
        partnerships.append(stand)
    for p in partnerships:
        p["batters"] = list(p["batters"].values())

    for r in batting.values():
        r["howOut"] = r.pop("out") or "not out"
        r["notOut"] = r["howOut"] == "not out"
        r["strikeRate"] = round(r["runs"] * 100 / r["balls"], 1) if r["balls"] else 0.0
    for ov in overs.values():
        # A maiden: a complete over with no runs charged to the bowler (byes do not count).
        ov["maiden"] = ov["legal"] == 6 and ov.pop("conceded") == 0
        ov.pop("legal")
    for bw in bowling.values():
        bw["overs"] = overs_label(bw["balls"])
        bw["economy"] = run_rate(bw["runs"], bw["balls"])
        bw["maidens"] = sum(1 for o in overs.values() if o["bowler"] == bw["name"] and o["maiden"])

    score = last["score"]
    current = [b for b in (last["batter"], last["nonStriker"]) if b and not (
        last.get("wicket") and last["wicket"]["playerOut"] == b)]
    return {
        "innings": first["innings"],
        "battingTeam": score["battingTeam"],
        "bowlingTeam": score["bowlingTeam"],
        "runs": score["runs"],
        "wickets": score["wickets"],
        "overs": score["overs"],
        "legalBalls": score["legalBalls"],
        "runRate": score["runRate"],
        "target": score.get("target"),
        "complete": bool(last.get("inningsComplete")),
        "extras": {**extras, "total": sum(extras.values())},
        "fours": sum(r["fours"] for r in batting.values()),
        "sixes": sum(r["sixes"] for r in batting.values()),
        "need": score.get("need"),
        "ballsLeft": score.get("ballsLeft"),
        "requiredRate": score.get("requiredRate"),
        "batting": list(batting.values()),
        "bowling": list(bowling.values()),
        "fallOfWickets": fall,
        # Runs each pair added, wicket by wicket; extras count for the pair, not the batters.
        "partnerships": partnerships,
        "overs_": sorted(overs.values(), key=lambda o: o["over"]),
        "partnership": {"runs": since_wicket_runs, "balls": since_wicket_balls},
        "atCrease": current,
        "currentBowler": last["bowler"],
        "lastSeq": last.get("seq"),
    }


def _ball_symbol(b: dict) -> str:
    if b.get("wicket"):
        return "W"
    t = b.get("extraType")
    if t == "wide":
        return "wd"
    if t == "noball":
        return "nb"
    return str(b["runs"]["total"])


def _add_squad(inn: dict) -> None:
    """Captain (c) and keeper marks, and who is yet to bat, from the team sheet."""
    team = TEAMS_BY_NAME.get(inn["battingTeam"])
    if team is None:
        inn["yetToBat"] = []
        return
    for row in inn["batting"]:
        row["captain"] = row["name"] == team.captain
        row["keeper"] = row["name"] == team.keeper
    batted = {r["name"] for r in inn["batting"]}
    inn["yetToBat"] = [p for p in team.players if p not in batted]


def build_scorecard(balls: list[dict]) -> dict:
    """Scorecard for one run of a match. `balls` must be in seq order."""
    by_innings: dict[int, list[dict]] = {}
    for b in balls:
        by_innings.setdefault(b["innings"], []).append(b)
    innings = [_innings_card(bs) for _, bs in sorted(by_innings.items())]
    for inn in innings:
        inn["overList"] = inn.pop("overs_")
        _add_squad(inn)
    return {
        "innings": innings,
        "result": balls[-1].get("result") if balls else None,
        "lastSeq": balls[-1].get("seq") if balls else 0,
    }
