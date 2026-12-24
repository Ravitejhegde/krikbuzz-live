"""Settings, read once from environment variables. See .env.example."""

from __future__ import annotations

import os
import socket
from dataclasses import dataclass, field


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def _float(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


def _text(name: str, default: str = "") -> str:
    # A value pasted into a hosting dashboard can carry a stray space or line break,
    # and a key that ends in one makes every request header invalid.
    return os.getenv(name, default).strip()


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: os.getenv(
        "DATABASE_URL", "postgresql://postgres@localhost:5432/krikbuzz"))
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", ""))
    jwt_secret: str = field(default_factory=lambda: os.getenv("JWT_SECRET", "dev-only-secret-change-me"))
    token_days: int = field(default_factory=lambda: _int("TOKEN_DAYS", 7))
    instance_id: str = field(default_factory=lambda: os.getenv("INSTANCE_ID", socket.gethostname()))
    env: str = field(default_factory=lambda: os.getenv("APP_ENV", "dev"))

    admin_email: str = field(default_factory=lambda: os.getenv("ADMIN_EMAIL", "admin@krikbuzz.live"))
    admin_password: str = field(default_factory=lambda: os.getenv("ADMIN_PASSWORD", "admin-pass-123"))
    demo_fan_email: str = field(default_factory=lambda: os.getenv("DEMO_FAN_EMAIL", "fan@krikbuzz.live"))
    demo_fan_password: str = field(default_factory=lambda: os.getenv("DEMO_FAN_PASSWORD", "fan-pass-123"))

    # The simulator
    run_simulator: bool = field(default_factory=lambda: os.getenv("RUN_SIMULATOR", "1") == "1")
    ball_interval: float = field(default_factory=lambda: _float("BALL_INTERVAL_SECONDS", 2.5))
    innings_break: float = field(default_factory=lambda: _float("INNINGS_BREAK_SECONDS", 15))
    match_break: float = field(default_factory=lambda: _float("MATCH_BREAK_SECONDS", 20))
    overs_per_innings: int = field(default_factory=lambda: _int("OVERS_PER_INNINGS", 20))
    # Keep only the last N matches of each match id (0 keeps everything). A small
    # free server sets this so the always-live match cannot fill its disk.
    keep_runs: int = field(default_factory=lambda: _int("KEEP_RUNS", 0))
    # Database connections per app server. Each costs a Postgres process, so a
    # 512 MB host keeps this small.
    db_pool_min: int = field(default_factory=lambda: _int("DB_POOL_MIN", 2))
    db_pool_max: int = field(default_factory=lambda: _int("DB_POOL_MAX", 20))
    # Threads that hash passwords. One per CPU core is plenty; a host with a
    # fraction of a core does best with 1 (sign-ups then finish one by one).
    hash_threads: int = field(default_factory=lambda: _int("HASH_THREADS", 4))
    # A free host that sleeps when nobody visits (Render: after 15 minutes) can be kept
    # awake by the app visiting its own public address. Empty: no visits.
    keep_awake_url: str = field(default_factory=lambda: os.getenv("KEEP_AWAKE_URL", ""))
    keep_awake_seconds: float = field(default_factory=lambda: float(os.getenv("KEEP_AWAKE_SECONDS", "300")))
    # Wicket alerts (Web Push): the push services the server may send to (host or a
    # parent domain), and a contact the push services can reach, as VAPID asks.
    push_hosts: list = field(default_factory=lambda: [h.strip().lower() for h in os.getenv(
        "PUSH_HOSTS", "fcm.googleapis.com,push.services.mozilla.com,notify.windows.com,push.apple.com"
    ).split(",") if h.strip()])
    push_contact: str = field(default_factory=lambda: os.getenv("PUSH_CONTACT", "mailto:admin@krikbuzz.live"))

    # The WebSocket hub
    replay_max: int = field(default_factory=lambda: _int("REPLAY_MAX_BALLS", 2000))
    buffer_size: int = field(default_factory=lambda: _int("HUB_BUFFER_BALLS", 3000))
    heartbeat: float = field(default_factory=lambda: _float("HEARTBEAT_SECONDS", 3))
    send_timeout: float = field(default_factory=lambda: _float("SEND_TIMEOUT_SECONDS", 5))

    # Chat
    chat_limit: int = field(default_factory=lambda: _int("CHAT_LIMIT", 5))
    chat_window: float = field(default_factory=lambda: _float("CHAT_WINDOW_SECONDS", 10))

    # The LLM: any OpenAI-compatible API (Gemini, Groq, OpenRouter...)
    llm_base_url: str = field(default_factory=lambda: _text(
        "LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai"))
    llm_api_key: str = field(default_factory=lambda: _text("LLM_API_KEY"))
    llm_model: str = field(default_factory=lambda: _text("LLM_MODEL", "gemini-flash-lite-latest"))
    llm_timeout: float = field(default_factory=lambda: _float("LLM_TIMEOUT_SECONDS", 25))
    # Daily call limits per feature, shared by all instances (kept in Postgres).
    llm_limits: dict = field(default_factory=lambda: {
        "commentary": _int("LLM_LIMIT_COMMENTARY", 260),
        "summary": _int("LLM_LIMIT_SUMMARY", 40),
        "ask": _int("LLM_LIMIT_ASK", 100),
        "moderation": _int("LLM_LIMIT_MODERATION", 100),
    })

    static_dir: str = field(default_factory=lambda: os.getenv(
        "STATIC_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist")))

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_api_key)


settings = Settings()
