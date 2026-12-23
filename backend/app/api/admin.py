"""Desk admin: who is on which plan, and moving them between plans.

Guarded by ``User.is_admin`` rather than by plan, so a paying Premium customer
never inherits staff powers. Every mutation is written to the response so the
console can show exactly what changed.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import delete, func, or_, select

from app.core.config import PLAN_LIMITS, PLAN_ORDER, limits_for, normalise_plan
from app.core.deps import DB, CurrentUser, client_ip, usage_for
from app.core.errors import ApiError
from app.core.plans import plan_catalog
from app.core.timeutil import TZ, day_key, now_ms
from app.models import (
    AuthSession,
    Card,
    CreditRequest,
    Referral,
    Subscription,
    UsageDaily,
    User,
)
from app.schemas import AdminCreditDecisionIn, AdminUserPatch
from app.services import audit, usage

router = APIRouter(prefix="/admin", tags=["admin"])


def admin_user(user: CurrentUser) -> User:
    if not getattr(user, "is_admin", False):
        raise ApiError("forbidden", "Desk staff only.")
    return user


AdminUser = Annotated[User, Depends(admin_user)]


def _user_row(user: User, usage: UsageDaily | None) -> dict:
    plan = normalise_plan(user.plan)
    limits = limits_for(plan)
    expired = bool(
        user.plan_expires_at is not None and plan != "free" and user.plan_expires_at < now_ms()
    )
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "plan": plan,
        "plan_expires_at": user.plan_expires_at,
        "plan_expired": expired,
        "is_admin": bool(user.is_admin),
        "email_verified": bool(user.email_verified),
        "two_factor_enabled": bool(getattr(user, "two_factor_enabled", False)),
        "password_weak": bool(getattr(user, "password_weak", False)),
        "avatar": user.avatar,
        # Network identity for staff: first-seen address, latest sign-in address
        # and when it was last seen. Never included in public user payloads.
        "signup_ip": getattr(user, "signup_ip", None),
        "last_ip": getattr(user, "last_ip", None),
        "last_seen_at": getattr(user, "last_seen_at", None),
        "created_at": user.created_at,
        "usage": {
            "signals": usage.signals_used if usage else 0,
            "signals_limit": limits.signals_per_day,
            "analyzer": usage.analyzer_used if usage else 0,
            "analyzer_limit": limits.analyzer_per_day,
            "chat": usage.credits_used if usage else 0,
            "chat_limit": limits.chat_credits_per_day + (int(usage.credits_bonus or 0) if usage else 0),
            "chat_bonus": int(usage.credits_bonus or 0) if usage else 0,
        },
    }


@router.get("/overview")
def overview(admin: AdminUser, db: DB):
    by_plan = dict.fromkeys(PLAN_ORDER, 0)
    for plan, count in db.execute(
        select(User.plan, func.count(User.id)).where(User.deleted_at.is_(None)).group_by(User.plan)
    ):
        by_plan[normalise_plan(plan)] = by_plan.get(normalise_plan(plan), 0) + int(count)

    today = day_key(now_ms())
    signals_today = int(
        db.scalar(select(func.coalesce(func.sum(UsageDaily.signals_used), 0)).where(UsageDaily.day == today)) or 0
    )
    cards_today = int(
        db.scalar(select(func.count(Card.id)).where(Card.created_at >= now_ms() - 86_400_000)) or 0
    )
    paid = db.scalars(select(Subscription).where(Subscription.state == "paid")).all()
    revenue = sum(sub.amount for sub in paid)
    week_ago = now_ms() - 7 * 86_400_000
    new_traders = int(
        db.scalar(select(func.count(User.id)).where(User.deleted_at.is_(None), User.created_at >= week_ago)) or 0
    )
    expiring_soon = int(
        db.scalar(
            select(func.count(User.id)).where(
                User.deleted_at.is_(None),
                User.plan != "free",
                User.plan_expires_at.is_not(None),
                User.plan_expires_at >= now_ms(),
                User.plan_expires_at < now_ms() + 7 * 86_400_000,
            )
        )
        or 0
    )
    active_today = int(
        db.scalar(
            select(func.count(UsageDaily.user_id)).where(
                UsageDaily.day == today,
                or_(UsageDaily.signals_used > 0, UsageDaily.credits_used > 0, UsageDaily.analyzer_used > 0),
            )
        )
        or 0
    )

    # ── fourteen-day strips: signups and desk usage, one bucket per GMT+7 day ──
    now = now_ms()
    today_date = datetime.fromtimestamp(now / 1000, tz=TZ).date()
    days = [(today_date - timedelta(days=offset)).isoformat() for offset in range(13, -1, -1)]
    window_start_ms = int(
        datetime(today_date.year, today_date.month, today_date.day, tzinfo=TZ).timestamp() * 1000
        - 13 * 86_400_000
    )
    signups_by_day = dict.fromkeys(days, 0)
    for created_at in db.scalars(
        select(User.created_at).where(User.deleted_at.is_(None), User.created_at >= window_start_ms)
    ):
        key = day_key(int(created_at))
        if key in signups_by_day:
            signups_by_day[key] += 1
    signups_14d = [{"day": day, "count": signups_by_day[day]} for day in days]

    usage_by_day = {
        str(day): (int(signals or 0), int(analyzer or 0), int(credits or 0))
        for day, signals, analyzer, credits in db.execute(
            select(
                UsageDaily.day,
                func.coalesce(func.sum(UsageDaily.signals_used), 0),
                func.coalesce(func.sum(UsageDaily.analyzer_used), 0),
                func.coalesce(func.sum(UsageDaily.credits_used), 0),
            )
            .where(UsageDaily.day >= days[0])
            .group_by(UsageDaily.day)
        ).all()
    }
    active_by_day = {
        str(day): int(count or 0)
        for day, count in db.execute(
            select(UsageDaily.day, func.count(UsageDaily.user_id))
            .where(
                UsageDaily.day >= days[0],
                or_(UsageDaily.signals_used > 0, UsageDaily.credits_used > 0, UsageDaily.analyzer_used > 0),
            )
            .group_by(UsageDaily.day)
        ).all()
    }
    activity_14d = [
        {
            "day": day,
            "signals": usage_by_day.get(day, (0, 0, 0))[0],
            "analyzer": usage_by_day.get(day, (0, 0, 0))[1],
            "credits": usage_by_day.get(day, (0, 0, 0))[2],
            "active": active_by_day.get(day, 0),
        }
        for day in days
    ]

    # ── who ends this week, in the order they end ──
    expiring_rows = db.scalars(
        select(User)
        .where(
            User.deleted_at.is_(None),
            User.plan != "free",
            User.plan_expires_at.is_not(None),
            User.plan_expires_at >= now,
            User.plan_expires_at < now + 7 * 86_400_000,
        )
        .order_by(User.plan_expires_at.asc())
        .limit(10)
    ).all()
    expiring = [
        {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "plan": normalise_plan(user.plan),
            "plan_expires_at": user.plan_expires_at,
        }
        for user in expiring_rows
    ]

    revenue_by_plan = dict.fromkeys(PLAN_ORDER, 0.0)
    for sub in paid:
        revenue_by_plan[normalise_plan(sub.plan)] = round(
            revenue_by_plan.get(normalise_plan(sub.plan), 0.0) + (sub.amount or 0), 2
        )

    staff_count = int(
        db.scalar(select(func.count(User.id)).where(User.deleted_at.is_(None), User.is_admin.is_(True))) or 0
    )
    pending_credit_requests = int(
        db.scalar(select(func.count(CreditRequest.id)).where(CreditRequest.status == "pending")) or 0
    )
    day_start_ms = int(
        datetime(today_date.year, today_date.month, today_date.day, tzinfo=TZ).timestamp() * 1000
    )
    credit_requests_today = int(
        db.scalar(select(func.count(CreditRequest.id)).where(CreditRequest.created_at >= day_start_ms)) or 0
    )
    credits_granted_today = int(
        db.scalar(
            select(func.coalesce(func.sum(CreditRequest.granted_amount), 0)).where(
                CreditRequest.status == "approved",
                CreditRequest.decided_at.is_not(None),
                CreditRequest.decided_at >= day_start_ms,
            )
        )
        or 0
    )
    return {
        "ok": True,
        "data": {
            "users": sum(by_plan.values()),
            "by_plan": by_plan,
            "signals_today": signals_today,
            "cards_24h": cards_today,
            "paid_subscriptions": len(paid),
            "revenue_total": round(revenue, 2),
            "revenue_by_plan": revenue_by_plan,
            "new_traders_7d": new_traders,
            "expiring_soon_7d": expiring_soon,
            "active_today": active_today,
            "staff": staff_count,
            "pending_credit_requests": pending_credit_requests,
            "credit_requests_today": credit_requests_today,
            "credits_granted_today": credits_granted_today,
            "signups_14d": signups_14d,
            "activity_14d": activity_14d,
            "expiring": expiring,
            "plans": plan_catalog(),
            "limits": {
                plan: {
                    "signals_per_day": limits.signals_per_day,
                    "analyzer_per_day": limits.analyzer_per_day,
                    "price": limits.price,
                }
                for plan, limits in PLAN_LIMITS.items()
            },
        },
    }


@router.get("/users")
def list_users(
    admin: AdminUser,
    db: DB,
    q: str | None = Query(default=None, max_length=120),
    plan: str | None = Query(default=None, max_length=16),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    query = select(User).where(User.deleted_at.is_(None))
    if q:
        needle = f"%{q.strip().lower()}%"
        query = query.where(or_(func.lower(User.email).like(needle), func.lower(User.name).like(needle)))
    if plan and plan in PLAN_LIMITS:
        query = query.where(User.plan.in_(tuple({plan, *([k for k, v in {"vip": "premium"}.items() if v == plan])})))
    total = int(db.scalar(select(func.count()).select_from(query.subquery())) or 0)
    rows = db.scalars(query.order_by(User.created_at.desc()).limit(limit).offset(offset)).all()

    today = day_key(now_ms())
    usage_rows = {
        row.user_id: row
        for row in db.scalars(
            select(UsageDaily).where(UsageDaily.day == today, UsageDaily.user_id.in_([u.id for u in rows]))
        ).all()
    }
    return {
        "ok": True,
        "data": {
            "total": total,
            "users": [_user_row(user, usage_rows.get(user.id)) for user in rows],
            "offset": offset,
            "limit": limit,
        },
    }


@router.patch("/users/{user_id}")
def update_user(user_id: str, body: AdminUserPatch, admin: AdminUser, db: DB):
    target = db.get(User, user_id)
    if target is None or target.deleted_at is not None:
        raise ApiError("not_found", "No such trader.")

    changed: dict[str, object] = {}
    if body.plan is not None:
        plan = normalise_plan(body.plan)
        if plan != body.plan and body.plan not in PLAN_LIMITS:
            raise ApiError("bad_request", "Unknown plan.")
        target.plan = plan
        changed["plan"] = plan
    if body.is_admin is not None:
        if target.id == admin.id and not body.is_admin:
            raise ApiError("conflict", "You cannot remove your own admin access.")
        target.is_admin = bool(body.is_admin)
        changed["is_admin"] = bool(body.is_admin)
    if body.email_verified is not None:
        # F-09: staff confirm a mailbox out of band when no SMTP relay is set up.
        target.email_verified = bool(body.email_verified)
        changed["email_verified"] = bool(body.email_verified)
    # The expiry has unset-vs-null semantics, same as the profile avatar: absent
    # means "leave it", null means "no expiry", a duration means "from today".
    if body.plan_expires_at is not None or "plan_expires_at" in body.model_fields_set:
        if body.plan_expires_at is None:
            target.plan_expires_at = None
            changed["plan_expires_at"] = None
        else:
            if target.plan == "free":
                raise ApiError("bad_request", "Set a paid plan before giving it an expiry.")
            target.plan_expires_at = body.plan_expires_at
            changed["plan_expires_at"] = body.plan_expires_at
    elif body.plan_expires_days is not None:
        if target.plan == "free":
            raise ApiError("bad_request", "Set a paid plan before giving it an expiry.")
        target.plan_expires_at = now_ms() + body.plan_expires_days * 86_400_000
        changed["plan_expires_at"] = target.plan_expires_at
    if body.plan == "free":
        # A free plan has nothing to expire; a stale date would read as a bug.
        target.plan_expires_at = None
    if "plan_expires_at" in changed:
        # A new expiry date deserves its own 3-day reminder.
        target.plan_reminded_at = None
    if not changed:
        raise ApiError("bad_request", "Nothing to change.")

    audit.record(db, "admin_user_patch", user_id=admin.id, detail={"target": target.id, "changed": changed})
    db.flush()
    today = day_key(now_ms())
    usage_row = db.get(UsageDaily, {"user_id": target.id, "day": today})
    return {"ok": True, "data": {"user": _user_row(target, usage_row), "changed": changed}}


def _credit_request_admin_row(
    row: CreditRequest, user: User | None, usage_row: UsageDaily | None
) -> dict:
    plan = normalise_plan(user.plan) if user is not None else "free"
    limits = limits_for(plan)
    return {
        "id": row.id,
        "amount": row.amount,
        "reason": row.reason,
        "status": row.status,
        "admin_note": row.admin_note,
        "granted_amount": row.granted_amount,
        "created_at": row.created_at,
        "decided_at": row.decided_at,
        "user": {
            "id": user.id if user is not None else row.user_id,
            "name": user.name if user is not None else "Deleted account",
            "email": user.email if user is not None else "—",
            "plan": plan,
            "avatar": user.avatar if user is not None else None,
            "last_ip": getattr(user, "last_ip", None) if user is not None else None,
            "last_seen_at": getattr(user, "last_seen_at", None) if user is not None else None,
        },
        "usage": {
            "signals": usage_row.signals_used if usage_row else 0,
            "signals_limit": limits.signals_per_day,
            "analyzer": usage_row.analyzer_used if usage_row else 0,
            "analyzer_limit": limits.analyzer_per_day,
            "credits": usage_row.credits_used if usage_row else 0,
            "credits_limit": limits.chat_credits_per_day
            + (int(usage_row.credits_bonus or 0) if usage_row else 0),
            "credits_bonus": int(usage_row.credits_bonus or 0) if usage_row else 0,
        },
    }


@router.get("/credit-requests")
def credit_requests(
    admin: AdminUser,
    db: DB,
    status: str = Query(default="pending", pattern="^(pending|approved|denied|all)$"),
    limit: int = Query(default=50, ge=1, le=200),
):
    """AI-credit requests from traders, newest first, with today's usage."""
    stmt = select(CreditRequest).order_by(CreditRequest.created_at.desc()).limit(limit)
    if status != "all":
        stmt = stmt.where(CreditRequest.status == status)
    rows = db.scalars(stmt).all()
    user_ids = list({row.user_id for row in rows})
    users = {user.id: user for user in db.scalars(select(User).where(User.id.in_(user_ids))).all()} if user_ids else {}
    today = day_key(now_ms())
    usage_rows = (
        {
            row.user_id: row
            for row in db.scalars(
                select(UsageDaily).where(UsageDaily.day == today, UsageDaily.user_id.in_(user_ids))
            ).all()
        }
        if user_ids
        else {}
    )
    pending_total = int(
        db.scalar(select(func.count(CreditRequest.id)).where(CreditRequest.status == "pending")) or 0
    )
    return {
        "ok": True,
        "data": {
            "requests": [
                _credit_request_admin_row(row, users.get(row.user_id), usage_rows.get(row.user_id))
                for row in rows
            ],
            "pending_total": pending_total,
            "status": status,
        },
    }


