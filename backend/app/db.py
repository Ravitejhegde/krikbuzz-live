"""Postgres connection pool, schema setup and seed data."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg

from .config import settings

log = logging.getLogger("krikbuzz.db")

MIGRATION_LOCK = 4_242_001  # advisory lock id: only one instance migrates at a time

MATCHES = [
    # (id, title, mode). "demo" is the always-live match the brief asks for.
    ("demo", "Krikbuzz Live demo match", "auto"),
    # "manual" moves only when an admin calls /simulate. Tests and the
    # walkthrough use it, because nothing changes under your feet.
    ("manual", "Practice match (moves on admin request)", "manual"),
]


async def _init_conn(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


def _where(dsn: str) -> str:
    """user@host:port/database from a connection URL, never the password."""
    try:
        u = urlsplit(dsn)
        user = u.username or os.getenv("PGUSER") or "postgres"
        host, port = u.hostname or "localhost", u.port or 5432
        db = u.path.lstrip("/") or os.getenv("PGDATABASE") or user
        return f"{user}@{host}:{port}/{db}"
    except ValueError:
        return "the server in DATABASE_URL (the URL itself looks broken: write @ # % in the password as %40 %23 %25)"


async def create_pool(dsn: str | None = None, **kw) -> asyncpg.Pool:
    dsn = dsn or settings.database_url
    # Turn the usual first-run mistakes into one plain sentence instead of a long traceback.
    try:
        return await asyncpg.create_pool(
            dsn,
            min_size=kw.pop("min_size", settings.db_pool_min),
            max_size=kw.pop("max_size", settings.db_pool_max),
            init=_init_conn,
            command_timeout=10,
            **kw,
        )
    except asyncpg.InvalidPasswordError:
        raise RuntimeError(
            f"Postgres refused the password for {_where(dsn)}. Set PGPASSWORD to the password you chose "
            "when you installed Postgres, and leave the password out of DATABASE_URL.") from None
    except asyncpg.InvalidAuthorizationSpecificationError:
        raise RuntimeError(f"Postgres has no user for {_where(dsn)}. Check the user name in DATABASE_URL.") from None
    except asyncpg.InvalidCatalogNameError:
        raise RuntimeError(
            f"The database in {_where(dsn)} does not exist. Create it, or point DATABASE_URL at the "
            "built-in 'postgres' database.") from None
    except OSError as e:
        raise RuntimeError(
            f"Could not reach Postgres at {_where(dsn)} ({e.strerror or type(e).__name__}). "
            "Is it running, and on that port?") from None


async def prune_old_runs(pool: asyncpg.Pool, match_id: str, current_run: int, keep_runs: int) -> int:
    """Delete balls, predictions and summaries of matches older than the last
    `keep_runs`, and chat older than a day. Returns how many balls went."""
    if keep_runs <= 0 or current_run <= keep_runs:
        return 0
    cutoff = current_run - keep_runs
    async with pool.acquire() as con, con.transaction():
        gone = await con.execute("delete from balls where match_id = $1 and run <= $2", match_id, cutoff)
        await con.execute("delete from predictions where match_id = $1 and run <= $2", match_id, cutoff)
        await con.execute("delete from innings_summaries where match_id = $1 and run <= $2", match_id, cutoff)
        await con.execute("delete from chat_messages where match_id = $1 and created_at < now() - interval '1 day'",
                          match_id)
        await con.execute("delete from login_failures where at < now() - interval '1 day'")
    return int(gone.split()[-1])


async def migrate(pool: asyncpg.Pool) -> None:
    sql = (Path(__file__).parent / "schema.sql").read_text()
    async with pool.acquire() as con:
        await con.execute("select pg_advisory_lock($1)", MIGRATION_LOCK)
        try:
            await con.execute(sql)
            for mid, title, mode in MATCHES:
                await con.execute(
                    "insert into matches (id, title, mode) values ($1, $2, $3) on conflict (id) do nothing",
                    mid, title, mode,
                )
        finally:
            await con.execute("select pg_advisory_unlock($1)", MIGRATION_LOCK)


async def seed_users(pool: asyncpg.Pool) -> None:
    """Create the admin and demo fan logins listed in the README, once."""
    from .auth import hash_password  # imported here to avoid a cycle

    for email, name, password, role in (
        (settings.admin_email, "Admin", settings.admin_password, "admin"),
        (settings.demo_fan_email, "Demo Fan", settings.demo_fan_password, "fan"),
    ):
        if not email or not password:
            continue
        exists = await pool.fetchval("select 1 from users where email = $1", email.lower())
        if exists:
            # Keep the role right even if someone changed it by hand.
            await pool.execute("update users set role = $2 where email = $1", email.lower(), role)
            continue
        await pool.execute(
            "insert into users (email, name, password_hash, role) values ($1, $2, $3, $4) "
            "on conflict (email) do nothing",
            email.lower(), name, await hash_password(password), role,
        )
