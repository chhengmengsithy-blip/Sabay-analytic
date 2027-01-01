"""SQLAlchemy models — one file, because the desk is one small schema.

Naming notes:
* `Session` is the auth session; `DBSession` (in db.py) is the SQLAlchemy one.
* Every money/price column is REAL; every timestamp is epoch milliseconds (int)
  so the JSON boundary needs no timezone guessing.
"""

from __future__ import annotations

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    plan: Mapped[str] = mapped_column(String(16), default="free", nullable=False)
    #: Desk staff only: unlocks /admin (plan changes, usage, user lookup).
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    #: Second factor: sign-in also needs a 6-digit e-mail code when enabled.
    two_factor_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    #: The stored password fails the current registration policy (legacy account),
    #: so the UI prompts the owner to change it (RT-06).
    password_weak: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    #: When the 3-day "your granted plan ends soon" reminder was last delivered.
    plan_reminded_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: The account logo: one of AVATAR_PRESETS as ``color/icon`` (e.g. ``gold/candle``),
    #: or NULL for the default initials disc. Never a URL — nothing to fetch, nothing to leak.
    avatar: Mapped[str | None] = mapped_column(String(120), nullable=True)
    #: When a staff-granted paid plan ends (epoch ms), or NULL for "no expiry" —
    #: which is what every real purchase uses, because subscriptions carry their
    #: own dates. An expired plan reads as Free everywhere via limits_for().
    plan_expires_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: Client address recorded at signup and on the latest successful sign-in.
    #: Populated from the trusted proxy header when configured; never exposed publicly.
    signup_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_seen_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    deleted_at: Mapped[int | None] = mapped_column(Integer, nullable=True)

    settings: Mapped[UserSettings] = relationship(back_populates="user", uselist=False)


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    user_agent: Mapped[str | None] = mapped_column(String(200), nullable=True)


class UserSettings(Base):
    __tablename__ = "user_settings"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16), default="XAUUSD", nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), default="15m", nullable=False)
    playbook: Mapped[str] = mapped_column(String(40), default="Auto (AI picks best)", nullable=False)
    risk: Mapped[str] = mapped_column(String(12), default="Medium", nullable=False)
    mode: Mapped[str] = mapped_column(String(12), default="Intraday", nullable=False)
    target_range: Mapped[str] = mapped_column(String(24), default="Auto range", nullable=False)
    notify_email: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_telegram: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_regime: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notify_plan_level: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    telegram_chat_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    telegram_linked_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[int] = mapped_column(Integer, nullable=False)

    user: Mapped[User] = relationship(back_populates="settings")