@router.post("/credit-requests/{request_id}/decide")
def decide_credit_request(
    request_id: str,
    body: AdminCreditDecisionIn,
    admin: AdminUser,
    db: DB,
):
    """Approve (granting credits for today only) or deny a trader's request."""
    row = db.get(CreditRequest, request_id)
    if row is None:
        raise ApiError("not_found", "No such credit request.")
    if row.status != "pending":
        raise ApiError("conflict", "That credit request has already been decided.")
    target = db.get(User, row.user_id)
    if target is None or target.deleted_at is not None:
        raise ApiError("not_found", "The requesting trader no longer exists.")
    now = now_ms()
    usage_row = usage_for(db, target)
    if body.status == "approved":
        amount = int(body.amount if body.amount is not None else row.amount)
        if amount <= 0:
            raise ApiError("bad_request", "A granted amount must be positive.")
        usage_row.credits_bonus = int(usage_row.credits_bonus or 0) + amount
        row.granted_amount = amount
    else:
        row.granted_amount = None
    row.status = body.status
    row.admin_note = (body.note or "").strip() or None
    row.decided_by = admin.id
    row.decided_at = now
    audit.record(
        db,
        "admin_credit_decision",
        user_id=admin.id,
        detail={
            "request_id": row.id,
            "target": target.id,
            "status": row.status,
            "amount": row.granted_amount,
        },
    )
    audit.record(
        db,
        "credit_request_decided",
        user_id=target.id,
        detail={"request_id": row.id, "status": row.status, "amount": row.granted_amount},
    )
    db.flush()
    return {
        "ok": True,
        "data": {
            "request": _credit_request_admin_row(row, target, usage_row),
            "user": _user_row(target, usage_row),
            "usage": usage.snapshot(db, target).as_dict(),
        },
    }


