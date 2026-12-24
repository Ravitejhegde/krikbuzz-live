"""A small client for any OpenAI-compatible chat API (Gemini, Groq, OpenRouter...).

Every feature that uses the LLM must cope with `None` coming back: no key,
daily budget used up, provider down or too slow. Each one then falls back to
a version without AI, so the live match never depends on the LLM.
"""

from __future__ import annotations

import json
import logging
import os
import re

import asyncpg
import httpx

from .config import settings

log = logging.getLogger("krikbuzz.llm")


class LLM:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool
        self.client = httpx.AsyncClient(timeout=settings.llm_timeout)
        self.json_mode = os.getenv("LLM_JSON_MODE", "1") == "1"
        self.extra_body = json.loads(os.getenv("LLM_EXTRA_BODY", "{}") or "{}")

    @property
    def enabled(self) -> bool:
        return settings.llm_enabled

    async def _spend(self, feature: str) -> bool:
        """Count one call against today's budget for this feature, if any is left."""
        limit = settings.llm_limits.get(feature, 50)
        row = await self.pool.fetchrow(
            """insert into llm_usage (day, feature, calls) values (current_date, $1, 1)
               on conflict (day, feature) do update set calls = llm_usage.calls + 1
               where llm_usage.calls < $2
               returning calls""",
            feature, limit,
        )
        return row is not None

    async def _failed(self, feature: str) -> None:
        await self.pool.execute(
            """insert into llm_usage (day, feature, failures) values (current_date, $1, 1)
               on conflict (day, feature) do update set failures = llm_usage.failures + 1""",
            feature,
        )

    async def complete(self, feature: str, system: str, user: str, *, max_tokens: int = 600,
                       temperature: float = 0.3, timeout: float | None = None) -> str | None:
        if not self.enabled:
            return None
        try:
            if not await self._spend(feature):
                log.info("llm budget for %s used up today", feature)
                return None
        except Exception:
            log.exception("could not check llm budget")
            return None
        body = {
            "model": settings.llm_model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature,
            "max_tokens": max_tokens,
            **self.extra_body,
        }
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        url = settings.llm_base_url.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {settings.llm_api_key}"}
        try:
            r = await self.client.post(url, json=body, headers=headers, timeout=timeout or settings.llm_timeout)
            if r.status_code == 400 and "response_format" in r.text and self.json_mode:
                # Some providers do not support JSON mode. Ask without it from now on.
                self.json_mode = False
                body.pop("response_format", None)
                r = await self.client.post(url, json=body, headers=headers, timeout=timeout or settings.llm_timeout)
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"] or None
        except Exception as exc:
            # Some errors quote the request header, key and all. Keep the key out of the log.
            msg = str(exc)
            if settings.llm_api_key:
                msg = msg.replace(settings.llm_api_key, "[key]")
            log.warning("llm call for %s failed: %s", feature, msg[:200])
            try:
                await self._failed(feature)
            except Exception:
                pass
            return None

    async def complete_json(self, feature: str, system: str, user: str, **kw) -> dict | None:
        text = await self.complete(feature, system, user, **kw)
        return parse_json(text) if text else None

    async def close(self) -> None:
        await self.client.aclose()


def parse_json(text: str) -> dict | None:
    """Read a JSON object out of a reply, even if it is wrapped in ``` fences."""
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None
