"""The innings summary with 3 highlights, made when an innings ends.

The facts and the 3 highlights are built from the scorecard first. The AI
may then reword them, but a reworded highlight is kept only if every number
and name in it appears in the facts it was given.
"""

from __future__ import annotations

import json
import re

from .cricket.engine import overs_label
from .cricket.scorecard import build_scorecard
from .llm import LLM

SYSTEM = """You turn cricket facts into an innings summary for fans.
You get a title and 3 highlights written plainly. Rewrite each highlight as one lively sentence of at most 22 words.
Keep every number and name exactly as given. Add no new numbers, names or claims.
Reply with JSON only: {"title": "...", "highlights": ["...", "...", "..."]}"""


def plain_summary(card: dict, result: str | None) -> dict:
    """Title and 3 highlights from the scorecard alone. Always correct."""
    team = card["battingTeam"]
    title = f"{team} {card['runs']}/{card['wickets']} in {card['overs']} overs"
    highlights: list[str] = []

    batters = sorted(card["batting"], key=lambda r: (-r["runs"], r["balls"]))
    if batters and batters[0]["runs"] > 0:
        b = batters[0]
        parts = [f"{n} {word if n == 1 else plural}" for n, word, plural in
                 ((b["fours"], "four", "fours"), (b["sixes"], "six", "sixes")) if n]
        extra = f", with {' and '.join(parts)}" if parts else ""
        status = "not out" if b["notOut"] else "before falling"
        highlights.append(f"{b['name']} top-scored with {b['runs']} from {b['balls']} balls{extra}, {status}.")

    bowlers = sorted(card["bowling"], key=lambda r: (-r["wickets"], r["runs"]))
    if bowlers:
        w = bowlers[0]
        highlights.append(f"{w['name']} was the pick of the bowlers with {w['wickets']}/{w['runs']} "
                          f"from {w['overs']} overs.")

    overs = card["overList"]
    if overs:
        big = max(overs, key=lambda o: o["runs"])
        highlights.append(f"Over {big['over'] + 1}, bowled by {big['bowler']}, was the biggest: {big['runs']} runs.")
    if len(highlights) < 3:
        highlights.append(f"Extras added {card['extras']['total']} runs.")
    if result:
        title = f"{title}. {result}"
    return {"title": title, "highlights": highlights[:3]}


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[./]\d+)?", text))


def _names(text: str, roster: set[str]) -> set[str]:
    return {p for p in roster if p in text or p.split(". ")[-1] in text}


async def innings_summary(llm: LLM, balls: list[dict], innings: int, result: str | None) -> tuple[dict, str]:
    card = next(c for c in build_scorecard(balls)["innings"] if c["innings"] == innings)
    plain = plain_summary(card, result)
    plain["innings"] = innings
    plain["score"] = {"runs": card["runs"], "wickets": card["wickets"], "overs": card["overs"]}
    if not llm.enabled:
        return plain, "facts"
    reply = await llm.complete_json("summary", SYSTEM, json.dumps(
        {"title": plain["title"], "highlights": plain["highlights"]}), max_tokens=300, temperature=0.6)
    if not reply:
        return plain, "facts"
    roster = {r["name"] for r in card["batting"]} | {r["name"] for r in card["bowling"]}
    out = dict(plain)
    new = reply.get("highlights")
    if isinstance(new, list) and len(new) == len(plain["highlights"]):
        checked = []
        for before, after in zip(plain["highlights"], new):
            after = str(after).strip()
            same_facts = (_numbers(after) <= _numbers(before)
                          and _names(after, roster) <= _names(before, roster)
                          and 0 < len(after) <= 200)
            checked.append(after if same_facts else before)
        out["highlights"] = checked
    return out, "ai" if out["highlights"] != plain["highlights"] else "facts"


def result_text(inn1, inn2) -> str:
    if inn2.runs >= inn2.target:
        wickets_left = 10 - inn2.wickets
        return (f"{inn2.batting_team} won by {wickets_left} wicket{'s' if wickets_left != 1 else ''} "
                f"with {inn2.balls_left} ball{'s' if inn2.balls_left != 1 else ''} left")
    if inn2.runs == inn2.target - 1:
        return "Match tied"
    margin = inn2.target - 1 - inn2.runs
    return f"{inn1.batting_team} won by {margin} run{'s' if margin != 1 else ''}"


__all__ = ["innings_summary", "plain_summary", "result_text", "overs_label"]