@router.delete("/users/{user_id}")
def delete_user(user_id: str, admin: AdminUser, db: DB, request: Request):
    """Disable a trader account immediately and revoke every active session.

    Soft delete, matching the account's own 30-day deletion window: the row stays
    for the audit trail, but the account cannot sign in or use the desk again.
    Staff cannot delete themselves or the last remaining admin.
    """
    target = db.get(User, user_id)
    if target is None or target.deleted_at is not None:
        raise ApiError("not_found", "No such trader.")
    if target.id == admin.id:
        raise ApiError("conflict", "You cannot delete your own account from the admin console.")
    if target.is_admin:
        staff = int(
            db.scalar(
                select(func.count(User.id)).where(User.deleted_at.is_(None), User.is_admin.is_(True))
            )
            or 0
        )
        if staff <= 1:
            raise ApiError("conflict", "The last staff account cannot be deleted.")
    now = now_ms()
    target.deleted_at = now
    db.execute(delete(AuthSession).where(AuthSession.user_id == target.id))
    open_requests = db.scalars(
        select(CreditRequest).where(CreditRequest.user_id == target.id, CreditRequest.status == "pending")
    ).all()
    for pending in open_requests:
        pending.status = "denied"
        pending.admin_note = "Account deleted"
        pending.decided_by = admin.id
        pending.decided_at = now
    audit.record(
        db,
        "admin_user_delete",
        user_id=admin.id,
        detail={"target": target.id, "email": target.email, "ip": client_ip(request)},
    )
    audit.record(db, "account_deleted", user_id=target.id, detail={"by": "staff", "staff": admin.id})
    db.flush()
    return {
        "ok": True,
        "data": {"deleted": True, "id": target.id, "email": target.email, "deleted_at": now},
    }