class UsageDaily(Base):
    __tablename__ = "usage_daily"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    signals_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    credits_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    analyzer_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    shots_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    #: The last read this plan actually paid for, as `symbol:timeframe:as_of`.
    #: Re-reading the same bar is free: a refresh is not a new signal.
    last_signal_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: Extra AI credits granted by staff for this day only (from a credit request).
    credits_bonus: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class CreditRequest(Base):
    """A trader asking for extra AI credits today, decided by staff.

    Approval adds the granted amount to today's ``UsageDaily.credits_bonus`` so
    the extra allowance expires with the day instead of becoming a permanent plan
    change. Every decision carries the staff id, note and timestamp.
    """

    __tablename__ = "credit_requests"
    __table_args__ = (
        Index("ix_credit_requests_status_created", "status", "created_at"),
        Index("ix_credit_requests_user_created", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="pending", nullable=False)
    admin_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    granted_amount: Mapped[int | None] = mapped_column(Integer, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    decided_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Card(Base):
    __tablename__ = "cards"
    __table_args__ = (
        UniqueConstraint("user_id", "symbol", "timeframe", "candle_ts", "source", name="uq_card_candle"),
        Index("ix_cards_user_created", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # TRADE_NOW | PLAN | RESTING | REFUSED
    direction: Mapped[str] = mapped_column(String(4), nullable=False)  # BUY | SELL
    entry: Mapped[float] = mapped_column(Float, nullable=False)
    entry_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    entry_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop: Mapped[float] = mapped_column(Float, nullable=False)
    tp1: Mapped[float] = mapped_column(Float, nullable=False)
    tp2: Mapped[float] = mapped_column(Float, nullable=False)
    tp3: Mapped[float | None] = mapped_column(Float, nullable=True)
    rr: Mapped[float] = mapped_column(Float, nullable=False)
    factors_met: Mapped[int] = mapped_column(Integer, nullable=False)
    factors_total: Mapped[int] = mapped_column(Integer, nullable=False)
    conviction: Mapped[str] = mapped_column(String(12), nullable=False)
    cautions_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    refusal_reason: Mapped[str | None] = mapped_column(String(120), nullable=True)
    valid_until: Mapped[int] = mapped_column(Integer, nullable=False)
    cancel_if: Mapped[str] = mapped_column(String(200), nullable=False)
    alert_at: Mapped[float] = mapped_column(Float, nullable=False)
    # Session labels run up to "London / New York overlap" (25 chars). SQLite never
    # enforced the old 16, so the column has to be wide enough for PostgreSQL to accept.
    session: Mapped[str] = mapped_column(String(32), nullable=False)
    playbook: Mapped[str] = mapped_column(String(40), nullable=False)
    structure: Mapped[str] = mapped_column(Text, nullable=False)
    smart_money: Mapped[str] = mapped_column(Text, nullable=False)
    reasoning: Mapped[str] = mapped_column(Text, nullable=False)
    #: Diagnostics from the shared structural gate (nullable for legacy cards).
    tier: Mapped[str | None] = mapped_column(String(32), nullable=True)
    tier_label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    strength: Mapped[float | None] = mapped_column(Float, nullable=True)
    grade: Mapped[str | None] = mapped_column(String(4), nullable=True)
    trade_ready: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    warnings_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    rechecks_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    recheck_day: Mapped[str | None] = mapped_column(String(10), nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="terminal", nullable=False)
    candle_ts: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[int] = mapped_column(Integer, nullable=False)


class CardEvent(Base):
    __tablename__ = "card_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    detail: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)


class Trade(Base):
    __tablename__ = "trades"
    __table_args__ = (Index("ix_trades_user_opened", "user_id", "opened_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    card_id: Mapped[str | None] = mapped_column(ForeignKey("cards.id", ondelete="SET NULL"), nullable=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    size: Mapped[float] = mapped_column(Float, nullable=False)
    entry: Mapped[float] = mapped_column(Float, nullable=False)
    exit: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop: Mapped[float] = mapped_column(Float, nullable=False)
    tp1: Mapped[float | None] = mapped_column(Float, nullable=True)
    tp2: Mapped[float | None] = mapped_column(Float, nullable=True)
    tp3: Mapped[float | None] = mapped_column(Float, nullable=True)
    r_multiple: Mapped[float | None] = mapped_column(Float, nullable=True)
    # How the trade got there: maximum favourable / adverse excursion in R. A stop-out
    # that was 0.9R up first is a different failure from one that never worked.
    mfe_r: Mapped[float | None] = mapped_column(Float, nullable=True)
    mae_r: Mapped[float | None] = mapped_column(Float, nullable=True)
    state: Mapped[str] = mapped_column(String(12), nullable=False)  # open | tp1 | closed | stopped
    origin: Mapped[str] = mapped_column(String(24), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    opened_at: Mapped[int] = mapped_column(Integer, nullable=False)
    closed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


class JournalEntry(Base):
    __tablename__ = "journal"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    trade_id: Mapped[str | None] = mapped_column(ForeignKey("trades.id", ondelete="SET NULL"), nullable=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    setup: Mapped[str] = mapped_column(String(60), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    # Professional review fields (nullable so older free-text entries stay valid).
    timeframe: Mapped[str | None] = mapped_column(String(8), nullable=True)
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tags_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    thesis: Mapped[str | None] = mapped_column(Text, nullable=True)
    review: Mapped[str | None] = mapped_column(Text, nullable=True)
    lesson: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    level: Mapped[float] = mapped_column(Float, nullable=False)
    state: Mapped[str] = mapped_column(String(12), default="armed", nullable=False)
    card_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    fired_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Signal(Base):
    """A published, graded setup. Only filled + closed rows count in statistics."""

    __tablename__ = "signals"
    __table_args__ = (Index("ix_signals_opened", "opened_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    card_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    user_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str] = mapped_column(String(4), nullable=False)
    entry: Mapped[float] = mapped_column(Float, nullable=False)
    target: Mapped[float] = mapped_column(Float, nullable=False)
    stop: Mapped[float] = mapped_column(Float, nullable=False)
    conviction: Mapped[str] = mapped_column(String(12), nullable=False)
    cautions_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    playbook: Mapped[str] = mapped_column(String(40), nullable=False)
    #: Market regime recorded when the signal was published ("TRENDING_UP",
    #: "RANGE", ...). Nullable on purpose: signals published before this column
    #: existed must stay unknown rather than be back-filled with a guess.
    regime: Mapped[str | None] = mapped_column(String(24), nullable=True)
    #: Execution type: "MARKET" fills at the publication quote, "LIMIT" only on a
    #: touch. Nullable for legacy rows; the grader infers from ``kind`` when unset.
    order_type: Mapped[str | None] = mapped_column(String(12), nullable=True)
    #: Provenance: "seed" for demo history, "live" for a published card. Demo rows
    #: are excluded from lane benching and family weights.
    source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: When this signal was pushed to Telegram (NULL = not sent yet). Stamped so a
    #: restart or a second worker cannot send the same setup twice.
    notified_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: When its *outcome* was pushed. One message per milestone: TP1, then TP2 or the
    #: stop. `result_state` remembers which milestone was announced, so TP1 does not
    #: swallow the TP2 message that follows it.
    result_notified_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: Why the desk took it, as JSON text (family confirmations, regime, score).
    #: Stored so the message is reproducible after a restart.
    why_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # not_filled | pending | open | tp1 | tp2_hit | tp3 | tp2 | tp2_sl | tp1_sl | sl | timed_out
    opened_at: Mapped[int] = mapped_column(Integer, nullable=False)
    closed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    r_multiple: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: Maximum favourable / adverse excursion in R before the outcome settled.
    #: Captured by ``grading.persist_grade`` when the migrated columns exist.
    mfe_r: Mapped[float | None] = mapped_column(Float, nullable=True)
    mae_r: Mapped[float | None] = mapped_column(Float, nullable=True)
    filled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class AgentRead(Base):
    """One six-agent analysis, kept so a decision has a history.

    A ``NO_SETUP`` carries no prices, so it cannot live in ``signals`` (which is a
    graded plan). It still has to be recorded: "we said wait here" is exactly what
    the decision history and the accuracy review are made of. Priced decisions keep
    their levels, and ``card_id`` links back to the card that was published.
    """

    __tablename__ = "agent_reads"
    __table_args__ = (Index("ix_agent_reads_created", "created_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    card_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    decision: Mapped[str] = mapped_column(String(12), nullable=False)
    entry: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop: Mapped[float | None] = mapped_column(Float, nullable=True)
    tp1: Mapped[float | None] = mapped_column(Float, nullable=True)
    tp2: Mapped[float | None] = mapped_column(Float, nullable=True)
    tp3: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    reasons: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    missing_agents: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    data_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    source: Mapped[str] = mapped_column(String(24), default="api", nullable=False)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)


class ChatThread(Base):
    __tablename__ = "chat_threads"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    thread_id: Mapped[str] = mapped_column(
        ForeignKey("chat_threads.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(8), nullable=False)  # user | desk
    body: Mapped[str] = mapped_column(Text, nullable=False)
    credits: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)


class Subscription(Base):
    __tablename__ = "subscriptions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    plan: Mapped[str] = mapped_column(String(16), nullable=False)
    cycle: Mapped[str] = mapped_column(String(8), nullable=False)  # monthly | yearly
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    reference: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    state: Mapped[str] = mapped_column(String(16), nullable=False)  # pending | paid | expired
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    activated_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expires_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Referral(Base):
    __tablename__ = "referrals"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    code: Mapped[str] = mapped_column(String(24), nullable=False, unique=True)
    signups: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    # F-02: the moment this code paid its one-time reward, or NULL. Guarded by a
    # conditional UPDATE so a reward can never be claimed twice, even after the
    # referrer is later downgraded.
    rewarded_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


class ReferralSignup(Base):
    """One counted signup per (referral, referred account).

    F-02: the signups counter used to be a button anyone could press thirty
    times. A signup now requires the referrer's code, cannot come from the
    referrer themselves, and is counted once per referred account.
    """

    __tablename__ = "referral_signups"
    __table_args__ = (UniqueConstraint("referral_id", "user_id", name="uq_referral_signup"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    referral_id: Mapped[str] = mapped_column(ForeignKey("referrals.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)


class NewsItem(Base):
    __tablename__ = "news"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tag: Mapped[str] = mapped_column(String(16), nullable=False)
    headline_en: Mapped[str] = mapped_column(Text, nullable=False)
    headline_kh: Mapped[str] = mapped_column(Text, nullable=False)
    hot: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    published_at: Mapped[int] = mapped_column(Integer, nullable=False)


class Pulse(Base):
    __tablename__ = "pulse"

    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    bias: Mapped[str] = mapped_column(String(10), nullable=False)
    factors: Mapped[str] = mapped_column(String(40), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    key_level: Mapped[float] = mapped_column(Float, nullable=False)
    updated_at: Mapped[int] = mapped_column(Integer, nullable=False)


class NewsEvent(Base):
    __tablename__ = "news_events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    when_text: Mapped[str] = mapped_column(String(60), nullable=False)
    release_at: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    lean: Mapped[str | None] = mapped_column(String(4), nullable=True)
    factors: Mapped[str] = mapped_column(String(40), nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    actual: Mapped[str | None] = mapped_column(String(20), nullable=True)


class BacktestRun(Base):
    __tablename__ = "backtests"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    rules: Mapped[str] = mapped_column(String(60), nullable=False)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    bars: Mapped[int] = mapped_column(Integer, nullable=False)
    rr: Mapped[float] = mapped_column(Float, nullable=False)
    metrics_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)


class EmailVerification(Base):
    """One live e-mail verification code per request (F-09).

    The code itself is never stored: only its SHA-256. A code expires after 15
    minutes, is consumed on the first success, and locks after a handful of
    wrong guesses so it cannot be brute-forced.
    """

    __tablename__ = "email_verifications"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    #: Which flow owns this code: ``verify``, ``password_reset`` or ``2fa``.
    purpose: Mapped[str] = mapped_column(String(24), default="verify", nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[int] = mapped_column(Integer, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    consumed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


class LoginThrottle(Base):
    """Persistent failed-auth throttle with progressive lockout (Phase 6).

    The in-memory minute buckets stop bursts; this table stops the next window.
    One row per key (``email:<sha256>``, ``ip:<sha256>``): it survives a process
    restart and is shared across workers, so rotating IPs or restarting the API
    cannot reset an account's lockout. Rows carry no raw address — only a hash.
    """

    __tablename__ = "login_throttles"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    strikes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[int] = mapped_column(Integer, nullable=False)


class GoogleIdentity(Base):
    """Google account linked to a desk user.

    `sub` is Google's stable subject id — the only key that survives an email
    change on their side, so it is the primary key here rather than the address.
    One desk user may own several Google subjects (work and personal mailbox).
    """

    __tablename__ = "google_identities"

    sub: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    picture: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    last_login_at: Mapped[int] = mapped_column(Integer, nullable=False)


class OAuthHandoff(Base):
    """Short-lived, single-use ticket passed back to the web app after consent.

    The API and the website can live on different hosts, so the session cookie
    cannot simply be set during the Google callback: it has to be minted by the
    web origin. The callback redirects with a ticket, the page trades it for a
    session through the same-origin proxy, and the row is burned on first use.
    """

    __tablename__ = "oauth_handoffs"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    next_path: Mapped[str] = mapped_column(String(200), nullable=False, default="/dashboard")
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    used_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)

class HistoryBar(Base):
    """Validated provider OHLCV persisted for reuse across restarts.

    Additive table owned by the history archive (``services/history_archive.py``).
    One row per (symbol, timeframe, bar-open ms). Only real provider bars that
    passed validation are written here; the synthetic tape never reaches it.
    """

    __tablename__ = "history_bars"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    timeframe: Mapped[str] = mapped_column(String(8), primary_key=True)
    t: Mapped[int] = mapped_column(Integer, primary_key=True)
    o: Mapped[float] = mapped_column(Float, nullable=False)
    h: Mapped[float] = mapped_column(Float, nullable=False)
    l: Mapped[float] = mapped_column(Float, nullable=False)  # noqa: E741 - OHLC column name
    c: Mapped[float] = mapped_column(Float, nullable=False)
    v: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    provider: Mapped[str | None] = mapped_column(String(24), nullable=True)
    provider_symbol: Mapped[str | None] = mapped_column(String(32), nullable=True)
    basis: Mapped[str | None] = mapped_column(String(24), nullable=True)
    fetched_at: Mapped[int] = mapped_column(Integer, nullable=False)


class AnalyzerJob(Base):
    """Durable Chart Analyzer job record (survives a backend restart).

    The live job state still lives in memory for fast progress polling; every
    transition is mirrored here so a completed read can be retrieved after a
    restart, and an interrupted run reports itself as interrupted rather than
    vanishing.
    """

    __tablename__ = "analyzer_jobs"
    __table_args__ = (Index("ix_analyzer_jobs_user_started", "user_id", "started"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    stage: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    stage_label: Mapped[str] = mapped_column(String(120), nullable=False, default="Queued")
    stage_detail_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    steps_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    steps_planned_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    started: Mapped[int] = mapped_column(Integer, nullable=False)
    finished: Mapped[int | None] = mapped_column(Integer, nullable=True)
    data_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class AnalyzerFeedback(Base):
    """Trader rating on one Chart Analyzer read (helpful / not helpful).

    Feeds the desk's memory block on later reads of the same pair: a repeated
    source of bad reads gets flagged to the decision model, good reads reinforce.
    One row per job (a changed rating updates the same row).
    """

    __tablename__ = "analyzer_feedback"
    __table_args__ = (Index("ix_analyzer_feedback_user_pair", "user_id", "symbol", "timeframe"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    rating: Mapped[str] = mapped_column(String(8), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[int] = mapped_column(Integer, nullable=False)
