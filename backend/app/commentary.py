"""One line of commentary for every ball.

The AI writes a whole innings of lines in one request, from the ball facts
only. Every line is then checked against its ball (`check_line`). A line
that fails, or a request that fails, is replaced by a template line, which
is marked as such. The live feed never waits for any of this.
"""

from __future__ import annotations

import json
import random
import re

from .cricket.teams import all_player_names
from .llm import LLM

SYSTEM = """You write live commentary for a simulated T20 cricket match.
For each ball you get its facts. Write one short line per ball.

Rules:
- Use only the facts of that ball. Never invent a number, record, statistic, crowd reaction or player.
- Only write digits that appear in that ball's facts.
- Name only that ball's batter, bowler or fielder.
- Describe what happened on that ball only. Never hint at later balls.
- At most 16 words. Lively but clear. No emojis, no hashtags.

Reply with JSON only: {"lines": [{"i": <i>, "text": "<line>"}]} with one entry for every i."""

WICKET_WORDS = re.compile(r"\b(out|wicket|bowled|caught|lbw|stumped|run out|gone|departs|dismiss\w*|edge[sd]?|taken|holes out|castled)\b", re.I)
FOUR_WORDS = re.compile(r"\b(four|boundary|fence|rope)\b", re.I)
SIX_WORDS = re.compile(r"\b(six|maximum|over the rope|into the stands|sails)\b", re.I)
BIG_WORDS = re.compile(r"\b(four|six|boundary|maximum|wicket)\b", re.I)


def describe(f: dict) -> str:
    runs, extra = f["runs"], f.get("extraType")
    if f.get("wicket"):
        w = f["wicket"]
        by = f" by {w['fielder']}" if w.get("fielder") and w["kind"] in ("caught", "run out", "stumped") else ""
        return f"WICKET: {w['playerOut']} {w['kind']}{by}"
    if extra == "wide":
        return f"wide, {runs['extras']} extra run(s)"
    if extra == "noball":
        return f"no-ball, {runs['bat']} off the bat plus 1 extra"
    if extra in ("legbye", "bye"):
        return f"{runs['extras']} {extra}(s)"
    if f.get("isSix"):
        return "SIX"
    if f.get("isFour"):
        return "FOUR"
    return "no run" if runs["total"] == 0 else f"{runs['total']} run(s)"


def prompt_item(i: int, f: dict) -> dict:
    s = f["score"]
    item = {"i": i, "ball": f["label"], "bowler": f["bowler"], "batter": f["batter"],
            "result": describe(f), "shot": f.get("shot"), "score_after": f"{s['runs']}/{s['wickets']}"}
    if s.get("target"):
        item["need"] = s.get("need")
    return item


def allowed_numbers(f: dict) -> set[str]:
    s, r = f["score"], f["runs"]
    nums = {f["label"], str(f["over"]), str(f["ballInOver"]), str(r["bat"]), str(r["extras"]), str(r["total"]),
            str(s["runs"]), str(s["wickets"]), s["overs"], f"{s['runs']}/{s['wickets']}"}
    if s.get("need") is not None:
        nums.add(str(s["need"]))
    if s.get("target"):
        nums.add(str(s["target"]))
    return nums


_ROSTER = sorted(all_player_names())


def check_line(text: str, f: dict) -> bool:
    """True if a line matches its ball. Used on every AI line."""
    if not text or len(text) > 160 or "\n" in text:
        return False
    allowed = allowed_numbers(f)
    for num in re.findall(r"\d+(?:[./]\d+)?", text):
        if num not in allowed and not any(num in a.split("/") for a in allowed if "/" in a):
            return False
    involved = {f["batter"], f["bowler"], f.get("nonStriker") or ""}
    if f.get("wicket") and f["wicket"].get("fielder"):
        involved.add(f["wicket"]["fielder"])
    involved_surnames = {p.split(". ")[-1] for p in involved if p}
    for player in _ROSTER:
        surname = player.split(". ")[-1]
        if player not in involved and surname not in involved_surnames and re.search(rf"\b{re.escape(surname)}\b", text):
            return False
    total, extra = f["runs"]["total"], f.get("extraType")
    if f.get("wicket"):
        return bool(WICKET_WORDS.search(text))
    if f.get("isSix"):
        return bool(SIX_WORDS.search(text))
    if f.get("isFour"):
        return bool(FOUR_WORDS.search(text))
    if extra == "wide" and not re.search(r"\bwide\b", text, re.I):
        return False
    if extra == "noball" and not re.search(r"no.?ball|free hit|overstep", text, re.I):
        return False
    if total == 0 or (extra is None and total < 4):
        return not BIG_WORDS.search(text)
    return True