@router.get("/audit")
def audit_events(
    admin: AdminUser,
    db: DB,
    limit: int = Query(default=100, ge=1, le=500),
    user_id: str | None = Query(default=None, max_length=32),
):
    """Recent security events: logins, verification, admin changes (staff only)."""
    return {"ok": True, "data": {"events": audit.recent(db, limit=limit, user_id=user_id)}}


@router.get("/plans")
def plans(admin: AdminUser):
    return {"ok": True, "data": {"plans": plan_catalog(), "order": list(PLAN_ORDER)}}

@router.get("/users/export")
def export_users_csv(admin: AdminUser, db: DB):
    """The book of traders as CSV: one row per account, plan and expiry included.

    Staff ask for this constantly ("who did we grant what?"), and answering it in
    the console row by row is not an answer.
    """
    import csv
    import io

    from fastapi.responses import StreamingResponse

    def _cell(value: object) -> object:
        # F-12: a name like "=HYPERLINK(...)" is a spreadsheet formula when staff
        # open the export in Excel. Prefix anything formula-like so it stays text.
        if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
            return "'" + value
        return value

    rows = db.scalars(select(User).where(User.deleted_at.is_(None)).order_by(User.created_at)).all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["email", "name", "plan", "plan_expires_at", "is_admin", "created_at", "email_verified"])
    for user in rows:
        writer.writerow(
            [
                _cell(user.email),
                _cell(user.name),
                normalise_plan(user.plan),
                user.plan_expires_at or "",
                "yes" if user.is_admin else "no",
                user.created_at,
                "yes" if user.email_verified else "no",
            ]
        )
    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="sabay-traders.csv"'},
    )


