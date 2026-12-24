"""The AI code paths, against a fake provider: good replies, bad replies, outages."""

import json

import httpx
import pytest

from app import ask, commentary, moderation
from app.config import Settings, settings
from app.llm import LLM, parse_json

from .test_engine import play_full_innings


class FakePool:
    """Stands in for Postgres in the budget check."""

    def __init__(self, budget_left=True):
        self.budget_left = budget_left
        self.calls = 0

    async def fetchrow(self, *_):
        self.calls += 1
        return {"calls": self.calls} if self.budget_left else None

    async def execute(self, *_):
        return None


@pytest.fixture
def ai_on():
    object.__setattr__(settings, "llm_api_key", "test-key")
    yield
    object.__setattr__(settings, "llm_api_key", "")


def fake_llm(reply, status=200, budget_left=True, seen=None):
    llm = LLM(FakePool(budget_left))

    def handler(request: httpx.Request):
        body = json.loads(request.content)
        if seen is not None:
            seen.append(body)
        content = reply(body) if callable(reply) else reply
        if status != 200:
            return httpx.Response(status, text=content if isinstance(content, str) else "error")
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    llm.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return llm


def test_parse_json_handles_fences():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json("no json here") is None


async def test_commentary_keeps_good_lines_and_replaces_bad_ones(ai_on):
    _, balls = play_full_innings(11)
    facts = balls[:6]

    def reply(body):
        items = json.loads(body["messages"][1]["content"])
        lines = []
        for it in items:
            if it["i"] == 2:  # this one invents a number
                lines.append({"i": 2, "text": f"{it['batter']} brings up his 1000th run!"})
            else:
                lines.append({"i": it["i"], "text": "x"})
        return json.dumps({"lines": lines})

    llm = fake_llm(reply)
    out = await commentary.generate(llm, facts)
    assert len(out) == 6
    assert out[2][1] == "template", "a line with an invented number must be replaced"
    assert all(src in ("ai", "template") for _, src in out)


async def test_commentary_uses_ai_lines_that_pass(ai_on):
    _, balls = play_full_innings(12)
    facts = [b for b in balls if b["runs"]["total"] == 0 and not b["wicket"] and not b["extraType"]][:3]

    def reply(body):
        items = json.loads(body["messages"][1]["content"])
        return json.dumps({"lines": [{"i": it["i"], "text": f"{it['bowler'].split('. ')[1]} keeps it tight, no run."}
                                     for it in items]})

    out = await commentary.generate(fake_llm(reply), facts)
    assert [src for _, src in out] == ["ai"] * 3


async def test_commentary_falls_back_when_provider_fails(ai_on):
    _, balls = play_full_innings(13)
    out = await commentary.generate(fake_llm("boom", status=500), balls[:4])
    assert [src for _, src in out] == ["template"] * 4


async def test_budget_used_up_means_no_call(ai_on):
    seen = []
    llm = fake_llm('{"lines": []}', budget_left=False, seen=seen)
    assert await llm.complete("commentary", "s", "u") is None
    assert seen == []


async def test_json_mode_is_dropped_if_provider_rejects_it(ai_on):
    seen = []

    def reply(body):
        return "ok"

    llm = LLM(FakePool())

    def handler(request):
        body = json.loads(request.content)
        seen.append(body)
        if "response_format" in body:
            return httpx.Response(400, text="response_format is not supported")
        return httpx.Response(200, json={"choices": [{"message": {"content": "{\"x\": 1}"}}]})

    llm.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert await llm.complete_json("ask", "s", "u") == {"x": 1}
    assert "response_format" in seen[0] and "response_format" not in seen[1]


async def test_ai_router_can_only_pick_known_intents(ai_on):
    players = ["K. Iyer", "S. Rao"]
    good = fake_llm('{"intent": "batter", "player": "K. Iyer", "over": null}')
    assert (await ask.route_by_ai(good, "how's iyer going", players))["intent"] == "batter"
    made_up = fake_llm('{"intent": "write_a_poem", "player": null}')
    assert await ask.route_by_ai(made_up, "write a poem", players) is None
    unknown_player = fake_llm('{"intent": "batter", "player": "Virat Kohli"}')
    assert (await ask.route_by_ai(unknown_player, "kohli?", players))["intent"] == "unsupported"


async def test_ai_moderation_blocks_and_fails_open(ai_on):
    blocked = await moderation.moderate(fake_llm('{"block": true, "reason": "harassment"}'), "go back to your village")
    assert not blocked.allowed and blocked.by == "ai"
    down = await moderation.moderate(fake_llm("x", status=503), "nice batting")
    assert down.allowed
    rules_first = await moderation.moderate(fake_llm('{"block": false}'), "you are an idiot")
    assert not rules_first.allowed and rules_first.by == "rules"


def test_settings_trim_pasted_llm_values(monkeypatch):
    # A key pasted into the hosting dashboard with a line break made every AI call fail.
    monkeypatch.setenv("LLM_API_KEY", "  sk-test-key\n")
    monkeypatch.setenv("LLM_MODEL", "some/model:free \n")
    monkeypatch.setenv("LLM_BASE_URL", " https://example.test/api/v1\n")
    s = Settings()
    assert s.llm_api_key == "sk-test-key"
    assert s.llm_model == "some/model:free"
    assert s.llm_base_url == "https://example.test/api/v1"


async def test_failed_call_never_logs_the_key(ai_on, caplog):
    llm = LLM(FakePool())

    def handler(request):
        # The error for a bad header quotes the whole header, key included.
        raise RuntimeError(f"Illegal header value b'{request.headers['authorization']} '")

    llm.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with caplog.at_level("WARNING", logger="krikbuzz.llm"):
        assert await llm.complete("commentary", "s", "u") is None
    assert "test-key" not in caplog.text
    assert "Bearer [key]" in caplog.text
