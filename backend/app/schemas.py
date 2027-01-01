"""Request/response models. Validation happens here, not in the routers."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.services.market import SYMBOLS

# Deliberately not RFC-5322 strict: the desk runs on internal domains such as
# demo@desk.local, which `email-validator` rejects as special-use. Shape + length
# is enough here; deliverability is proven by the verification mail, not by regex.
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z0-9-]{2,24}$")


def _check_email(value: str) -> str:
    value = value.strip().lower()
    if not EMAIL_RE.match(value):
        raise ValueError("enter a valid email address")
    return value


Symbol = Literal["XAUUSD", "BTCUSDT", "ETHUSDT", "EURUSD", "GBPUSD", "NAS100", "USO"]
Timeframe = Literal["5m", "15m", "1h", "4h"]


#: Passwords that are guessable no matter how many digits are appended.
_COMMON_PASSWORDS = frozenset(
    {
        "password123", "password1234", "password12345", "1234567890", "12345678910",
        "qwertyuiop", "qwerty12345", "letmein123", "welcome123", "admin12345",
        "admin123456", "iloveyou123", "sabay12345", "sabay123456", "demo12345",
        "demo123456", "changeme123", "football123", "monkey12345", "abc1234567",
        "1111111111", "0000000000", "1231231231", "aaaaaaaaaa",
    }
)


def _check_password(value: str) -> str:
    """Registration password policy: >= 10 chars, letters + digits, not a cliché."""
    if len(value) < 10:
        raise ValueError("password must be at least 10 characters")
    if value.lower() in _COMMON_PASSWORDS:
        raise ValueError("that password is too common — pick something less guessable")
    if not any(ch.isalpha() for ch in value) or not any(ch.isdigit() for ch in value):
        raise ValueError("password must contain both letters and numbers")
    return value


def password_needs_upgrade(value: str) -> bool:
    """True when a password fails the current policy (legacy weak account, RT-06)."""
    try:
        _check_password(value)
    except ValueError:
        return True
    return False


class RegisterIn(BaseModel):
    email: str = Field(min_length=5, max_length=320)
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=10, max_length=200)
    #: Honeypot: a hidden form field real browsers leave empty; bots fill it.
    website: str = Field(default="", max_length=200)
    #: Cloudflare Turnstile token (only required when the desk has Turnstile on).
    turnstile_token: str = Field(default="", max_length=2048)

    _email = field_validator("email")(_check_email)
    _password = field_validator("password")(_check_password)


class LoginIn(BaseModel):
    email: str = Field(min_length=5, max_length=320)
    password: str = Field(min_length=1, max_length=200)
    website: str = Field(default="", max_length=200)
    turnstile_token: str = Field(default="", max_length=2048)

    _email = field_validator("email")(_check_email)



class AnnotationExplainIn(BaseModel):
    """Body of POST /charts/annotations/explain (F-11: a paid call is never a GET)."""

    symbol: str = Field(min_length=2, max_length=16)
    timeframe: str = Field(default="15m", max_length=4)
    limit: int = Field(default=60, ge=1, le=200)
    invalidated: bool = False


class VerifyConfirmIn(BaseModel):
    """The 6-digit code from the verification e-mail."""

    code: str = Field(min_length=4, max_length=12)


class PasswordChangeIn(BaseModel):
    """Signed-in password change: prove the old password, meet the policy."""

    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=10, max_length=200)

    _new_password = field_validator("new_password")(_check_password)


class PasswordForgotIn(BaseModel):
    """Start a self-service reset for an address."""

    email: str = Field(min_length=5, max_length=320)
    website: str = Field(default="", max_length=200)
    turnstile_token: str = Field(default="", max_length=2048)

    _email = field_validator("email")(_check_email)


class PasswordResetIn(BaseModel):
    """Finish a self-service reset with the e-mail code and a new password."""

    email: str = Field(min_length=5, max_length=320)
    code: str = Field(min_length=4, max_length=12)
    new_password: str = Field(min_length=10, max_length=200)
    website: str = Field(default="", max_length=200)
    turnstile_token: str = Field(default="", max_length=2048)

    _email = field_validator("email")(_check_email)
    _new_password = field_validator("new_password")(_check_password)


class TwoFactorVerifyIn(BaseModel):
    """Complete a 2FA sign-in: the account address plus the e-mail code."""

    email: str = Field(min_length=5, max_length=320)
    code: str = Field(min_length=4, max_length=12)

    _email = field_validator("email")(_check_email)


class TwoFactorConfirmIn(BaseModel):
    """Confirm enrollment with the e-mail code."""

    code: str = Field(min_length=4, max_length=12)


class TwoFactorDisableIn(BaseModel):
    """Turning 2FA off needs the account password again."""

    password: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    id: str
    email: str
    name: str
    plan: str
    email_verified: bool
    #: Stored password fails the current policy — UI prompts an upgrade (RT-06).
    password_weak: bool = False
    #: Sign-in requires an e-mail code as a second factor.
    two_factor_enabled: bool = False
    #: Account logo preset (``color/icon``) or None for the initials disc.
    avatar: str | None = None
    #: The Google profile photo of the identity last signed in with, if any.
    google_picture: str | None = None
    #: When a staff-granted plan ends (epoch ms), or null for no expiry. Real
    #: purchases carry their own subscription dates; this is the granted kind.
    plan_expires_at: int | None = None


class GoogleStatusOut(BaseModel):
    """Whether the Google button can actually complete a flow on this server."""

    configured: bool
    redirect_uri: str | None = None


class GoogleExchangeIn(BaseModel):
    """Single-use ticket handed back to the web app after consent."""

    handoff: str = Field(min_length=16, max_length=200)


class UsageOut(BaseModel):
    day: str
    signals: dict
    credits: dict
    analyzer: dict
    shots: dict


class AnalyzeIn(BaseModel):
    symbol: Symbol = "XAUUSD"
    timeframe: Timeframe = "15m"
    source: Literal["terminal", "best_setup", "chart_analyzer"] = "terminal"
    playbook: str | None = Field(default=None, max_length=40)
    risk: Literal["Low", "Medium", "High"] | None = None
    mode: Literal["Scalping", "Intraday", "Swing"] | None = None


class AnalyzerIn(BaseModel):
    symbol: Symbol = "XAUUSD"
    timeframe: Timeframe = "15m"
    filename: str = Field(min_length=1, max_length=200)
    size_bytes: int = Field(ge=1, le=6 * 1024 * 1024)
    platform: Literal["MT4", "MT5", "TradingView", "other"] = "MT5"
    # The screenshot itself, base64 (no data-URI prefix needed). Optional: without
    # it the read is engine-only and says so.
    image_base64: str | None = Field(default=None, max_length=9 * 1024 * 1024)
    image_mime: Literal["image/png", "image/jpeg", "image/webp"] | None = None

    @field_validator("filename")
    @classmethod
    def _extension(cls, value: str) -> str:
        allowed = (".png", ".jpg", ".jpeg", ".webp", ".heic")
        if not value.lower().endswith(allowed):
            raise ValueError(f"file must be one of {', '.join(allowed)}")
        return value


class TradeIn(BaseModel):
    symbol: Symbol = "XAUUSD"
    side: Literal["BUY", "SELL"]
    size: float = Field(gt=0, le=1000)
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    tp1: float | None = Field(default=None, gt=0)
    tp2: float | None = Field(default=None, gt=0)
    tp3: float | None = Field(default=None, gt=0)
    card_id: str | None = None
    origin: Literal["terminal", "best_setup", "chart_analyzer", "desk", "manual"] = "manual"
    note: str | None = Field(default=None, max_length=2000)

    @field_validator("stop")
    @classmethod
    def _stop_required(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("a stop loss is required on every trade")
        return value


class TradeCloseIn(BaseModel):
    exit: float = Field(gt=0)
    state: Literal[
        "closed", "stopped", "tp1", "tp2", "tp3", "tp1_sl", "tp2_sl", "timed_out"
    ] = "closed"


def _clean_tags(value: list[str]) -> list[str]:
    out: list[str] = []
    for tag in value:
        text = str(tag).strip().lower()[:24]
        if text and text not in out:
            out.append(text)
    return out[:12]


class JournalIn(BaseModel):
    symbol: Symbol = "XAUUSD"
    side: Literal["BUY", "SELL"] = "BUY"
    setup: str = Field(min_length=1, max_length=60)
    body: str = Field(default="", max_length=4000)
    trade_id: str | None = None
    timeframe: Timeframe | None = None
    rating: int | None = Field(default=None, ge=1, le=5)
    tags: list[str] = Field(default_factory=list, max_length=12)
    thesis: str | None = Field(default=None, max_length=4000)
    review: str | None = Field(default=None, max_length=4000)
    lesson: str | None = Field(default=None, max_length=4000)

    @field_validator("tags")
    @classmethod
    def _tags(cls, value: list[str]) -> list[str]:
        return _clean_tags(value)


class JournalUpdateIn(BaseModel):
    symbol: Symbol | None = None
    side: Literal["BUY", "SELL"] | None = None
    setup: str | None = Field(default=None, min_length=1, max_length=60)
    body: str | None = Field(default=None, max_length=4000)
    trade_id: str | None = None
    timeframe: Timeframe | None = None
    rating: int | None = Field(default=None, ge=1, le=5)
    tags: list[str] | None = Field(default=None, max_length=12)
    thesis: str | None = Field(default=None, max_length=4000)
    review: str | None = Field(default=None, max_length=4000)
    lesson: str | None = Field(default=None, max_length=4000)

    @field_validator("tags")
    @classmethod
    def _tags(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else _clean_tags(value)


class AlertIn(BaseModel):
    symbol: Symbol = "XAUUSD"
    kind: Literal["Price", "Plan level", "Indicator marker", "Regime change"] = "Price"
    level: float = Field(gt=0)


class ChatIn(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    thread_id: str | None = None
    chart_snap: bool = False
    # The chart the question is about, so the assistant can read the terminal's
    # own numbers for that instrument instead of only the stored card.
    symbol: str | None = None
    timeframe: str | None = None
    snapshot: dict[str, Any] | None = None
    # The trader's explicit model choice from the chat model picker. None keeps
    # the desk's fast default (Groq qwen3.8-27b).
    provider: str | None = None
    model: str | None = None


class BacktestIn(BaseModel):
    rules: Literal["ema_pullback", "box_breakout", "macd_continue"] = "ema_pullback"
    symbol: Symbol = "XAUUSD"
    timeframe: Timeframe = "15m"
    bars: int = Field(default=500, ge=80, le=2000)
    rr: float = Field(default=1.6, ge=0.5, le=5.0)
    # Friction is a parameter, not a footnote: a strategy that only works gross has
    # not been tested. None means "use the instrument's own pip".
    spread: float | None = Field(default=None, ge=0.0, le=50.0)
    slippage: float | None = Field(default=None, ge=0.0, le=50.0)
    commission: float | None = Field(default=None, ge=0.0, le=1000.0)
    walk_forward: bool = False


class StrategyBacktestIn(BaseModel):
    """Replay one catalog strategy (99 of them), not a hand-written rule set."""

    strategy: str = Field(min_length=2, max_length=40)
    symbol: Symbol = "XAUUSD"
    timeframe: Timeframe = "15m"
    bars: int = Field(default=400, ge=120, le=1500)
    #: Cut points to replay. A cycle per bar would be minutes of CPU; the report
    #: states the sample size so nobody reads four trades as a win rate.
    samples: int = Field(default=40, ge=6, le=120)
    spread: float | None = Field(default=None, ge=0.0, le=50.0)
    slippage: float | None = Field(default=None, ge=0.0, le=50.0)
    commission: float | None = Field(default=None, ge=0.0, le=1000.0)
    walk_forward: bool = False


class BookBacktestIn(BaseModel):
    """Replay the whole strategy catalog in one shared pass over cut points."""

    symbol: Symbol = "XAUUSD"
    timeframe: Timeframe = "15m"
    bars: int = Field(default=400, ge=120, le=1500)
    samples: int = Field(default=20, ge=6, le=60)
    strategies: list[str] | None = Field(default=None, max_length=120)
    spread: float | None = Field(default=None, ge=0.0, le=50.0)
    slippage: float | None = Field(default=None, ge=0.0, le=50.0)
    commission: float | None = Field(default=None, ge=0.0, le=1000.0)
    walk_forward: bool = False


class CheckoutIn(BaseModel):
    plan: Literal["plus", "pro", "premium"]
    cycle: Literal["monthly", "yearly"] = "monthly"
    promo: str | None = Field(default=None, max_length=24)


class ConfirmPaidIn(BaseModel):
    reference: str = Field(min_length=4, max_length=40)


class AdminUserPatch(BaseModel):
    """Staff can move a trader between plans and grant admin access.

    ``plan_expires_at`` uses unset-vs-null semantics: absent means "do not touch",
    an epoch-ms timestamp means "the granted plan ends then", and ``null`` means
    "no expiry". ``plan_expires_days`` is the convenience form — the admin picks a
    duration and the desk computes the date.
    """

    plan: Literal["free", "plus", "pro", "premium"] | None = None
    is_admin: bool | None = None
    plan_expires_at: int | None = None
    plan_expires_days: int | None = Field(default=None, ge=1, le=3650)
    # Staff can confirm a trader's e-mail out of band (F-09) when the desk has
    # no SMTP relay configured.
    email_verified: bool | None = None


class CreditRequestIn(BaseModel):
    """A trader asks for extra AI credits for today."""

    amount: int = Field(ge=10, le=2000)
    reason: str = Field(min_length=5, max_length=500)


class AdminCreditDecisionIn(BaseModel):
    """Staff approves (optionally overriding the amount) or denies a request."""

    status: Literal["approved", "denied"]
    amount: int | None = Field(default=None, ge=1, le=10_000)
    note: str | None = Field(default=None, max_length=500)


class SettingsPatch(BaseModel):
    symbol: Symbol | None = None
    timeframe: Timeframe | None = None
    playbook: str | None = Field(default=None, max_length=40)
    risk: Literal["Low", "Medium", "High"] | None = None
    mode: Literal["Scalping", "Intraday", "Swing"] | None = None
    target_range: Literal["Auto range", "Fixed pips"] | None = None
    notify_email: bool | None = None
    notify_telegram: bool | None = None
    notify_regime: bool | None = None
    notify_plan_level: bool | None = None


class ProfilePatch(BaseModel):
    """The profile page's editable fields.

    ``avatar`` uses unset-vs-null semantics: absent means "do not touch", null
    means "back to the initials disc", a preset id means "that logo".
    """

    name: str | None = Field(default=None, max_length=120)
    avatar: str | None = None


class ReferralIn(BaseModel):
    event: Literal["signup"] = "signup"
    #: The referrer's code. A signup is counted against a code, never against
    #: the caller's own account — the counter must mean something.
    code: str | None = Field(default=None, max_length=32)


class TelegramLinkIn(BaseModel):
    chat_id: str | None = Field(default=None, max_length=64)


def available_symbols() -> list[dict]:
    return [
        {
            "id": s.id,
            "label": s.label,
            "digits": s.digits,
            "pip": s.pip,
            "session": s.session,
            "contract_size": s.contract_size,
        }
        for s in SYMBOLS.values()
    ]
