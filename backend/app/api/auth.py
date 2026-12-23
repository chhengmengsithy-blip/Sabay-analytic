"""Auth, session, verification, password and 2FA endpoints."""

from __future__ import annotations

import logging
import secrets

from fastapi import APIRouter, Request, Response
from sqlalchemy import delete, select

from app.core.config import normalise_plan, settings
from app.core.deps import DB, CurrentUser, client_ip, rate_limit, usage_for
from app.core.errors import ApiError
from app.core.plans import features_for
from app.core.security import hash_password, new_id, new_token, session_expiry_ms, token_hash, verify_password
from app.core.timeutil import day_key, now_ms
from app.models import AuthSession, EmailVerification, UsageDaily, User, UserSettings
from app.schemas import (
    LoginIn,
    PasswordChangeIn,
    PasswordForgotIn,
    PasswordResetIn,
    RegisterIn,
    TwoFactorConfirmIn,
    TwoFactorDisableIn,
    TwoFactorVerifyIn,
    UsageOut,
    UserOut,
    VerifyConfirmIn,
    password_needs_upgrade,
)
from app.services import audit, login_throttle, mailer, turnstile, usage
from app.services.referrals import provision_referral

router = APIRouter(prefix="/auth", tags=["auth"])
me_router = APIRouter(tags=["auth"])

_bucket: dict[str, tuple[int, int]] = {}
log = logging.getLogger("spt.auth")

#: How long a verification code lives and how many wrong guesses it tolerates.
VERIFY_TTL_MS = 15 * 60 * 1000
VERIFY_MAX_ATTEMPTS = 5

#: A well-formed scrypt hash verified against when the e-mail is unknown, so a
#: failed login costs the same time whether or not the account exists. The
#: brute-force harness measured 133 ms vs 8 ms before this (timing enumeration).
_DUMMY_HASH = hash_password("sabay-dummy-password-for-timing-only")


def _google_picture(db, user_id: str) -> str | None:
    """The Google profile photo of the identity this user last signed in with.

    A user may own several Google subjects (work and personal mailbox); the one
    that answered last is the face they expect to see. Password accounts have
    none, which is why the avatar falls back to the preset disc.
    """
    from sqlalchemy import select

    from app.models import GoogleIdentity

    identity = db.scalar(
        select(GoogleIdentity)
        .where(GoogleIdentity.user_id == user_id)
        .order_by(GoogleIdentity.last_login_at.desc())
        .limit(1)
    )
    return identity.picture if identity else None


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        name=user.name,
        plan=user.plan,
        email_verified=user.email_verified,
        avatar=user.avatar,
        plan_expires_at=user.plan_expires_at,
        password_weak=bool(getattr(user, "password_weak", False)),
        two_factor_enabled=bool(getattr(user, "two_factor_enabled", False)),
    )


def _user_out_full(db, user: User) -> UserOut:
    out = _user_out(user)
    out.google_picture = _google_picture(db, user.id)
    return out


def _issue(response: Response, db, user: User, request: Request) -> UserOut:
    token = new_token()
    issued_at = now_ms()
    ip = client_ip(request)
    # Admin visibility: the latest sign-in address and timestamp, and the first
    # address the account was seen from. Kept off public responses.
    user.last_ip = ip
    user.last_seen_at = issued_at
    if not user.signup_ip:
        user.signup_ip = ip
    db.add(
        AuthSession(
            token_hash=token_hash(token),
            user_id=user.id,
            created_at=issued_at,
            expires_at=session_expiry_ms(),
            user_agent=(request.headers.get("user-agent") or "")[:200] or None,
        )
    )
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=settings.session_days * 86_400,
        path="/",
    )
    return _user_out(user)


def _require_human(token: str, request: Request) -> None:
    """Cloudflare Turnstile check — dormant unless the site key + secret are set.

    An explicit rejection (or a missing token when the widget is on) is a 400;
    a Cloudflare outage fails open inside ``turnstile.verify_token`` so it cannot
    lock the desk out.
    """
    if not turnstile.configured():
        return
    allowed, _reason = turnstile.verify_token(token, client_ip(request))
    if not allowed:
        raise ApiError("bad_request", "Human verification failed. Refresh the page and try again.")


