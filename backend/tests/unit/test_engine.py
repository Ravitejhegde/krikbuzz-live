import random

import pytest

from app.cricket.engine import Delivery, Innings, prediction_points, runs_bucket
from app.cricket.scorecard import build_scorecard
from app.cricket.simulator import plan_innings
from app.cricket.teams import TEAMS

ORDER = [f"Bat{i}" for i in range(1, 12)]


def new_innings(**kw):
    return Innings(number=kw.pop("number", 1), batting_team="A", bowling_team="B", batting_order=ORDER, **kw)


def test_overs_count_legal_balls_only():
    inn = new_innings()
    for _ in range(5):
        inn.apply(Delivery("Bowl", bat_runs=1))
    inn.apply(Delivery("Bowl", extra_type="wide", extra_runs=1))
    inn.apply(Delivery("Bowl", extra_type="noball", extra_runs=1, bat_runs=2))
    assert inn.legal_balls == 5
    assert inn.overs == "0.5"
    assert inn.runs == 5 + 1 + 3


def test_ball_labels_and_over_end():
    inn = new_innings()
    labels = []
    for i in range(6):
        facts = inn.apply(Delivery("Bowl"))
        labels.append(facts["label"])
    assert labels == ["0.1", "0.2", "0.3", "0.4", "0.5", "0.6"]
    assert facts["overEnded"] and facts["overRuns"] == 0
    assert inn.overs == "1.0"
    # A wide carries the number of the next legal ball, like printed commentary.
    assert inn.apply(Delivery("Other", extra_type="wide", extra_runs=1))["label"] == "1.1"
    assert inn.apply(Delivery("Other"))["label"] == "1.1"


def test_run_rate_uses_real_overs():
    inn = new_innings()
    for _ in range(87):
        inn.apply(Delivery("Bowl", bat_runs=1 if inn.legal_balls % 3 else 4))
    # 14.3 overs is 14.5 in maths, not 14.3
    assert inn.overs == "14.3"
    assert inn.score()["runRate"] == round(inn.runs * 6 / 87, 2)


def test_strike_rotation():
    inn = new_innings()
    inn.apply(Delivery("Bowl", bat_runs=1))
    assert inn.striker == "Bat2"
    inn.apply(Delivery("Bowl", bat_runs=4))
    assert inn.striker == "Bat2"
    inn.apply(Delivery("Bowl", extra_type="legbye", extra_runs=1))
    assert inn.striker == "Bat1"
    for _ in range(3):
        inn.apply(Delivery("Bowl"))
    # End of over: ends swap.
    assert inn.striker == "Bat2"


def test_wicket_brings_in_next_batter():
    inn = new_innings()
    facts = inn.apply(Delivery("Bowl", wicket_kind="bowled"))
    assert facts["wicket"]["playerOut"] == "Bat1"
    assert inn.striker == "Bat3"
    assert inn.wickets == 1


def test_all_out_ends_innings_mid_over():
    inn = new_innings()
    for _ in range(9):
        inn.apply(Delivery("Bowl", wicket_kind="bowled"))
    inn.apply(Delivery("Bowl", bat_runs=2))
    facts = inn.apply(Delivery("Bowl", wicket_kind="caught", fielder="F"))
    assert inn.finished and facts["inningsComplete"]
    assert facts["overEnded"] and facts["overRuns"] == 2
    with pytest.raises(ValueError):
        inn.apply(Delivery("Bowl"))


def test_chase_ends_when_target_passed():
    inn = new_innings(number=2, target=10)
    inn.apply(Delivery("Bowl", bat_runs=6))
    facts = inn.apply(Delivery("Bowl", bat_runs=4))
    assert inn.finished and facts["inningsComplete"]
    assert facts["score"]["need"] == 0


def test_required_rate():
    inn = new_innings(number=2, target=180)
    for _ in range(87):
        inn.apply(Delivery("Bowl", bat_runs=1 if inn.legal_balls % 2 else 2))
    s = inn.score()
    assert s["ballsLeft"] == 33
    assert s["need"] == 180 - inn.runs
    assert s["requiredRate"] == round(s["need"] * 6 / 33, 2)