# ---- templates: used when the AI is off, slow, out of budget or wrong ----------
def _s(name: str) -> str:
    return name.split(". ")[-1]


def template_line(f: dict, rng: random.Random | None = None) -> str:
    rng = rng or random.Random(f"{f['label']}{f['batter']}{f['bowler']}")
    bat, bowl = _s(f["batter"]), _s(f["bowler"])
    shot = f.get("shot") or ""
    extra, total = f.get("extraType"), f["runs"]["total"]
    if f.get("wicket"):
        w = f["wicket"]
        kind = w["kind"]
        if kind == "caught":
            who = "the bowler" if w.get("fielder") == f["bowler"] else _s(w["fielder"])
            return rng.choice([f"Out! {bat} goes for it and {who} takes the catch.",
                               f"Caught! {bat} finds {who}, and {bowl} has a wicket."])
        if kind == "bowled":
            return rng.choice([f"Bowled him! {bowl} hits the stumps and {bat} has to go.",
                               f"Bowled! {bat} misses and {bowl} knocks back the stumps."])
        if kind == "lbw":
            return f"Out lbw! {bowl} traps {bat} in front."
        if kind == "stumped":
            return f"Stumped! {bat} charges, misses, and {_s(w['fielder'])} does the rest."
        return f"Run out! {bat} goes for a risky run and does not make it."
    if extra == "wide":
        return rng.choice([f"Wide from {bowl}, down the leg side.", f"{bowl} strays and it is called a wide."])
    if extra == "noball":
        if f.get("isSix"):
            return f"No-ball from {bowl}, and {bat} hits it for six!"
        if f.get("isFour"):
            return f"No-ball from {bowl}, and {bat} hits it for four."
        return f"No-ball! {bowl} oversteps." + (f" {bat} gets {f['runs']['bat']} as well." if f["runs"]["bat"] else "")
    if extra in ("legbye", "bye"):
        kind = "leg bye" if extra == "legbye" else "bye"
        return f"{bat} misses it and they run a {kind}." if f["runs"]["extras"] < 4 else f"Through to the fence for {kind}s."
    if f.get("isSix"):
        return rng.choice([f"Six! {bat} launches {bowl} into the stands with a {shot}.",
                           f"Massive hit from {bat}, all the way for six."])
    if f.get("isFour"):
        return rng.choice([f"Four! A crisp {shot} from {bat}.", f"{bat} finds the gap, and that is a boundary."])
    if total == 0:
        # The app already shows "Bowler to Batter, no run" above this line, so say what happened.
        dot = {
            "defended": f"{bat} gets forward and defends.",
            "beaten outside off": f"Beaten! {bat} reaches outside off and misses.",
            "left alone": f"{bat} leaves it alone outside off.",
            "straight to cover": f"{bat} drives, but straight to cover.",
            "blocked back to the bowler": f"{bat} blocks it back to {bowl}.",
        }.get(shot, f"{bat} cannot get it away.")
        return rng.choice([dot, f"Good ball from {bowl}. {bat} cannot get it away."])
    word = {1: "a single", 2: "two runs", 3: "three runs"}.get(total, f"{total} runs")
    return f"{bat} {shot}, {word}." if shot else f"{bat} takes {word}."


async def generate(llm: LLM, facts: list[dict]) -> list[tuple[str, str]]:
    """Lines for a list of balls: (text, "ai") where possible, else (text, "template")."""
    lines = [(template_line(f), "template") for f in facts]
    if not facts or not llm.enabled:
        return lines
    payload = json.dumps([prompt_item(i, f) for i, f in enumerate(facts)], separators=(",", ":"))
    reply = await llm.complete_json("commentary", SYSTEM, payload, max_tokens=60 + 40 * len(facts), temperature=0.7)
    if not reply or not isinstance(reply.get("lines"), list):
        return lines
    for item in reply["lines"]:
        try:
            i, text = int(item["i"]), str(item["text"]).strip()
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= i < len(facts) and check_line(text, facts[i]):
            lines[i] = (text, "ai")
    return lines
