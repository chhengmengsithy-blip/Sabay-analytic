"""Request-scoped dependencies: the caller, their plan limits, and their usage row."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession

from app.core.config import PLAN_LIMITS, PlanLimits, settings
from app.core.db import SessionLocal, get_db
from app.core.errors import ApiError
from app.core.security import token_hash
from app.core.timeutil import day_key, now_ms
from app.models import AuthSession, UsageDaily, User, UserSettings

DB = Annotated[DBSession, Depends(get_db)]


def _token_from(request: Request, authorization: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return request.cookies.get(settings.cookie_name)


def load_user(db: DBSession, token: str | None) -> User | None:
    if not token:
        return None
    # One round trip instead of two: against a remote database (Neon) every
    # extra query adds a full network latency to every authenticated request.
    user = db.scalars(
        select(User)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(
            AuthSession.token_hash == token_hash(token),
            AuthSession.expires_at > now_ms(),
            User.deleted_at.is_(None),
        )
        .limit(1)
    ).first()
    return user


# Both dependencies are plain ``def`` so FastAPI runs them in the threadpool:
# an async dependency that executes a sync SQLAlchemy lookup would block the
# event loop (and every other user's request) for the duration of the query.
def optional_user(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> User | None:
    token = _token_from(request, authorization)
    if not token:
        # Public reads (quotes, pulse, news) with no session must not open a DB
        # connection at all — under load those connections are the scarce thing.
        return None
    db = SessionLocal()
    try:
        return load_user(db, token)
    finally:
        db.close()


def current_user(
    db: DB,
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    user = load_user(db, _token_from(request, authorization))
    if user is None:
        raise ApiError("unauthorized", "Sign in to use the desk.")
    return user


CurrentUser = Annotated[User, Depends(current_user)]
OptionalUser = Annotated[User | None, Depends(optional_user)]


def limits_for_user(user: User) -> PlanLimits:
    return PLAN_LIMITS.get(user.plan, PLAN_LIMITS["free"])


def _create_if_missing(db: DBSession, model: type, values: dict, keys: list[str]) -> None:
    """Insert a row, ignoring a concurrent request that inserted the same key.

    Page loads fire several API calls at once; two of them could both see no
    usage row for a user/day and race to insert it. On PostgreSQL the loser used
    to raise a UniqueViolation (HTTP 500). ``ON CONFLICT DO NOTHING`` makes the
    create idempotent; SQLite (tests/dev) gets the same statement, and other
    dialects fall back to a savepoint.
    """
    dialect = db.get_bind().dialect.name
    dialect_insert: Any
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
        dialect_insert = insert
    else:
        try:
            with db.begin_nested():
                db.add(model(**values))
                db.flush()
        except IntegrityError:
            pass
        return
    stmt = dialect_insert(model).values(**values).on_conflict_do_nothing(index_elements=keys)
    db.execute(stmt)


def _usage_row(db: DBSession, user_id: str, day: str) -> UsageDaily | None:
    return db.get(UsageDaily, {"user_id": user_id, "day": day})


def usage_for(db: DBSession, user: User, at_ms: int | None = None) -> UsageDaily:
    """Get-or-create today's counter row. Idempotent, so every call site can ask."""
    day = day_key(at_ms)
    row = _usage_row(db, user.id, day)
    if row is None:
        _create_if_missing(db, UsageDaily, {"user_id": user.id, "day": day}, ["user_id", "day"])
        row = _usage_row(db, user.id, day)
    assert row is not None  # the insert or a concurrent transaction created it
    return row


def settings_for(db: DBSession, user: User) -> UserSettings:
    row = db.get(UserSettings, user.id)
    if row is None:
        _create_if_missing(
            db,
            UserSettings,
            {"user_id": user.id, "updated_at": now_ms()},
            ["user_id"],
        )
        row = db.get(UserSettings, user.id)
    assert row is not None
    return row


def client_ip(request: Request) -> str:
    """The address to rate-limit on.

    Behind a proxy (Next/Vercel -> FastAPI) ``request.client.host`` is the proxy
    itself, so every caller shares one bucket. When ``SPT_TRUST_PROXY_HEADERS``
    is set, the last X-Forwarded-For entry — the one the trusted proxy appended —
    is the client address (F-08).
    """
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for") or ""
        parts = [part.strip() for part in forwarded.split(",") if part.strip()]
        if parts:
            return parts[-1][:64]
    return request.client.host if request.client else "local"


def rate_limit(bucket: dict[str, tuple[int, int]], key: str, limit: int, window_ms: int) -> None:
    """Tiny fixed-window limiter. Process-local by design: this app is one process."""
    if settings.env == "test":  # the suite would trip its own limiter
        return
    now = now_ms()
    if len(bucket) > 256:
        # Drop expired windows so random e-mail keys can never grow the map forever.
        for stale in [k for k, (_, reset_at) in bucket.items() if now >= reset_at]:
            bucket.pop(stale, None)
    count, reset_at = bucket.get(key, (0, now + window_ms))
    if now >= reset_at:
        bucket[key] = (1, now + window_ms)
        return
    if count >= limit:
        raise ApiError("rate_limited", "Too many requests — slow down for a moment.", {"retry_in_ms": reset_at - now})
    bucket[key] = (count + 1, reset_at)
