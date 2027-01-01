"""Settings, billing, promo, telegram and account data."""

from __future__ import annotations

import secrets
from typing import Any, cast

from fastapi import APIRouter
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.core.config import PLAN_LIMITS, PLAN_ORDER, limits_for, normalise_plan, settings
from app.core.deps import DB, CurrentUser
from app.core.errors import ApiError
from app.core.plans import plan_catalog
from app.core.security import new_id
from app.core.timeutil import now_ms
from app.models import (
    Alert,
    Card,
    ChatMessage,
    ChatThread,
    CreditRequest,
    JournalEntry,
    Referral,
    ReferralSignup,
    Signal,
    Subscription,
    Trade,
    User,
    UserSettings,
)
from app.schemas import (
    CheckoutIn,
    ConfirmPaidIn,
    CreditRequestIn,
    ProfilePatch,
    ReferralIn,
    SettingsPatch,
    TelegramLinkIn,
)
from app.services import audit, notify, usage
from app.services.referrals import provision_referral

router = APIRouter(tags=["account"])

#: The account logo is a preset, never an upload. An upload would need storage,
#: moderation and a fetch on every render; a preset renders in one span and cannot
#: carry anything. ``color/icon`` — the frontend maps both halves to its own palette
#: and icon set, and an unknown value degrades to the initials disc.
#: The four colours are the desk's own accent tokens (deck-gold, deck-jade,
#: deck-coral and the amber), because the frontend remaps those to their
#: light-theme counterparts automatically. Neutral ink was tried and dropped: in
#: the light theme the token turns near-white, so the choice read as "no colour".
#: A colour the theme system does not carry would render as a washed-out disc in
#: one of the two themes.
AVATAR_COLORS: tuple[str, ...] = ("gold", "jade", "coral", "amber")
AVATAR_ICONS: tuple[str, ...] = ("candlestick", "trending", "activity", "zap", "shield", "brain")
AVATAR_PRESETS: tuple[str, ...] = tuple(
    f"{color}/{icon}" for color in AVATAR_COLORS for icon in AVATAR_ICONS
)


def _google_picture(db, user_id: str) -> str | None:
    """Same rule as /me: the photo of the identity that signed in last."""
    from sqlalchemy import select

    from app.models import GoogleIdentity

    identity = db.scalar(
        select(GoogleIdentity)
        .where(GoogleIdentity.user_id == user_id)
        .order_by(GoogleIdentity.last_login_at.desc())
        .limit(1)
    )
    return identity.picture if identity else None


def _profile_out(db, user: User) -> dict:
    """Everything the profile page shows, in one call."""
    limits = limits_for(user)
    snap = usage.snapshot(db, user).as_dict()
    return {
        "user": {
            "id": user.id,
            "email": user.email,
            "name": user.name,
            "plan": normalise_plan(user.plan),
            "is_admin": bool(getattr(user, "is_admin", False)),
            "email_verified": user.email_verified,
            "password_weak": bool(getattr(user, "password_weak", False)),
            "two_factor_enabled": bool(getattr(user, "two_factor_enabled", False)),
            "avatar": user.avatar,
            "google_picture": _google_picture(db, user.id),
            "plan_expires_at": user.plan_expires_at,
            "member_since": user.created_at,
        },
        "usage": snap,
        "limits": {
            "signals_per_day": limits.signals_per_day,
            "credits_per_day": limits.chat_credits_per_day,
            "analyzer_per_day": limits.analyzer_per_day,
            "analyzer_shots_per_day": limits.analyzer_shots_per_day,
            "alerts": limits.alerts,
            "unlimited": limits.unlimited,
        },
        "avatar_presets": {"colors": list(AVATAR_COLORS), "icons": list(AVATAR_ICONS)},
    }


@router.get("/profile")
def get_profile(user: CurrentUser, db: DB):
    """The profile page payload: identity, account logo, plan, today's usage."""
    return {"ok": True, "data": _profile_out(db, user)}