@pytest.mark.parametrize("runs,bucket", [(0, "0-5"), (5, "0-5"), (6, "6-10"), (10, "6-10"), (11, "11+"), (30, "11+")])
def test_buckets(runs, bucket):
    assert runs_bucket(runs) == bucket


def test_prediction_points():
    assert prediction_points("6-10", 8) == 10
    assert prediction_points("0-5", 8) == 3
    assert prediction_points("11+", 8) == 3
    assert prediction_points("0-5", 14) == 0
    assert prediction_points("11+", 3) == 0


def play_full_innings(seed: int, target=None):
    rng = random.Random(seed)
    bat, bowl = TEAMS[seed % 4], TEAMS[(seed + 1) % 4]
    inn = Innings(number=2 if target else 1, batting_team=bat.name, bowling_team=bowl.name,
                  batting_order=list(bat.players), target=target)
    balls = []
    for seq, d in enumerate(plan_innings(inn, bowl, rng), start=1):
        facts = inn.apply(d)
        facts["seq"] = seq
        balls.append(facts)
    return inn, balls


@pytest.mark.parametrize("seed", range(300))
def test_simulated_innings_obey_the_rules(seed):
    inn, balls = play_full_innings(seed, target=150 if seed % 2 else None)
    assert inn.finished
    assert inn.legal_balls <= 120 and inn.wickets <= 10
    # Every over has exactly 6 legal balls unless the innings ended inside it.
    per_over = {}
    for b in balls:
        per_over.setdefault(b["over"], []).append(b)
    for over, bs in per_over.items():
        legal = sum(1 for b in bs if b["legal"])
        assert legal == 6 or over == max(per_over)
        assert len({b["bowler"] for b in bs}) == 1, "one bowler per over"
    bowlers = [per_over[o][0]["bowler"] for o in sorted(per_over)]
    assert all(a != b for a, b in zip(bowlers, bowlers[1:])), "no bowler bowls two overs in a row"
    assert max(bowlers.count(b) for b in set(bowlers)) <= 4


@pytest.mark.parametrize("seed", range(100))
def test_scorecard_adds_up(seed):
    inn, balls = play_full_innings(seed)
    card = build_scorecard(balls)["innings"][0]
    assert card["runs"] == inn.runs
    assert sum(r["runs"] for r in card["batting"]) + card["extras"]["total"] == inn.runs
    assert (sum(r["runs"] for r in card["bowling"]) + card["extras"]["legbyes"] + card["extras"]["byes"]
            == inn.runs)
    assert sum(r["balls"] for r in card["bowling"]) == inn.legal_balls
    assert sum(o["runs"] for o in card["overList"]) == inn.runs
    assert len(card["fallOfWickets"]) == inn.wickets
    assert sum(1 for r in card["batting"] if not r["notOut"]) == inn.wickets


def test_typical_scores_look_like_t20():
    totals = [play_full_innings(s)[0].runs for s in range(400)]
    avg = sum(totals) / len(totals)
    assert 140 <= avg <= 190, avg


@pytest.mark.parametrize("seed", range(60))
def test_live_figures_match_the_scorecard(seed):
    """The mini scorecard sent with each ball agrees with the full scorecard."""
    inn, balls = play_full_innings(seed)
    card = build_scorecard(balls)["innings"][0]
    batting = {r["name"]: r for r in card["batting"]}
    for name, b in inn.batters.items():
        row = batting[name]
        assert (b["runs"], b["balls"], b["fours"], b["sixes"]) == (row["runs"], row["balls"], row["fours"], row["sixes"])
    bowling = {r["name"]: r for r in card["bowling"]}
    for name, b in inn.bowlers.items():
        row = bowling[name]
        assert (b["runs"], b["wickets"], b["balls"], b["maidens"]) == (row["runs"], row["wickets"], row["balls"], row["maidens"])
    # Every ball's crease shows the current pair with the right figures at that moment.
    last = balls[-1]["crease"]
    for b in last["batters"]:
        assert b["runs"] == inn.batters[b["name"]]["runs"]
    assert sum(1 for b in last["batters"] if b["onStrike"]) <= 1


