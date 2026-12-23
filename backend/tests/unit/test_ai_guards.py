"""The checks that stop the AI from inventing numbers or names."""

import random
import re

import pytest

from app import ask
from app.commentary import check_line, template_line
from app.cricket.scorecard import build_scorecard
from app.moderation import check_rules
from app.summary import plain_summary

from .test_engine import play_full_innings


def ball(**kw):
    base = {"label": "14.3", "over": 14, "ballInOver": 3, "batter": "S. Rao", "nonStriker": "K. Iyer",
            "bowler": "O. Shah", "runs": {"bat": 0, "extras": 0, "total": 0}, "extraType": None,
            "isFour": False, "isSix": False, "wicket": None, "shot": "defended",
            "score": {"runs": 142, "wickets": 3, "overs": "14.3", "target": None}}
    base.update(kw)
    return base


# ---- commentary --------------------------------------------------------------------
def test_line_with_an_invented_number_is_rejected():
    four = ball(runs={"bat": 4, "extras": 0, "total": 4}, isFour=True)
    assert check_line("Four! Rao drives Shah through the covers.", four)
    assert not check_line("Four! Rao's 50th boundary of the season.", four)


def test_line_must_match_what_happened():
    dot = ball()
    assert check_line("Shah beats Rao outside off, no run.", dot)
    assert not check_line("Rao smashes it for four!", dot)
    wicket = ball(wicket={"kind": "bowled", "playerOut": "S. Rao", "fielder": None, "bowlerCredited": True})
    assert check_line("Bowled him! Shah knocks over Rao.", wicket)
    assert not check_line("Rao defends solidly.", wicket)
    six = ball(runs={"bat": 6, "extras": 0, "total": 6}, isSix=True)
    assert not check_line("Rao finds the boundary.", six)


def test_line_naming_another_player_is_rejected():
    assert not check_line("Pinto would have stopped that one, no run.", ball())
    assert check_line("Shah to Rao, no run, Iyer watches from the other end.", ball())


def test_score_numbers_are_allowed():
    four = ball(runs={"bat": 4, "extras": 0, "total": 4}, isFour=True)
    assert check_line("Four more for Rao, the score moves to 142/3.", four)


@pytest.mark.parametrize("seed", range(30))
def test_every_template_line_passes_its_own_check(seed):
    _, balls = play_full_innings(seed)
    for b in balls:
        line = template_line(b, random.Random(seed))
        assert check_line(line, b), (line, b["runs"], b["wicket"], b["extraType"])


# ---- ask the match ------------------------------------------------------------------
PLAYERS = ["K. Iyer", "S. Rao", "O. Shah", "U. Mehta"]


@pytest.mark.parametrize("q,intent", [
    ("Who is the top scorer?", "top_batters"),
    ("who has the most wickets", "top_bowlers"),
    ("How many sixes so far?", "sixes"),
    ("How many sixes has Iyer hit?", "sixes"),
    ("how many runs did Rao score", "batter"),
    ("what are Shah's bowling figures", "bowler"),
    ("What happened in the last over?", "last_over"),
    ("runs in over 7", "over"),
    ("how many do they need to win", "chase"),
    ("what's the score", "score"),
    ("who is batting now", "at_crease"),
    ("fall of wickets", "wickets"),
    ("what did Iyer eat today?", "unsupported"),
    ("who will win?", "unsupported"),
    ("Will Kohli play tomorrow?", "unsupported"),
])
def test_rules_router(q, intent):
    assert ask.route_by_rules(q, PLAYERS)["intent"] == intent


def test_rules_router_leaves_unclear_questions_to_the_ai():
    assert ask.route_by_rules("tell me something interesting", PLAYERS) is None


def numbers(text):
    """Numbers in a text, as values, so 8.2 and 8.20 count as the same number."""
    return {float(n) for n in re.findall(r"\d+(?:\.\d+)?", text)}


@pytest.mark.parametrize("seed", range(20))
def test_every_answer_uses_only_numbers_from_the_scorecard(seed):
    inn1, b1 = play_full_innings(seed)
    card = build_scorecard(b1)
    state = {"maxOvers": 20}
    # Every number that appears anywhere in the scorecard is allowed.
    allowed = numbers(repr(card))
    players = [r["name"] for c in card["innings"] for r in c["batting"] + c["bowling"]]
    for intent in ask.INTENTS:
        if intent == "unsupported":
            continue
        for extra in ({}, {"player": players[0]}, {"player": players[-1]}, {"over": 3}):
            text, _ = ask.answer({"intent": intent, **extra}, card, state)
            assert numbers(text) <= allowed, (intent, text)


def test_answer_for_top_scorer_is_correct():
    _, balls = play_full_innings(7)
    card = build_scorecard(balls)
    best = max(card["innings"][0]["batting"], key=lambda r: (r["runs"], -r["balls"]))
    text, facts = ask.answer({"intent": "top_batters"}, card, {})
    assert best["name"] in text and str(best["runs"]) in text and facts["runs"] == best["runs"]


# ---- innings summary ----------------------------------------------------------------
def test_summary_has_three_highlights_from_facts():
    _, balls = play_full_innings(3)
    card = build_scorecard(balls)["innings"][0]
    s = plain_summary(card, None)
    assert len(s["highlights"]) == 3
    assert numbers(" ".join(s["highlights"]) + s["title"]) <= numbers(repr(card))


# ---- moderation ------------------------------------------------------------------------
@pytest.mark.parametrize("text,allowed", [
    ("What a shot!", True),
    ("terrible bowling, worst over ever", True),
    ("Kohli will kill them with yorkers", True),
    ("bc he is in form", True),
    ("Scunthorpe fan here", True),
    ("you are an idiot", False),
    ("f*ck this", False),
    ("F U C K", False),
    ("sh1t team", False),
    ("madarchod", False),
    ("ninn amman", False),
    ("I will find you", False),
    ("go die", False),
    ("he's such a clown", False),
])
def test_moderation_rules(text, allowed):
    assert check_rules(text).allowed is allowed


def test_ask_refuses_facts_the_data_does_not_hold():
    from app.ask import route_by_rules
    for q in ["Who won the toss?", "Who are the umpires?", "Who is the player of the match?", "What was the pitch report?"]:
        assert route_by_rules(q, [])["intent"] == "unsupported", q


def test_ask_counts_read_naturally():
    from app.ask import _n
    assert [_n(1, "six"), _n(2, "six"), _n(1, "four"), _n(0, "four")] == ["1 six", "2 sixes", "1 four", "0 fours"]


def test_summary_counts_read_naturally():
    from app.summary import plain_summary
    bat = {"name": "K. Iyer", "runs": 40, "balls": 25, "fours": 1, "sixes": 2, "notOut": True,
           "howOut": "not out", "strikeRate": 160.0}
    card = {"battingTeam": "Tigers", "runs": 150, "wickets": 4, "overs": "20.0", "batting": [bat], "bowling": [],
            "fallOfWickets": [], "overList": [], "extras": {"total": 0}, "fours": 1, "sixes": 2, "innings": 1}
    text = " ".join(plain_summary(card, None)["highlights"])
    assert "1 four and 2 sixes" in text and "sixs" not in text


def test_spaced_out_abuse_is_blocked_but_spaced_cheering_is_not():
    from app.moderation import check_rules
    for text in ("y o u  i d i o t", "u r a m o r o n", "stfu loser", "s t f u"):
        assert not check_rules(text).allowed, text
    for text in ("T I G E R S  F T W", "S I X !", "what a shot", "i d i o t i c field placement"):
        assert check_rules(text).allowed, text
