"""Quota and credit accounting.

Two rules keep this honest:

* A card that is only a PLAN costs nothing — it is not a tradeable signal.
* A deduction is refunded if the call fails, so a failure never burns quota
  (and a success is never free).

Async model routes charge through ``charged``: the debit is committed in its own
short transaction *before* the long model await, and refunded on exception. Holding
the shared usage-row lock across a 20 s await deadlocked the event loop when the
Terminal fired two paid calls at once.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, cast

from sqlalchemy import or_, update
from sqlalchemy.orm import Session as DBSession

from app.core.config import limits_for
from app.core.config import settings as cfg
from app.core.db import SessionLocal
from app.core.deps import usage_for
from app.core.errors import ApiError
from app.models import UsageDaily, User


@dataclass
class Snapshot:
    day: str
    signals_used: int
    signals_limit: int
    signals_left: int
    credits_used: int
    credits_limit: int
    credits_left: int
    credits_bonus: int
    analyzer_used: int
    analyzer_limit: int
    shots_used: int
    shots_limit: int

    def as_dict(self) -> dict:
        return {
            "day": self.day,
            "signals": {"used": self.signals_used, "limit": self.signals_limit, "left": self.signals_left},
            "credits": {
                "used": self.credits_used,
                "limit": self.credits_limit,
                "left": self.credits_left,
                "bonus": self.credits_bonus,
            },
            "analyzer": {
                "used": self.analyzer_used,
                "limit": self.analyzer_limit,
                "left": max(0, self.analyzer_limit - self.analyzer_used),
            },
            "shots": {"used": self.shots_used, "limit": self.shots_limit},
        }


def snapshot(db: DBSession, user: User) -> Snapshot:
    row = usage_for(db, user)
    limits = limits_for(user)
    bonus = max(0, int(getattr(row, "credits_bonus", 0) or 0))
    credit_limit = limits.chat_credits_per_day + bonus
    return Snapshot(
        day=row.day,
        signals_used=row.signals_used,
        signals_limit=limits.signals_per_day,
        signals_left=max(0, limits.signals_per_day - row.signals_used),
        credits_used=row.credits_used,
        credits_limit=credit_limit,
        credits_left=max(0, credit_limit - row.credits_used),
        credits_bonus=bonus,
        analyzer_used=row.analyzer_used,
        analyzer_limit=limits.analyzer_per_day,
        shots_used=row.shots_used,
        shots_limit=limits.analyzer_shots_per_day,
    )


def charge_credits(db: DBSession, user: User, amount: int, reason: str) -> Snapshot:
    """Debit AI credits with an atomic check-and-debit (F-16).

    The WHERE clause re-reads the committed balance under the row lock, so two
    concurrent charges cannot both pass on the same credits. The old
    read-check-write lost a debit when both callers read the same starting value.
    """
    limits = limits_for(user)
    row = usage_for(db, user)
    total_limit = limits.chat_credits_per_day + max(0, int(getattr(row, "credits_bonus", 0) or 0))
    debit = cast(
        Any,
        db.execute(
            update(UsageDaily)
        .where(
            UsageDaily.user_id == row.user_id,
            UsageDaily.day == row.day,
            UsageDaily.credits_used + amount <= total_limit,
        )
            .values(credits_used=UsageDaily.credits_used + amount)
        ),
    )
    if debit.rowcount != 1:
        db.refresh(row)  # the committed balance, for the error detail
        raise ApiError(
            "quota_exceeded",
            f"Not enough AI credits for {reason}.",
            {"needed": amount, "left": max(0, total_limit - row.credits_used)},
        )
    db.expire(row)
    db.flush()
    return snapshot(db, user)


def _charge_short(user_id: str, plan: str, amount: int, reason: str) -> Snapshot:
    """Debit credits in a short transaction of its own and commit before any await."""
    with SessionLocal() as ledger:
        actor = SimpleNamespace(id=user_id, plan=plan)
        note = charge_credits(ledger, actor, amount, reason)  # type: ignore[arg-type]
        ledger.commit()
        return note


def _refund_short(user_id: str, day: str, amount: int) -> None:
    with SessionLocal() as ledger:
        row = ledger.get(UsageDaily, {"user_id": user_id, "day": day})
        if row is not None:
            row.credits_used = max(0, row.credits_used - max(0, amount))
            ledger.commit()


@asynccontextmanager
async def charged_amount(
    db: DBSession,
    user: User | None,
    amount: int,
    reason: str,
) -> AsyncIterator[Snapshot | None]:
    """Charge in a short committed transaction; refund if the request fails."""
    if user is None:
        yield None
        return
    amount = max(0, int(amount))
    if amount == 0:
        yield await asyncio.to_thread(snapshot, db, user)
        return
    note = await asyncio.to_thread(_charge_short, user.id, user.plan, amount, reason)
    try:
        yield note
    except BaseException:
        with suppress(Exception):  # a refund failure must not hide the original error
            await asyncio.to_thread(_refund_short, user.id, note.day, amount)
        raise


@asynccontextmanager
async def charged(db: DBSession, user: User | None, kind: str) -> AsyncIterator[Snapshot | None]:
    """Async route wrapper for ``spend``: short debit, refund on exception."""
    if user is None:
        yield None
        return
    amount = int(getattr(cfg, f"credit_{kind}", 0) or 0)
    reason = CREDIT_KINDS.get(kind, kind.replace("_", " "))
    async with charged_amount(db, user, amount, reason) as note:
        yield note


def consume_signal(db: DBSession, user: User, key: str | None = None) -> Snapshot:
    """Spend one of the plan's daily signals.

    ``key`` identifies the read being paid for (``symbol:timeframe:as_of``). Pressing
    Analyze twice on the same closed bar is a refresh, not a second signal, so the
    second call is free — otherwise a nervous trader would burn the day's quota
    re-reading one chart.
    """
    limits = limits_for(user)
    row = usage_for(db, user)
    if key and row.last_signal_key == key:
        return snapshot(db, user)
    # F-16: atomic check-and-spend — the same bar cannot be paid twice by two
    # concurrent refreshes, and the daily cap cannot be overshot.
    conditions = [
        UsageDaily.user_id == row.user_id,
        UsageDaily.day == row.day,
        UsageDaily.signals_used < limits.signals_per_day,
    ]
    if key:
        conditions.append(or_(UsageDaily.last_signal_key.is_(None), UsageDaily.last_signal_key != key))
    values: dict[str, object] = {"signals_used": UsageDaily.signals_used + 1}
    if key:
        values["last_signal_key"] = key
    spent = cast(Any, db.execute(update(UsageDaily).where(*conditions).values(**values)))
    if spent.rowcount != 1:
        db.refresh(row)
        if key and row.last_signal_key == key:
            return snapshot(db, user)  # the refresh that won the race paid for this bar
        raise ApiError(
            "quota_exceeded",
            "You have reached your plan's daily signal limit.",
            {
                "limit": limits.signals_per_day,
                "used": row.signals_used,
                "reason": "signal_limit",
            },
        )
    db.expire(row)
    db.flush()
    return snapshot(db, user)


#: Which config value prices each metered call.
CREDIT_KINDS: dict[str, str] = {
    "desk_analyze": "a written desk read",
    "panel": "the deep panel",
    "agent_scan": "a six-agent scan",
    "best_setup": "a best-setup scan",
    "news_read": "a news read",
    "event_read": "an event read",
    "zone_explain": "a zone read",
    "analyzer_read": "a chart read",
    "chart_snap": "a chart snap",
    "question": "a question",
    "indicator_ask": "a QRA1.0 question",
}


def spend(db: DBSession, user: User | None, kind: str) -> Snapshot | None:
    """Charge one metered call to a signed-in plan; anonymous callers are not charged.

    Anonymous traffic is throttled per IP instead (``desk_ai._allow``), so this is
    the half of the rule the plan system owns: a signed-in account can never call a
    paid model past its daily allowance, whatever route it uses.
    """
    if user is None:
        return None
    amount = int(getattr(cfg, f"credit_{kind}", 0) or 0)
    if amount <= 0:
        return snapshot(db, user)
    return charge_credits(db, user, amount, CREDIT_KINDS.get(kind, kind.replace("_", " ")))


def consume_analyzer_read(db: DBSession, user: User) -> Snapshot:
    limits = limits_for(user)
    row = usage_for(db, user)
    if limits.analyzer_per_day == 0:
        raise ApiError("forbidden", "Chart Analyzer is not included in your plan.", {"plan": user.plan})
    # F-16: atomic check-and-spend.
    spent = cast(
        Any,
        db.execute(
            update(UsageDaily)
            .where(
                UsageDaily.user_id == row.user_id,
                UsageDaily.day == row.day,
                UsageDaily.analyzer_used < limits.analyzer_per_day,
            )
            .values(analyzer_used=UsageDaily.analyzer_used + 1)
        ),
    )
    if spent.rowcount != 1:
        db.refresh(row)
        raise ApiError(
            "quota_exceeded",
            "No reads left · resets midnight GMT+7",
            {"limit": limits.analyzer_per_day, "used": row.analyzer_used},
        )
    db.expire(row)
    db.flush()
    return snapshot(db, user)


def consume_screenshot(db: DBSession, user: User) -> Snapshot:
    limits = limits_for(user)
    row = usage_for(db, user)
    # F-16: atomic check-and-spend.
    spent = cast(
        Any,
        db.execute(
            update(UsageDaily)
            .where(
                UsageDaily.user_id == row.user_id,
                UsageDaily.day == row.day,
                UsageDaily.shots_used < limits.analyzer_shots_per_day,
            )
            .values(shots_used=UsageDaily.shots_used + 1)
        ),
    )
    if spent.rowcount != 1:
        db.refresh(row)
        raise ApiError(
            "quota_exceeded", "Screenshot limit reached for today.", {"limit": limits.analyzer_shots_per_day}
        )
    db.expire(row)
    db.flush()
    return snapshot(db, user)


def reset_if_needed(row: UsageDaily, at_day: str) -> None:
    """Kept for completeness: rows are keyed by day, so no reset write is needed."""
    if row.day != at_day:
        row.day = at_day
        row.signals_used = 0
        row.credits_used = 0
        row.analyzer_used = 0
        row.shots_used = 0


def check_recheck_allowance(card_rechecks: int, limit: int) -> None:
    if card_rechecks >= limit:
        raise ApiError(
            "quota_exceeded",
            "Today's automatic re-checks are used up. Open the Terminal and run Analyze at that level.",
            {"used": card_rechecks, "limit": limit},
        )