@router.patch("/profile")
def patch_profile(body: ProfilePatch, user: CurrentUser, db: DB):
    """Change the display name and/or the account logo.

    ``avatar: null`` resets to the initials disc; a preset id must come from
    ``AVATAR_PRESETS`` — the desk never stores a URL it did not build.
    """
    payload = body.model_dump(exclude_unset=True)
    if body.avatar is not None and body.avatar not in AVATAR_PRESETS:
        raise ApiError("bad_request", "That logo is not one of the account presets.")
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise ApiError("bad_request", "The display name cannot be empty.")
        payload["name"] = name[:120]
    else:
        # An explicit null name is not a reset — the column is NOT NULL. Drop it
        # so "absent" and "null" behave the same for the field the user left alone.
        payload.pop("name", None)
    for key, value in payload.items():
        setattr(user, key, value)
    db.flush()
    return {"ok": True, "data": _profile_out(db, user)}


def _settings_dict(row: UserSettings) -> dict:
    return {
        "symbol": row.symbol,
        "timeframe": row.timeframe,
        "playbook": row.playbook,
        "risk": row.risk,
        "mode": row.mode,
        "target_range": row.target_range,
        "notifications": {
            "email": row.notify_email,
            "telegram": row.notify_telegram,
            "regime_change": row.notify_regime,
            "plan_level": row.notify_plan_level,
        },
        "telegram": {"linked": bool(row.telegram_chat_id), "linked_at": row.telegram_linked_at},
        "updated_at": row.updated_at,
    }


@router.get("/usage")
def get_usage(user: CurrentUser, db: DB):
    """What this plan has left today, plus the plan it belongs to.

    One call the desk can poll after every scan: the terminal shows the remaining
    reads and credits, and disables a button at zero before the request is sent.
    """
    limits = limits_for(user)
    plan = normalise_plan(user.plan)
    snap = usage.snapshot(db, user).as_dict()
    return {
        "ok": True,
        "data": {
            "plan": plan,
            "unlimited": limits.unlimited,
            "price": limits.price,
            "usage": snap,
            "limits": {
                "signals_per_day": limits.signals_per_day,
                "credits_per_day": limits.chat_credits_per_day,
                "analyzer_per_day": limits.analyzer_per_day,
                "analyzer_shots_per_day": limits.analyzer_shots_per_day,
                "alerts": limits.alerts,
            },
            "prices": {
                "desk_analyze": usage.CREDIT_KINDS.get("desk_analyze"),
            },
        },
    }


def _credit_request_row(row: CreditRequest) -> dict:
    return {
        "id": row.id,
        "amount": row.amount,
        "reason": row.reason,
        "status": row.status,
        "admin_note": row.admin_note,
        "granted_amount": row.granted_amount,
        "created_at": row.created_at,
        "decided_at": row.decided_at,
    }


@router.get("/account/credit-requests")
def my_credit_requests(user: CurrentUser, db: DB):
    """Own AI-credit requests, newest first, plus today's live allowance."""
    rows = db.scalars(
        select(CreditRequest)
        .where(CreditRequest.user_id == user.id)
        .order_by(CreditRequest.created_at.desc())
        .limit(20)
    ).all()
    pending = next((row for row in rows if row.status == "pending"), None)
    return {
        "ok": True,
        "data": {
            "requests": [_credit_request_row(row) for row in rows],
            "pending": _credit_request_row(pending) if pending is not None else None,
            "usage": usage.snapshot(db, user).as_dict(),
        },
    }