def _debug_payload(data: dict[str, object], code: str) -> None:
    """In non-production environments the response carries the code so the flow
    can be completed without an SMTP server (tests, local dev). Production never
    returns the code."""
    if settings.env != "prod":
        data["debug_code"] = code


def _issue_code(db, user_id: str, purpose: str) -> str:
    """Create the one live code for this user+purpose, replacing any previous."""
    db.execute(
        delete(EmailVerification).where(
            EmailVerification.user_id == user_id, EmailVerification.purpose == purpose
        )
    )
    code = f"{secrets.randbelow(1_000_000):06d}"
    now = now_ms()
    db.add(
        EmailVerification(
            id=new_id("emv"),
            user_id=user_id,
            purpose=purpose,
            code_hash=token_hash(code),
            created_at=now,
            expires_at=now + VERIFY_TTL_MS,
            attempts=0,
        )
    )
    db.flush()
    return code


def _consume_code(db, user_id: str, purpose: str, code: str):
    """Validate and consume a code. Wrong guesses are committed before raise so
    the attempt lockout persists even though the request rolls back."""
    row = db.scalar(
        select(EmailVerification)
        .where(
            EmailVerification.user_id == user_id,
            EmailVerification.purpose == purpose,
            EmailVerification.consumed_at.is_(None),
        )
        .order_by(EmailVerification.created_at.desc())
        .limit(1)
    )
    now = now_ms()
    if row is None or row.expires_at < now:
        raise ApiError("bad_request", "That code has expired. Request a new one.")
    if row.attempts >= VERIFY_MAX_ATTEMPTS:
        raise ApiError("rate_limited", "Too many attempts. Request a new code.", {"retry": "send"})
    row.attempts += 1
    if not secrets.compare_digest(row.code_hash, token_hash(code.strip())):
        # Persist the failed attempt before raising: an error rolls the request
        # session back, and without this commit the attempt lockout never moves.
        db.commit()
        raise ApiError("bad_request", "That code is not correct.")
    row.consumed_at = now
    db.flush()
    return row


@router.post("/register", status_code=201)
def register(body: RegisterIn, response: Response, request: Request, db: DB):
    rate_limit(_bucket, f"register:{client_ip(request)}", 10, 60_000)
    rate_limit(_bucket, f"register-hour:{client_ip(request)}", 20, 3_600_000)
    if body.website.strip():
        raise ApiError("bad_request", "Request rejected.")
    _require_human(body.turnstile_token, request)
    email = str(body.email).lower()
    if db.scalar(select(User).where(User.email == email)):
        raise ApiError("conflict", "That email is already registered.")
    now = now_ms()
    user = User(
        id=new_id("usr"),
        email=email,
        name=body.name.strip() or email.split("@")[0],
        password_hash=hash_password(body.password),
        plan="free",
        # F-09: a password registration has not proven it owns the mailbox yet.
        # Google sign-ups are verified by Google; legacy accounts keep their
        # stored flag.
        email_verified=False,
        signup_ip=client_ip(request),
        last_ip=client_ip(request),
        last_seen_at=now,
        created_at=now,
    )
    db.add(user)
    db.flush()  # the parent row must exist before its 1:1 children (SQLite FK order)
    db.add(UserSettings(user_id=user.id, updated_at=now))
    db.add(UsageDaily(user_id=user.id, day=day_key(now)))
    provision_referral(db, user)  # F-11: created on this POST, never on a GET
    audit.record(db, "register", user_id=user.id, detail={"ip": client_ip(request)})
    db.flush()
    return {
        "ok": True,
        "data": {"user": _issue(response, db, user, request), "usage": usage.snapshot(db, user).as_dict()},
    }


@router.get("/turnstile")
def turnstile_config():
    """Public Turnstile config for the login/signup forms (off without keys)."""
    return {"ok": True, "data": turnstile.public_config()}