def test_maiden_ignores_byes():
    inn = new_innings()
    for i in range(6):
        inn.apply(Delivery("Bowl", extra_type="legbye", extra_runs=1) if i == 2 else Delivery("Bowl"))
    assert inn.bowlers["Bowl"]["maidens"] == 1 and inn.bowlers["Bowl"]["runs"] == 0


def test_partnership_and_last_wicket():
    inn = new_innings()
    inn.apply(Delivery("Bowl", bat_runs=4))
    inn.apply(Delivery("Bowl", bat_runs=1))
    facts = inn.apply(Delivery("Bowl", wicket_kind="caught", fielder="F"))
    assert facts["wicket"]["playerOut"] == "Bat2"
    assert facts["wicket"]["runs"] == 0 and facts["wicket"]["balls"] == 1  # out first ball
    c = facts["crease"]
    assert c["partnership"] == {"runs": 0, "balls": 0}
    assert c["lastWicket"]["name"] == "Bat2" and c["lastWicket"]["score"] == "5/1"
    assert [b["name"] for b in c["batters"]] == ["Bat3", "Bat1"]
    assert c["bowler"] == {"name": "Bowl", "overs": "0.3", "maidens": 0, "runs": 5, "wickets": 1}


def test_scorecard_marks_captain_keeper_and_yet_to_bat():
    _, balls = play_full_innings(5)
    card = build_scorecard(balls)["innings"][0]
    team = TEAMS[5 % 4]
    names = [r["name"] for r in card["batting"]]
    assert card["yetToBat"] == [p for p in team.players if p not in names]
    marks = {r["name"]: (r["captain"], r["keeper"]) for r in card["batting"]}
    if team.captain in marks:
        assert marks[team.captain][0]


def test_fall_of_wicket_uses_the_ball_it_fell_on():
    """Scorers write a wicket on the last ball of an over as 0.6, not 1.0."""
    inn = new_innings()
    balls = []
    for i in range(6):
        f = inn.apply(Delivery("Bowl", wicket_kind="bowled") if i == 5 else Delivery("Bowl"))
        f["seq"] = i + 1
        balls.append(f)
    assert balls[-1]["label"] == "0.6"
    assert balls[-1]["crease"]["lastWicket"]["overs"] == "0.6"
    card = build_scorecard(balls)
    assert card["innings"][0]["fallOfWickets"][0]["overs"] == "0.6"


@pytest.mark.parametrize("seed", range(100))
def test_partnerships_add_up(seed):
    inn, balls = play_full_innings(seed, target=150 if seed % 3 == 0 else None)
    card = build_scorecard(balls)["innings"][0]
    stands = card["partnerships"]
    assert sum(p["runs"] for p in stands) == inn.runs
    assert sum(p["balls"] for p in stands) == inn.legal_balls
    # One partnership ends at each wicket; a pair still together at the end is unbroken.
    assert [p["wicket"] for p in stands] == list(range(1, len(stands) + 1))
    assert sum(1 for p in stands if not p["unbroken"]) == inn.wickets
    assert all(not p["unbroken"] for p in stands[:-1])
    # The batters' shares plus extras make the partnership; extras belong to the pair.
    extras = sum(p["runs"] - sum(b["runs"] for b in p["batters"]) for p in stands)
    assert extras == card["extras"]["total"]
    assert all(len(p["batters"]) == 2 for p in stands)
    # The pair at the end is the pair at the crease.
    if stands and stands[-1]["unbroken"]:
        assert {b["name"] for b in stands[-1]["batters"]} == set(card["atCrease"])


def test_partnership_lists_a_batter_who_faced_no_ball():
    inn = new_innings()
    facts = inn.apply(Delivery(bowler="B1", bat_runs=1))  # the opener takes a single...
    card = build_scorecard([{**facts, "seq": 1}])["innings"][0]
    stand = card["partnerships"][0]
    assert stand["unbroken"] and stand["runs"] == 1
    assert [b["name"] for b in stand["batters"]] == [facts["batter"], facts["nonStriker"]]