@router.post("/account/credit-requests", status_code=201)
def create_credit_request(body: CreditRequestIn, user: CurrentUser, db: DB):
    """Ask staff for extra AI credits today. One open request per account."""
    reason = body.reason.strip()
    if len(reason) < 5:
        raise ApiError("bad_request", "Tell staff briefly why you need more AI credits.")
    existing = db.scalar(
        select(CreditRequest).where(
            CreditRequest.user_id == user.id, CreditRequest.status == "pending"
        )
    )
    if existing is not None:
        raise ApiError(
            "conflict",
            "You already have a pending AI credit request.",
            {"request_id": existing.id, "status": existing.status},
        )
    now = now_ms()
    row = CreditRequest(
        id=new_id("crq"),
        user_id=user.id,
        amount=int(body.amount),
        reason=reason,
        status="pending",
        created_at=now,
    )
    db.add(row)
    audit.record(
        db,
        "credit_requested",
        user_id=user.id,
        detail={"request_id": row.id, "amount": row.amount},
    )
    db.flush()
    return {
        "ok": True,
        "data": {
            "request": _credit_request_row(row),
            "usage": usage.snapshot(db, user).as_dict(),
        },
    }


@router.get("/settings")
def get_settings(user: CurrentUser, db: DB):
    row = db.get(UserSettings, user.id)
    if row is None:
        row = UserSettings(user_id=user.id, updated_at=now_ms())
        db.add(row)
        db.flush()
    return {"ok": True, "data": {"settings": _settings_dict(row), "usage": usage.snapshot(db, user).as_dict()}}


@router.patch("/settings")
def patch_settings(body: SettingsPatch, user: CurrentUser, db: DB):
    row = db.get(UserSettings, user.id)
    if row is None:
        row = UserSettings(user_id=user.id, updated_at=now_ms())
        db.add(row)
    payload = body.model_dump(exclude_none=True)
    for key, value in payload.items():
        setattr(row, key, value)
    row.updated_at = now_ms()
    db.flush()
    return {"ok": True, "data": {"settings": _settings_dict(row)}}


# ── billing ────────────────────────────────────────────────────────────────


@router.get("/billing/plans")
def plans():
    """The full catalogue: four plans, real prices, real entitlements."""
    return {
        "ok": True,
        "data": {
            "plans": plan_catalog(),
            "order": list(PLAN_ORDER),
            "note": "Each payment buys one period. There is no auto-renewal.",
        },
    }


@router.post("/billing/checkout", status_code=201)
def checkout(body: CheckoutIn, user: CurrentUser, db: DB):
    if body.plan not in PLAN_LIMITS or body.plan == "free":
        raise ApiError("bad_request", "That plan cannot be bought.")
    limits = PLAN_LIMITS[body.plan]
    if body.cycle == "yearly" and body.plan == "plus":
        raise ApiError("bad_request", "Plus is monthly only.")
    amount = limits.price * (10 if body.cycle == "yearly" else 1)
    reference = f"ZQ-{int(amount)}-{secrets.token_hex(3).upper()}"
    sub = Subscription(
        id=new_id("sub"),
        user_id=user.id,
        plan=body.plan,
        cycle=body.cycle,
        amount=amount,
        reference=reference,
        state="pending",
        created_at=now_ms(),
    )
    db.add(sub)
    db.flush()
    ends_in_ms = 14 * 60_000
    return {
        "ok": True,
        "data": {
            "subscription": {
                "id": sub.id,
                "plan": sub.plan,
                "cycle": sub.cycle,
                "amount": sub.amount,
                "reference": sub.reference,
                "state": sub.state,
            },
            "qr": {
                "provider": "KHQR",
                "expires_in_ms": ends_in_ms,
                "payload": f"00020101021229{reference}5802KH",
                "note": "Scan with ABA Mobile or any bank app. Demo build: no money moves.",
            },
            "promo_applied": bool(body.promo),
        },
    }


