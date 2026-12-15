"""Log in, and see who you are.

Wrong passwords are counted per username in Redis: after
``FAILED_LOGINS_ALLOWED`` failures within ``LOCKOUT_SECONDS``, that username
gets 429 until the window ends, so passwords cannot be guessed at the speed
the server answers. The count is kept for unknown usernames too, so a 429 does
not tell which usernames exist. A successful login clears it.
"""

import contextlib
import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from redis import Redis, RedisError

from onramp_scraper.api.deps import CurrentUser, SessionDep, SettingsDep
from onramp_scraper.api.routes.health import get_redis
from onramp_scraper.api.security import create_token
from onramp_scraper.passwords import verify_password
from onramp_scraper.storage.users import get_user

router = APIRouter(prefix="/auth", tags=["auth"])
log = logging.getLogger(__name__)

FAILED_LOGINS_ALLOWED = 10
LOCKOUT_SECONDS = 15 * 60


def _failures_key(username: str) -> str:
    return f"login:failed:{username.strip().lower()}"


def _locked_for(redis: Redis, username: str) -> int:
    """Seconds left on this username's lockout; 0 when it may try."""
    try:
        failures = int(redis.get(_failures_key(username)) or 0)
        return (
            max(int(redis.ttl(_failures_key(username))), 1)
            if failures >= FAILED_LOGINS_ALLOWED
            else 0
        )
    except RedisError:  # Redis down: logins still work, without the limit
        log.warning("login throttle unavailable: Redis did not answer")
        return 0


def _record_failure(redis: Redis, username: str) -> None:
    key = _failures_key(username)
    try:
        with redis.pipeline() as pipe:
            pipe.incr(key)
            pipe.expire(key, LOCKOUT_SECONDS, nx=True)  # the window starts at the first failure
            pipe.execute()
    except RedisError:
        log.warning("login throttle unavailable: Redis did not answer")


def _clear_failures(redis: Redis, username: str) -> None:
    with contextlib.suppress(RedisError):
        redis.delete(_failures_key(username))


class Token(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 (the OAuth2 token type, not a secret)
    expires_in: int  # seconds
    role: str


class Me(BaseModel):
    username: str
    role: str


@router.post("/token", response_model=Token)
def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    session: SessionDep,
    settings: SettingsDep,
    redis: Annotated[Redis, Depends(get_redis)],
) -> Token:
    """Exchange a username and password (form fields) for a bearer token.

    The same request is made by Swagger's "Authorize" button, the web UI and
    `curl -d username=... -d password=...`. 429 after too many wrong passwords
    for the username; try again after `Retry-After` seconds.
    """
    wait = _locked_for(redis, form.username)
    if wait:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed logins for this username: try again later",
            headers={"Retry-After": str(wait)},
        )
    user = get_user(session, form.username)
    if not verify_password(user.password_hash if user else None, form.password) or user is None:
        _record_failure(redis, form.username)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Wrong username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    _clear_failures(redis, form.username)
    token, lifetime = create_token(user.username, user.role, settings)
    return Token(access_token=token, expires_in=lifetime, role=user.role)


@router.get("/me", response_model=Me)
def me(user: CurrentUser) -> Me:
    """The logged-in user and role."""
    return Me(username=user.username, role=user.role)