@router.post("/login")
def login(body: LoginIn, response: Response, request: Request, db: DB):
    if body.website.strip():
        raise ApiError("bad_request", "Request rejected.")
    rate_limit(_bucket, f"login:{client_ip(request)}", 20, 60_000)
    email = str(body.email).lower()
    # Per-account throttle in addition to the per-address one: one attacker
    # cannot lock every user out by burning the shared address bucket, and
    # credential stuffing against one e-mail is bounded even behind a proxy.
    rate_limit(_bucket, f"login-email:{email}", 10, 60_000)
    _require_human(body.turnstile_token, request)
    # Persistent progressive lockout (Phase 6): survives restarts and follows the
    # e-mail across rotating IPs once the failure threshold is reached.
    throttle_keys = [login_throttle.email_key(email), login_throttle.ip_key(client_ip(request))]
    login_throttle.check(db, throttle_keys)
    user = db.scalar(select(User).where(User.email == email, User.deleted_at.is_(None)))
    password_ok = verify_password(body.password, user.password_hash if user is not None else _DUMMY_HASH)
    if user is None or not password_ok:
        # Audited and committed before raising: the request session rolls back
        # on error, which would otherwise discard the failed-attempt row.
        audit.record(
            db,
            "login_failed",
            user_id=user.id if user is not None else None,
            detail={"email": email, "ip": client_ip(request)},
        )
        login_throttle.record_failure(db, throttle_keys)
        db.commit()
        raise ApiError("unauthorized", "Email or password is incorrect.")

    login_throttle.clear(db, [login_throttle.email_key(email)])

    # RT-06: flag legacy passwords that fail the current policy so the UI can
    # prompt an upgrade. The check runs on the submitted password only.
    weak = password_needs_upgrade(body.password)
    if bool(getattr(user, "password_weak", False)) != weak:
        user.password_weak = weak

    if bool(getattr(user, "two_factor_enabled", False)):
        rate_limit(_bucket, f"2fa-send:{user.id}", 10, 600_000)
        code = _issue_code(db, user.id, "2fa")
        delivered, reason = mailer.send_code(user.email, code, VERIFY_TTL_MS // 60_000, "2fa")
        audit.record(db, "login_2fa_challenge", user_id=user.id, detail={"ip": client_ip(request), "delivery": reason})
        data: dict[str, object] = {
            "two_factor_required": True,
            "email": user.email,
            "delivery": reason,
            "sent": delivered,
            "expires_in": VERIFY_TTL_MS // 1000,
        }
        _debug_payload(data, code)
        return {"ok": True, "data": data}

    audit.record(db, "login", user_id=user.id, detail={"ip": client_ip(request)})
    return {
        "ok": True,
        "data": {"user": _issue(response, db, user, request), "usage": usage.snapshot(db, user).as_dict()},
    }


@router.post("/2fa/verify")
def two_factor_verify(body: TwoFactorVerifyIn, response: Response, request: Request, db: DB):
    """Second step of a 2FA sign-in: e-mail code for a password-verified account."""
    rate_limit(_bucket, f"2fa-ip:{client_ip(request)}", 20, 600_000)
    email = str(body.email).lower()
    rate_limit(_bucket, f"2fa-email:{email}", 10, 600_000)
    throttle_keys = [login_throttle.email_key(email), login_throttle.ip_key(client_ip(request))]
    login_throttle.check(db, throttle_keys)
    user = db.scalar(select(User).where(User.email == email, User.deleted_at.is_(None)))
    if user is None or not bool(getattr(user, "two_factor_enabled", False)):
        raise ApiError("bad_request", "That code is not correct or has expired.")
    try:
        _consume_code(db, user.id, "2fa", body.code)
    except ApiError:
        login_throttle.record_failure(db, throttle_keys)
        db.commit()
        raise
    login_throttle.clear(db, [login_throttle.email_key(email)])
    audit.record(db, "login_2fa", user_id=user.id, detail={"ip": client_ip(request)})
    return {
        "ok": True,
        "data": {"user": _issue(response, db, user, request), "usage": usage.snapshot(db, user).as_dict()},
    }


@router.post("/2fa/send")
def two_factor_send(user: CurrentUser, db: DB):
    """Send the enrollment code to the signed-in account's e-mail."""
    rate_limit(_bucket, f"2fa-enroll-send:{user.id}", 5, 3_600_000)
    if bool(getattr(user, "two_factor_enabled", False)):
        return {"ok": True, "data": {"already_enabled": True, "sent": False, "delivery": "already_enabled"}}
    code = _issue_code(db, user.id, "2fa")
    delivered, reason = mailer.send_code(user.email, code, VERIFY_TTL_MS // 60_000, "2fa")
    audit.record(db, "two_factor_code_sent", user_id=user.id)
    data: dict[str, object] = {
        "already_enabled": False,
        "sent": delivered,
        "delivery": reason,
        "expires_in": VERIFY_TTL_MS // 1000,
    }
    _debug_payload(data, code)
    return {"ok": True, "data": data}


@router.post("/2fa/confirm")
def two_factor_confirm(body: TwoFactorConfirmIn, user: CurrentUser, db: DB):
    """Confirm the enrollment code and turn 2FA on for this account."""
    rate_limit(_bucket, f"2fa-enroll-confirm:{user.id}", 10, 600_000)
    if bool(getattr(user, "two_factor_enabled", False)):
        return {"ok": True, "data": {"enabled": True, "already_enabled": True}}
    _consume_code(db, user.id, "2fa", body.code)
    user.two_factor_enabled = True
    audit.record(db, "two_factor_enabled", user_id=user.id)
    db.flush()
    return {"ok": True, "data": {"enabled": True}}


@router.post("/2fa/disable")
def two_factor_disable(body: TwoFactorDisableIn, user: CurrentUser, db: DB):
    """Turn 2FA off — needs the account password again."""
    rate_limit(_bucket, f"2fa-disable:{user.id}", 5, 3_600_000)
    if not verify_password(body.password, user.password_hash):
        raise ApiError("bad_request", "That password is not correct.")
    user.two_factor_enabled = False
    audit.record(db, "two_factor_disabled", user_id=user.id)
    db.flush()
    return {"ok": True, "data": {"enabled": False}}


@router.post("/password/change")
def password_change(body: PasswordChangeIn, request: Request, user: CurrentUser, db: DB):
    """Change the password while signed in; other sessions are revoked."""
    rate_limit(_bucket, f"pwd-change:{user.id}", 10, 3_600_000)
    if not verify_password(body.current_password, user.password_hash):
        raise ApiError("bad_request", "Current password is not correct.")
    user.password_hash = hash_password(body.new_password)
    user.password_weak = False
    token = request.cookies.get(settings.cookie_name)
    keep = token_hash(token) if token else None
    if keep:
        db.execute(delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.token_hash != keep))
    else:
        db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    audit.record(db, "password_changed", user_id=user.id, detail={"ip": client_ip(request)})
    db.flush()
    return {"ok": True, "data": {"changed": True}}


@router.post("/password/forgot")
def password_forgot(body: PasswordForgotIn, request: Request, db: DB):
    """Start a self-service reset. The response is the same whether or not the
    address has an account (no enumeration oracle)."""
    if body.website.strip():
        raise ApiError("bad_request", "Request rejected.")
    rate_limit(_bucket, f"forgot:{client_ip(request)}", 10, 900_000)
    rate_limit(_bucket, f"forgot-hour:{client_ip(request)}", 30, 3_600_000)
    _require_human(body.turnstile_token, request)
    email = str(body.email).lower()
    rate_limit(_bucket, f"forgot-email:{email}", 3, 900_000)
    user = db.scalar(select(User).where(User.email == email, User.deleted_at.is_(None)))
    data: dict[str, object] = {"requested": True}
    if user is None:
        data["delivery"] = "sent" if mailer.smtp_configured() else "not_configured"
        return {"ok": True, "data": data}
    code = _issue_code(db, user.id, "password_reset")
    delivered, reason = mailer.send_code(user.email, code, VERIFY_TTL_MS // 60_000, "password_reset")
    audit.record(db, "password_reset_requested", user_id=user.id, detail={"ip": client_ip(request)})
    data["delivery"] = reason
    data["sent"] = delivered
    data["expires_in"] = VERIFY_TTL_MS // 1000
    _debug_payload(data, code)
    return {"ok": True, "data": data}


@router.post("/password/reset")
def password_reset(body: PasswordResetIn, request: Request, db: DB):
    """Finish a self-service reset: verify the e-mail code and set a new password.
    Every existing session is revoked."""
    if body.website.strip():
        raise ApiError("bad_request", "Request rejected.")
    rate_limit(_bucket, f"reset:{client_ip(request)}", 20, 900_000)
    email = str(body.email).lower()
    rate_limit(_bucket, f"reset-email:{email}", 10, 900_000)
    _require_human(body.turnstile_token, request)
    throttle_keys = [login_throttle.email_key(email), login_throttle.ip_key(client_ip(request))]
    login_throttle.check(db, throttle_keys)
    user = db.scalar(select(User).where(User.email == email, User.deleted_at.is_(None)))
    if user is None:
        login_throttle.record_failure(db, throttle_keys)
        db.commit()
        raise ApiError("bad_request", "That code is not correct or has expired.")
    try:
        _consume_code(db, user.id, "password_reset", body.code)
    except ApiError:
        login_throttle.record_failure(db, throttle_keys)
        db.commit()
        raise
    login_throttle.clear(db, [login_throttle.email_key(email)])
    user.password_hash = hash_password(body.new_password)
    user.password_weak = False
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    audit.record(db, "password_reset", user_id=user.id, detail={"ip": client_ip(request)})
    db.flush()
    return {"ok": True, "data": {"reset": True}}


@router.post("/verify/send")
def verify_send(user: CurrentUser, request: Request, db: DB):
    """Send a fresh 6-digit verification code to the account's e-mail (F-09).

    One code is live at a time. In non-production environments the response
    also carries `debug_code` so the flow can be completed without an SMTP
    server (tests, local dev); production never returns the code.
    """
    rate_limit(_bucket, f"verify-send:{user.id}", 5, 3_600_000)
    if user.email_verified:
        return {"ok": True, "data": {"already_verified": True, "sent": False, "delivery": "already_verified"}}
    code = _issue_code(db, user.id, "verify")
    audit.record(db, "verify_sent", user_id=user.id)
    delivered, reason = mailer.send_verification_code(user.email, code, VERIFY_TTL_MS // 60_000)
    data: dict[str, object] = {
        "already_verified": False,
        "sent": delivered,
        "delivery": reason,
        "expires_in": VERIFY_TTL_MS // 1000,
    }
    _debug_payload(data, code)
    return {"ok": True, "data": data}


@router.post("/verify/confirm")
def verify_confirm(body: VerifyConfirmIn, user: CurrentUser, db: DB):
    """Consume a verification code and mark the e-mail verified."""
    rate_limit(_bucket, f"verify-confirm:{user.id}", 10, 600_000)
    if user.email_verified:
        return {"ok": True, "data": {"verified": True, "already_verified": True}}
    _consume_code(db, user.id, "verify", body.code)
    user.email_verified = True
    audit.record(db, "email_verified", user_id=user.id)
    db.flush()
    return {"ok": True, "data": {"verified": True}}


@router.post("/logout")
def logout(request: Request, response: Response, db: DB):
    token = request.cookies.get(settings.cookie_name)
    if token:
        row = db.get(AuthSession, token_hash(token))
        if row:
            db.delete(row)
    response.delete_cookie(settings.cookie_name, path="/")
    return {"ok": True, "data": {"signed_out": True}}


@me_router.get("/me")
def me(user: CurrentUser, db: DB):
    usage_for(db, user)  # ensure today's row exists
    plan = normalise_plan(user.plan)
    return {
        "ok": True,
        "data": {
            "user": _user_out_full(db, user).model_dump(),
            "usage": usage.snapshot(db, user).as_dict(),
            "plan": {
                "id": plan,
                "features": features_for(plan),
                "is_admin": bool(getattr(user, "is_admin", False)),
            },
        },
    }


@me_router.get("/me/usage", response_model=None)
def my_usage(user: CurrentUser, db: DB) -> dict:
    snap = usage.snapshot(db, user)
    return {"ok": True, "data": UsageOut(**snap.as_dict()).model_dump()}