@router.post("/billing/confirm")
def confirm_paid(body: ConfirmPaidIn, user: CurrentUser, db: DB):
    sub = db.scalar(
        select(Subscription).where(Subscription.reference == body.reference, Subscription.user_id == user.id)
    )
    if sub is None:
        raise ApiError("not_found", "Payment reference not found.")
    if sub.state == "paid":
        return {"ok": True, "data": {"subscription": {"reference": sub.reference, "state": "paid"}, "already": True}}

    # F-04: in production only a verified gateway may confirm a payment; the demo
    # self-confirm (client quotes the reference it was handed) is disabled there.
    if settings.env == "prod":
        raise ApiError(
            "forbidden",
            "Payments are confirmed by the payment gateway in production.",
            {"demo_billing": False},
        )
    now = now_ms()
    sub.state = "paid"
    sub.activated_at = now
    sub.expires_at = now + (365 if sub.cycle == "yearly" else 30) * 86_400_000
    user.plan = normalise_plan(sub.plan)
    # F-03: the paid period ends at its own date — plan_expires_at is the single
    # field the quota funnel and the hourly sweep both read.
    user.plan_expires_at = sub.expires_at
    audit.record(db, "subscription_paid", user_id=user.id, detail={"plan": sub.plan, "cycle": sub.cycle})
    db.flush()
    return {
        "ok": True,
        "data": {
            "subscription": {
                "reference": sub.reference,
                "plan": sub.plan,
                "state": "paid",
                "expires_at": sub.expires_at,
            },
            "plan": user.plan,
            "limits": {
                "signals_per_day": limits_for(user).signals_per_day,
                "chat_credits_per_day": limits_for(user).chat_credits_per_day,
            },
        },
    }


@router.get("/billing/current")
def current_plan(user: CurrentUser, db: DB):
    sub = db.scalar(
        select(Subscription)
        .where(Subscription.user_id == user.id, Subscription.state == "paid")
        .order_by(Subscription.activated_at.desc())
    )
    return {
        "ok": True,
        "data": {
            "plan": user.plan,
            "limits": {
                "signals_per_day": limits_for(user).signals_per_day,
                "chat_credits_per_day": limits_for(user).chat_credits_per_day,
                "alerts": limits_for(user).alerts,
                "analyzer_per_day": limits_for(user).analyzer_per_day,
            },
            "subscription": None
            if sub is None
            else {"reference": sub.reference, "cycle": sub.cycle, "expires_at": sub.expires_at},
        },
    }


# ── promo ──────────────────────────────────────────────────────────────────


def _referral_payload(ref: Referral | None) -> dict:
    if ref is None:
        return {
            "code": None,
            "link": None,
            "signups": 0,
            "target": 30,
            "reward_days": 30,
            "extra_signals_per_purchase": 10,
            "provisioned": False,
        }
    return {
        "code": ref.code,
        "link": f"https://sabay-analytics.app/r/{ref.code}",
        "signups": ref.signups,
        "target": 30,
        "reward_days": 30,
        "extra_signals_per_purchase": 10,
        "provisioned": True,
    }


@router.get("/promo")
def promo(user: CurrentUser, db: DB):
    """Read-only (F-11): a GET never creates a referral row.

    New accounts get their code at registration; older accounts use
    ``POST /promo/code`` once when the referral card needs one.
    """
    ref = db.scalar(select(Referral).where(Referral.user_id == user.id))
    return {
        "ok": True,
        "data": {
            "trial": {
                "available": user.plan == "free" and bool(user.email_verified),
                "days": 7,
                "requires": "Open or link an Exness or Lirunex account",
                "email_verified": bool(user.email_verified),
            },
            "referral": _referral_payload(ref),
        },
    }


@router.post("/promo/code")
def promo_code(user: CurrentUser, db: DB):
    """Create (or return) the caller's referral code — the only write path for it."""
    ref = provision_referral(db, user)
    return {"ok": True, "data": {"referral": _referral_payload(ref)}}


