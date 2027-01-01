"""Runtime configuration and the plan/credit tables.

Everything has a working default so the API boots with no .env file; a deployment
only needs to override the secret and, optionally, the database URL.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

PlanId = Literal["free", "plus", "pro", "premium"]

BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SPT_", env_file=BASE_DIR / ".env", extra="ignore")

    app_name: str = "SABAY Analytics Desk API"
    version: str = "1.0.0"
    env: Literal["dev", "prod", "test"] = "dev"

    # SQLite by default; any SQLAlchemy URL works.
    database_url: str = f"sqlite:///{(DATA_DIR / 'desk.db').as_posix()}"
    session_days: int = 30
    # Telegram delivery: without a bot token the desk reports "not configured"
    # instead of pretending a message was delivered.
    telegram_bot_token: str = ""
    cookie_name: str = "spt_session"
    cookie_secure: bool = False
    #: The desk runs behind a proxy (Next rewrites in dev, Vercel -> Render in
    #: prod), so request.client.host is the proxy's address. With this on, the
    #: rate limiters read the client address the trusted proxy appended to
    #: X-Forwarded-For (the last entry) instead of the proxy IP (F-08).
    trust_proxy_headers: bool = False

    # --- demo seed (safe by default) -------------------------------------
    # The seed creates demo@desk.local + sample history. Its documented password
    # is public, so in production the seed is OFF unless explicitly enabled, and
    # the demo account's password comes from SPT_DEMO_PASSWORD (never the default).
    # ``seed_demo``: None = auto (on outside prod, off in prod); True/False force.
    seed_demo: bool | None = None
    demo_password: str = ""

    min_password: int = 10
    tz_offset_minutes: int = 7 * 60  # Cambodia: GMT+7, no DST
    #: Background loops (alerts, broadcast, grading, plan expiry). Safe to turn
    #: off for local SQLite dev: those sweepers hold write transactions while
    #: they fetch market data and can lock the single SQLite writer for 30+ s,
    #: making /auth/register and /auth/login fail with "database is locked".
    background_jobs: bool = True

    plan_ttl_minutes: int = 90
    rechecks_per_card_per_day: int = 3
    min_rr: float = 1.35
    # Stop band, in pips of each symbol's own pip size: 10-15 pips on FX and oil.
    # Gold quotes in 0.1 units so it carries its own 100-150 pip band (10.00-15.00
    # USD) in app/services/engine.py, together with the index and crypto bands.
    stop_min_pips: float = 10
    stop_max_pips: float = 15
    signal_cooldown_stops: int = 3
    signal_cooldown_minutes: int = 120
    #: Opposite-direction signals on the same symbol are withheld from publication
    #: inside this window (prevents BUY/SELL flip-flop clutter after a whipsaw).
    signal_flip_cooldown_minutes: int = 120
    news_blackout_before_minutes: int = 30
    news_blackout_after_minutes: int = 25
    max_bars_backtest: int = 2000

    # --- historical data -------------------------------------------------
    # Ranged OHLCV is fetched from the real providers (Binance / Yahoo / Biquote)
    # and cached in memory. The deterministic tape is a test/demo fixture only:
    # it is never served on historical evaluation paths in dev/prod. Tests keep
    # the old behaviour unless they explicitly pass allow_tape=False.
    test_tape: bool = True
    history_cache_ttl_seconds: float = 300.0
    history_archive: bool = True

    # LLM decision voting: comma-separated provider ids that vote on the final
    # decision. Two independent providers must agree before a vote is accepted;
    # when a provider is unavailable the router falls back to the single-model
    # path and records that honestly in provenance.
    llm_vote_providers: str = "google,nvidia"
    llm_vote_min_samples: int = 2

    # credits — what one call of each kind costs against the plan's daily
    # allowance. Kept here so /billing/plans and the quota checks agree.
    credit_chat_question: int = 10
    credit_chart_snap: int = 30
    credit_analyzer_read: int = 40
    credit_indicator_ask: int = 10
    credit_desk_analyze: int = 15
    credit_panel: int = 60
    credit_agent_scan: int = 25
    credit_best_setup: int = 20
    credit_news_read: int = 12
    credit_event_read: int = 8
    credit_zone_explain: int = 10

    cors_origins: str = "http://localhost:3106,http://127.0.0.1:3106,http://localhost:3100,http://127.0.0.1:3100,http://localhost:3000"

    # --- e-mail (verification codes, F-09) -------------------------------
    # Optional SMTP relay. Without it the desk reports "not configured" instead
    # of pretending a code was mailed, and staff can mark an account verified
    # from the admin console.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    smtp_ssl: bool = False

    # --- bot protection (Cloudflare Turnstile, optional) ------------------
    # Dormant until BOTH are set: /login renders the free Turnstile widget and
    # the public auth endpoints require a valid token. Leave empty to keep the
    # honeypot + rate limits only (local dev and tests need no keys).
    turnstile_site_key: str = ""
    turnstile_secret: str = ""

    # --- market data (SMDI) ---------------------------------------------
    # Providers start only when explicitly switched on: a fresh checkout has no
    # credentials and should not open sockets to four vendors on boot.
    smdi_autostart: bool = False
    smdi_allow_anon: bool = False
    smdi_stale_after: float = 20.0
    smdi_offline_after: float = 120.0

    # --- Google sign-in -------------------------------------------------
    # Left empty so a fresh checkout boots without an OAuth app. Fill both
    # values in backend/.env (or the SPT_GOOGLE_* environment variables) and
    # the "Continue with Google" button on /login becomes live.
    google_client_id: str = ""
    google_client_secret: str = ""
    # Must match the redirect URI registered in the Google Cloud console.
    # Empty means "derive it from frontend_url" (see google_callback_url): the
    # flow is served through the web app's own origin, not the API port, so the
    # state cookie written at /start is still sent back on the callback.
    google_redirect_uri: str = ""
    # Where the browser lands after consent; the web app trades the handoff
    # ticket for a session cookie on its own origin.
    frontend_url: str = "http://localhost:3100"
    login_path: str = "/login"
    oauth_handoff_seconds: int = 120

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def google_callback_url(self) -> str:
        """The URI handed to Google — always on the web app's origin.

        The browser opens /api/desk/auth/google/start (proxied to this API), so
        the OAuth state cookie lands on the web origin. Google must therefore
        return to that same origin, otherwise the cookie never reaches the
        callback and every sign-in dies with "the sign-in link expired".
        """
        if self.google_redirect_uri:
            return self.google_redirect_uri
        return f"{self.frontend_url.rstrip('/')}/api/desk/auth/google/callback"

    @property
    def google_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return Settings()


settings = get_settings()


class PlanLimits:
    __slots__ = (
        "alerts",
        "analyzer_per_day",
        "analyzer_shots_per_day",
        "chat_credits_per_day",
        "price",
        "signals_per_day",
        "unlimited",
    )

    def __init__(
        self,
        signals_per_day: int,
        chat_credits_per_day: int,
        alerts: int,
        analyzer_per_day: int,
        analyzer_shots_per_day: int,
        price: float,
        unlimited: bool = False,
    ) -> None:
        self.signals_per_day = signals_per_day
        self.chat_credits_per_day = chat_credits_per_day
        self.alerts = alerts
        self.analyzer_per_day = analyzer_per_day
        self.analyzer_shots_per_day = analyzer_shots_per_day
        self.price = price
        self.unlimited = unlimited


#: The catalogue, cheapest first. Prices are USD per month, charged as one period
#: (no auto-renewal) by /billing/checkout.
PLAN_ORDER: tuple[str, ...] = ("free", "plus", "pro", "premium")

PLAN_LIMITS: dict[str, PlanLimits] = {
    #            signals  credits alerts analyzer shots price  unlimited
    "free": PlanLimits(3, 25, 20, 0, 0, 0),
    "plus": PlanLimits(10, 150, 50, 0, 0, 15),
    "pro": PlanLimits(25, 1_000, 150, 3, 30, 25),
    "premium": PlanLimits(100_000, 999_999, 100_000, 1_000, 100, 50, unlimited=True),
}

#: Which pages a plan may open. The terminal is available to everyone (it is the
#: product); the analysis desks are the paid surface. Pro unlocks them with the
#: analyzer capped per day by PLAN_LIMITS; Premium is unlimited.
FEATURE_PLANS: dict[str, tuple[str, ...]] = {
    "terminal": ("free", "plus", "pro", "premium"),
    "chart_analyzer": ("pro", "premium"),
    "signals": ("pro", "premium"),
    "news": ("pro", "premium"),
    "backtest": ("pro", "premium"),
}

PLAN_FEATURES: dict[str, dict[str, object]] = {
    "free": {
        "name": "Free",
        "label": "Try the desk, three reads a day",
        "tagline": "Terminal only — the scanner, the chart and three live reads.",
        "chart_analyzer": False,
        "signals_dashboard": False,
        "news_dashboard": False,
        "backtest": False,
        "unlimited": False,
        "highlights": [
            "3 terminal signals a day",
            "Live candles, watchlist and LLM scan",
            "Signals, news and backtest are locked",
        ],
    },
    "plus": {
        "name": "Plus",
        "label": "More room on the terminal",
        "tagline": "Ten reads a day, still terminal only.",
        "chart_analyzer": False,
        "signals_dashboard": False,
        "news_dashboard": False,
        "backtest": False,
        "unlimited": False,
        "highlights": [
            "10 terminal signals a day",
            "Everything in Free",
            "Analysis desks stay locked",
        ],
    },
    "pro": {
        "name": "Pro",
        "label": "The desks open up",
        "tagline": "25 reads a day, chart analyzer, signals and news dashboards, backtest.",
        "chart_analyzer": True,
        "signals_dashboard": True,
        "news_dashboard": True,
        "backtest": True,
        "unlimited": False,
        "highlights": [
            "25 terminal signals a day",
            "Chart analyzer 3 reads a day",
            "Signals, news and backtest dashboards",
        ],
    },
    "premium": {
        "name": "Premium",
        "label": "No ceiling",
        "tagline": "Every desk, every limit removed, 24/7 scanning.",
        "chart_analyzer": True,
        "signals_dashboard": True,
        "news_dashboard": True,
        "backtest": True,
        "unlimited": True,
        "highlights": [
            "Unlimited terminal signals",
            "Unlimited chart analyzer",
            "Signals, news, backtest and admin tools",
        ],
    },
}

#: Plans written before the rename still resolve: a paid VIP keeps the top tier.
LEGACY_PLANS: dict[str, str] = {"vip": "premium"}


def normalise_plan(plan: object) -> str:
    """Any stored plan id → one of PLAN_ORDER (legacy ids are mapped forward)."""
    if isinstance(plan, str):
        plan = LEGACY_PLANS.get(plan, plan)
        if plan in PLAN_LIMITS:
            return plan
    return "free"


def limits_for(target: object) -> PlanLimits:
    """Accept a plan id *or* a User instance.

    Call sites pass both shapes; accepting one and silently falling back to Free
    for the other is exactly the kind of bug that shows up as "I paid and nothing
    changed", so the coercion lives here.
    """
    plan = normalise_plan(getattr(target, "plan", target))
    # A staff-granted plan with an expiry ends at that moment, everywhere. This is
    # the single funnel every quota check flows through, so one check here is the
    # whole enforcement; the hourly sweep only performs the visible downgrade.
    expires_at = getattr(target, "plan_expires_at", None)
    if expires_at is not None and plan != "free" and isinstance(expires_at, int):
        # Lazy import: timeutil imports settings from this module, so a top-level
        # import would be circular. Epoch-ms comparison needs nothing else.
        import time

        if expires_at < int(time.time() * 1000):
            return PLAN_LIMITS["free"]
    return PLAN_LIMITS[plan]
