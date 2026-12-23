"""Passwords, tokens and the role checks used by every protected route."""

from __future__ import annotations

import random

import re
import time

import anyio
import bcrypt
import jwt
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from .config import settings
from .errors import ApiError

router = APIRouter(prefix="/api/auth", tags=["auth"])

# bcrypt is slow on purpose. It runs in worker threads, at most 4 at a time,
# so 50 people signing up at once cannot freeze the event loop that sends balls.
_hash_limiter = anyio.CapacityLimiter(4)
BCRYPT_ROUNDS = 10
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


async def hash_password(password: str) -> str:
    def work() -> str:
        return bcrypt.hashpw(password.encode(), bcrypt.gensalt(BCRYPT_ROUNDS)).decode()

    return await anyio.to_thread.run_sync(work, limiter=_hash_limiter)


async def check_password(password: str, hashed: str) -> bool:
    def work() -> bool:
        return bcrypt.checkpw(password.encode(), hashed.encode())

    return await anyio.to_thread.run_sync(work, limiter=_hash_limiter)


def make_token(user: dict) -> str:
    now = int(time.time())
    payload = {"sub": str(user["id"]), "name": user["name"], "role": user["role"],
               "iat": now, "exp": now + settings.token_days * 86400}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def public_user(row) -> dict:
    return {"id": row["id"], "email": row["email"], "name": row["name"], "role": row["role"]}


# ---- dependencies used by routes ----------------------------------------------
def optional_user(request: Request) -> dict | None:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return None
    try:
        payload = jwt.decode(header[7:].strip(), settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise ApiError(401, "Your sign-in has expired. Please sign in again.", "bad_token")
    return {"id": int(payload["sub"]), "name": payload["name"], "role": payload["role"]}


def current_user(user: dict | None = Depends(optional_user)) -> dict:
    if user is None:
        raise ApiError(401, "Sign in to do this.", "auth_required")
    return user


async def admin_user(request: Request, user: dict = Depends(current_user)) -> dict:
    # The role in a token could be old, so admin rights are checked in the database.
    role = await request.app.state.pool.fetchval("select role from users where id = $1", user["id"])
    if role != "admin":
        raise ApiError(403, "Only admins can do this.", "admin_only")
    return user


# ---- routes ------------------------------------------------------------------------
class SignupIn(BaseModel):
    email: str
    password: str
    name: str


class LoginIn(BaseModel):
    email: str
    password: str


@router.post("/signup", status_code=201)
async def signup(body: SignupIn, request: Request):
    email, name = body.email.strip().lower(), body.name.strip()
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise ApiError(400, "Enter a valid email address.", "bad_email")
    if not 8 <= len(body.password) <= 128:
        raise ApiError(400, "Use a password of 8 to 128 characters.", "bad_password")
    if not 1 <= len(name) <= 40:
        raise ApiError(400, "Enter a name of up to 40 characters.", "bad_name")
    # Any "role" sent by the client is ignored: new accounts are always fans.
    row = await request.app.state.pool.fetchrow(
        "insert into users (email, name, password_hash, role) values ($1, $2, $3, 'fan') "
        "on conflict (email) do nothing returning id, email, name, role",
        email, name, await hash_password(body.password),
    )
    if row is None:
        raise ApiError(409, "An account with this email already exists.", "email_taken")
    return {"token": make_token(row), "user": public_user(row)}


LOGIN_MAX_FAILURES = 5     # wrong passwords allowed...
LOGIN_WINDOW_SECONDS = 600  # ...in this many seconds, per email and IP


@router.post("/login")
async def login(body: LoginIn, request: Request):
    pool = request.app.state.pool
    email = body.email.strip().lower()
    ip = request.client.host if request.client else "?"
    # Guessing passwords: after 5 wrong ones in 10 minutes, stop checking for a
    # while. Checked before bcrypt, so guessing also cannot burn the server's CPU.
    fails, wait = await pool.fetchrow(
        """select count(*), ceil(extract(epoch from min(at) + make_interval(secs => $3) - now()))::int
           from login_failures where email = $1 and ip = $2 and at > now() - make_interval(secs => $3)""",
        email, ip, LOGIN_WINDOW_SECONDS)
    if fails >= LOGIN_MAX_FAILURES:
        wait = max(1, wait or 1)
        raise ApiError(429, f"Too many wrong passwords. Try again in {max(1, round(wait / 60))} min.",
                       "too_many_attempts", headers={"Retry-After": str(wait)}, retryAfter=wait)
    row = await pool.fetchrow("select id, email, name, role, password_hash from users where email = $1", email)
    # Same message either way, so the form does not reveal which emails exist.
    if row is None or not await check_password(body.password, row["password_hash"]):
        await pool.execute("insert into login_failures (email, ip) values ($1, $2)", email, ip)
        if random.random() < 0.02:
            await pool.execute("delete from login_failures where at < now() - interval '1 day'")
        raise ApiError(401, "Email or password is wrong.", "bad_login")
    await pool.execute("delete from login_failures where email = $1 and ip = $2", email, ip)
    return {"token": make_token(row), "user": public_user(row)}


@router.get("/me")
async def me(request: Request, user: dict = Depends(current_user)):
    row = await request.app.state.pool.fetchrow("select id, email, name, role from users where id = $1", user["id"])
    if row is None:
        raise ApiError(401, "This account no longer exists.", "no_user")
    return {"user": public_user(row)}