@router.post("/promo/trial")
def start_trial(user: CurrentUser, db: DB):
    if user.plan != "free":
        raise ApiError("conflict", "The trial is for Free accounts only.", {"plan": user.plan})
    if not user.email_verified:
        # F-09: a paid entitlement requires a proven mailbox.
        raise ApiError("forbidden", "Verify your email to start the free trial.", {"verify_email": True})
    prior = db.scalar(
        select(Subscription).where(Subscription.user_id == user.id, Subscription.cycle == "trial")
    )
    if prior is not None:
        raise ApiError("conflict", "The trial has already been used on this account.")
    now = now_ms()
    ends_at = now + 7 * 86_400_000
    user.plan = "pro"
    # F-03: the trial really ends. plan_expires_at is what the quota funnel and
    # the hourly sweep read; without it a "7-day" trial was a permanent Pro.
    user.plan_expires_at = ends_at
    db.add(
        Subscription(
            id=new_id("sub"),
            user_id=user.id,
            plan="pro",
            cycle="trial",
            amount=0,
            reference=f"TRIAL-{secrets.token_hex(4).upper()}",
            state="paid",
            created_at=now,
            activated_at=now,
            expires_at=ends_at,
        )
    )
    audit.record(db, "trial_started", user_id=user.id)
    db.flush()
    return {"ok": True, "data": {"plan": user.plan, "days": 7, "expires_at": ends_at}}


@router.post("/promo/referral")
def referral_signup(body: ReferralIn, user: CurrentUser, db: DB):
    """Count one signup for the referral code that invited the caller.

    F-02: this used to increment the caller's own counter, so any free account
    could press it thirty times and become "vip" (premium). A signup now needs
    the referrer's code, cannot be self-referred, and is counted at most once
    per referred account. The unique constraint on ``referral_signups`` and a
    conditional UPDATE on ``referrals.rewarded_at`` are the authorities, so
    concurrent requests cannot double-count or double-reward.
    """
    code = (body.code or "").strip()
    if not code:
        raise ApiError("bad_request", "Enter the referral code that invited you.")
    ref = db.scalar(select(Referral).where(Referral.code == code))
    if ref is None:
        raise ApiError("not_found", "That referral code is not recognised.")
    if ref.user_id == user.id:
        raise ApiError("bad_request", "You cannot refer yourself.")
    if not user.email_verified:
        # F-09: only a verified account counts as a referral signup, so the
        # 30-signup reward cannot be farmed with throwaway addresses.
        raise ApiError("forbidden", "Verify your email before claiming a referral.", {"verify_email": True})
    already = db.scalar(
        select(ReferralSignup).where(ReferralSignup.referral_id == ref.id, ReferralSignup.user_id == user.id)
    )
    if already is None:
        # Insert inside a savepoint: a concurrent request that wins the unique
        # constraint surfaces as IntegrityError here, which simply means the
        # signup was already counted.
        try:
            with db.begin_nested():
                db.add(ReferralSignup(id=new_id("rfs"), referral_id=ref.id, user_id=user.id, created_at=now_ms()))
                db.execute(
                    update(Referral).where(Referral.id == ref.id).values(signups=Referral.signups + 1)
                )
        except IntegrityError:
            pass
    # The signup rows are the source of truth; the counter is kept equal to them
    # (self-heals any drift from older data or a lost race).
    signups = int(
        db.scalar(select(func.count()).select_from(ReferralSignup).where(ReferralSignup.referral_id == ref.id)) or 0
    )
    if ref.signups != signups:
        ref.signups = signups
    referrer = db.get(User, ref.user_id)
    rewarded = False
    if (
        referrer is not None
        and signups >= 30
        and ref.rewarded_at is None
        and referrer.email_verified
        and normalise_plan(referrer.plan) != "premium"
    ):
        # One-time reward, claimed with a guarded UPDATE so two concurrent
        # signups crossing the threshold cannot both pay it.
        claimed = cast(
            Any,
            db.execute(
                update(Referral)
                .where(Referral.id == ref.id, Referral.rewarded_at.is_(None))
                .values(rewarded_at=now_ms())
            ),
        ).rowcount
        if claimed:
            referrer.plan = "premium"
            rewarded = True
    db.flush()
    return {
        "ok": True,
        "data": {
            "signups": signups,
            "target": 30,
            "rewarded": rewarded,
            "plan": normalise_plan(referrer.plan) if referrer is not None else None,
        },
    }