@router.get("/users/{user_id}")
def user_detail(user_id: str, admin: AdminUser, db: DB):
    """One trader's whole file: plan, security, seven-day usage and history.

    The row in the table can only hold four numbers; this is what staff open
    when a trader writes in — when they joined, how active they have been, what
    they paid, and the last events on the account. Read-only: every change still
    goes through ``PATCH /admin/users/{user_id}``.
    """
    target = db.get(User, user_id)
    if target is None or target.deleted_at is not None:
        raise ApiError("not_found", "No such trader.")

    now = now_ms()
    today = day_key(now)
    usage_today = db.get(UsageDaily, {"user_id": target.id, "day": today})
    today_date = datetime.fromtimestamp(now / 1000, tz=TZ).date()
    days_7 = [(today_date - timedelta(days=offset)).isoformat() for offset in range(6, -1, -1)]
    days_30 = [(today_date - timedelta(days=offset)).isoformat() for offset in range(29, -1, -1)]
    usage_rows = {
        row.day: row
        for row in db.scalars(
            select(UsageDaily).where(UsageDaily.user_id == target.id, UsageDaily.day >= days_30[0])
        ).all()
    }
    usage_7d = [
        {
            "day": day,
            "signals": usage_rows[day].signals_used if day in usage_rows else 0,
            "analyzer": usage_rows[day].analyzer_used if day in usage_rows else 0,
            "credits": usage_rows[day].credits_used if day in usage_rows else 0,
        }
        for day in days_7
    ]
    active_days_30d = sum(
        1
        for day in days_30
        if day in usage_rows
        and (usage_rows[day].signals_used or usage_rows[day].credits_used or usage_rows[day].analyzer_used)
    )
    signals_30d = sum(usage_rows[day].signals_used for day in days_30 if day in usage_rows)
    last_active = next(
        (
            day
            for day in reversed(days_30)
            if day in usage_rows
            and (usage_rows[day].signals_used or usage_rows[day].credits_used or usage_rows[day].analyzer_used)
        ),
        None,
    )

    subscriptions = db.scalars(
        select(Subscription)
        .where(Subscription.user_id == target.id)
        .order_by(Subscription.created_at.desc())
        .limit(5)
    ).all()
    referral = db.scalar(select(Referral).where(Referral.user_id == target.id))
    cards_total = int(db.scalar(select(func.count(Card.id)).where(Card.user_id == target.id)) or 0)
    credit_history = db.scalars(
        select(CreditRequest)
        .where(CreditRequest.user_id == target.id)
        .order_by(CreditRequest.created_at.desc())
        .limit(5)
    ).all()

    return {
        "ok": True,
        "data": {
            "user": _user_row(target, usage_today),
            "usage_7d": usage_7d,
            "stats": {
                "active_days_30d": active_days_30d,
                "signals_30d": signals_30d,
                "last_active_day": last_active,
                "cards_total": cards_total,
            },
            "subscriptions": [
                {
                    "id": sub.id,
                    "plan": normalise_plan(sub.plan),
                    "cycle": sub.cycle,
                    "amount": sub.amount,
                    "state": sub.state,
                    "created_at": sub.created_at,
                    "activated_at": sub.activated_at,
                    "expires_at": sub.expires_at,
                }
                for sub in subscriptions
            ],
            "referral": (
                {
                    "code": referral.code,
                    "signups": referral.signups,
                    "rewarded_at": referral.rewarded_at,
                }
                if referral is not None
                else None
            ),
            "credit_requests": [
                _credit_request_admin_row(row, target, usage_today) for row in credit_history
            ],
            "events": audit.recent(db, limit=10, user_id=target.id),
        },
    }
