"""How balls and events look on the wire. One place, so every path agrees."""

from __future__ import annotations

import json
import time


def dumps(obj) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def now_ms() -> int:
    return int(time.time() * 1000)


def ball_message(data: dict, commentary: str | None, source: str | None) -> dict:
    """A stored ball plus its commentary, exactly as fans receive it."""
    return {**data, "commentary": commentary, "commentarySource": source}


BALL_COLUMNS = "data, commentary, commentary_source"


def row_to_ball(row) -> dict:
    return ball_message(row["data"], row["commentary"], row["commentary_source"])