# ── telegram ───────────────────────────────────────────────────────────────


@router.get("/telegram")
def telegram(user: CurrentUser, db: DB):
    row = db.get(UserSettings, user.id)
    return {
        "ok": True,
        "data": {
            "configured": notify.telegram_configured(),
            "linked": bool(row and row.telegram_chat_id),
            "chat_id": row.telegram_chat_id if row else None,
            "messages": [
                {
                    "kind": "Plan alert",
                    "body": "XAUUSD PLAN armed at 4,150.50 — we re-check the moment price gets there.",
                },
                {"kind": "Trade alert", "body": "XAUUSD BUY 0.04 — TP1 4,164.50 hit. Take half, move stop to entry."},
                {"kind": "Plan ended", "body": "XAUUSD PLAN cancelled — a 15m candle closed below 4,141.50."},
                {"kind": "News Signals", "body": "Lean · 4 of 5 factors · SELL — waiting for the official CPI print."},
            ],
        },
    }


@router.post("/telegram/link")
async def telegram_link(body: TelegramLinkIn, user: CurrentUser, db: DB):
    """Link a chat only after Telegram confirms the bot can see it."""
    if not notify.telegram_configured():
        raise ApiError(
            "forbidden",
            "Telegram delivery is not configured on this desk yet (no bot token).",
            {"hint": "Set SPT_TELEGRAM_BOT_TOKEN on the server; nothing was saved."},
        )
    if not body.chat_id:
        raise ApiError("bad_request", "Send the chat id you want alerts in.")
    check = await notify.verify_chat(body.chat_id)
    if not check.get("ok"):
        raise ApiError(
            "bad_request",
            f"Telegram rejected that chat: {check.get('detail')}",
            {"reason": check.get("reason")},
        )

    row = db.get(UserSettings, user.id)
    if row is None:
        row = UserSettings(user_id=user.id, updated_at=now_ms())
        db.add(row)
    row.telegram_chat_id = str(check["chat_id"])
    row.telegram_linked_at = now_ms()
    row.updated_at = now_ms()
    db.flush()
    return {"ok": True, "data": {"linked": True, "chat_id": row.telegram_chat_id, "title": check.get("title")}}


@router.post("/telegram/unlink")
def telegram_unlink(user: CurrentUser, db: DB):
    row = db.get(UserSettings, user.id)
    if row:
        row.telegram_chat_id = None
        row.telegram_linked_at = None
        row.updated_at = now_ms()
        db.flush()
    return {"ok": True, "data": {"linked": False}}


@router.post("/telegram/test")
async def telegram_test(user: CurrentUser, db: DB):
    row = db.get(UserSettings, user.id)
    if not row or not row.telegram_chat_id:
        raise ApiError("conflict", "Link Telegram first.")
    text = "SABAY Analytics: test message. If you can read this, alerts will arrive here."
    result = await notify.send_telegram(row.telegram_chat_id, text)
    if not result.get("delivered"):
        raise ApiError(
            "bad_request" if result.get("reason") != "transport" else "conflict",
            f"Telegram did not accept the message: {result.get('detail')}",
            {"reason": result.get("reason")},
        )
    return {
        "ok": True,
        "data": {
            "delivered": True,
            "chat_id": result.get("chat_id"),
            "message_id": result.get("message_id"),
            "message": text,
        },
    }


# ── account data ───────────────────────────────────────────────────────────


@router.get("/account/export")
def export_account(user: CurrentUser, db: DB):
    trades = db.scalars(select(Trade).where(Trade.user_id == user.id)).all()
    journal = db.scalars(select(JournalEntry).where(JournalEntry.user_id == user.id)).all()
    alerts = db.scalars(select(Alert).where(Alert.user_id == user.id)).all()
    cards = db.scalars(select(Card).where(Card.user_id == user.id)).all()
    threads = db.scalars(select(ChatThread).where(ChatThread.user_id == user.id)).all()
    thread_ids = [t.id for t in threads]
    messages = db.scalars(select(ChatMessage).where(ChatMessage.thread_id.in_(thread_ids))).all() if thread_ids else []
    return {
        "ok": True,
        "data": {
            "user": {
                "id": user.id,
                "email": user.email,
                "name": user.name,
                "plan": user.plan,
                "created_at": user.created_at,
            },
            "counts": {
                "trades": len(trades),
                "journal": len(journal),
                "alerts": len(alerts),
                "cards": len(cards),
                "messages": len(messages),
            },
            "trades": [
                {
                    "symbol": t.symbol,
                    "side": t.side,
                    "size": t.size,
                    "entry": t.entry,
                    "exit": t.exit,
                    "r": t.r_multiple,
                    "state": t.state,
                    "opened_at": t.opened_at,
                }
                for t in trades
            ],
            "journal": [
                {"symbol": j.symbol, "setup": j.setup, "body": j.body, "created_at": j.created_at} for j in journal
            ],
            "alerts": [{"symbol": a.symbol, "kind": a.kind, "level": a.level, "state": a.state} for a in alerts],
            "exported_at": now_ms(),
        },
    }


@router.delete("/account")
def delete_account(user: CurrentUser, db: DB):
    """Soft delete with a 30-day window, exactly as the guide promises."""
    user.deleted_at = now_ms()
    audit.record(db, "account_deleted", user_id=user.id)
    db.flush()
    return {
        "ok": True,
        "data": {
            "deleted": True,
            "purge_in_days": 30,
            "note": (
                "Trades already counted in the public record stay counted — they are anonymous and cannot be removed."
            ),
        },
    }


@router.post("/telegram/signal")
async def telegram_signal(user: CurrentUser, db: DB, symbol: str | None = None):
    """Push the newest published signal to the linked chat — on demand.

    The chart and the terminal both call this. It never invents a setup: with no
    published signal for the pair (or with demo rows only) it says so instead of
    sending something that the desk never published.
    """
    from app.models import Signal
    from app.services import broadcast

    stmt = select(Signal).where((Signal.source.is_(None)) | (Signal.source != "seed"))
    if symbol:
        stmt = stmt.where(Signal.symbol == symbol.upper())
    signal = db.scalars(stmt.order_by(Signal.opened_at.desc()).limit(1)).first()
    if signal is None:
        raise ApiError(
            "not_found",
            "No published signal to send yet." + (f" Nothing live on {symbol.upper()}." if symbol else ""),
            {"hint": "Run an analysis on the terminal — only published signals are delivered."},
        )
    result = await broadcast.send_signal(db, signal)
    if not result.get("delivered"):
        reason = result.get("reason")
        if reason == "no_linked_chat":
            raise ApiError("conflict", "Link a Telegram chat first.", {"reason": reason})
        raise ApiError(
            "bad_request",
            "Telegram did not accept the message.",
            {"reason": reason},
        )
    return {"ok": True, "data": {"sent": True, "chats": result.get("chats", 0), "signal_id": signal.id}}


@router.get("/account/signals")
def my_signals(user: CurrentUser, db: DB):
    rows = db.scalars(select(Signal).where(Signal.user_id == user.id).order_by(Signal.opened_at.desc()).limit(50)).all()
    return {
        "ok": True,
        "data": {
            "signals": [
                {
                    "id": s.id,
                    "symbol": s.symbol,
                    "direction": s.direction,
                    "state": s.state,
                    "r_multiple": s.r_multiple,
                    "opened_at": s.opened_at,
                }
                for s in rows
            ]
        },
    }
