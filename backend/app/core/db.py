"""Database engine, session factory and declarative base."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import Integer, create_engine, event, inspect
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    pass


@compiles(Integer, "postgresql")
def _integer_as_bigint(element, compiler, **kw):  # pragma: no cover - dialect hook
    """Compile ``Integer`` to BIGINT on PostgreSQL.

    SQLite's INTEGER is 64-bit; PostgreSQL's is 32-bit. Every epoch column in
    this schema holds milliseconds (1.8e12), which overflows a 4-byte INT, so
    the generic type maps to the same 64-bit range the SQLite file had — no
    per-column edits across the models, and no range change on either side.
    """
    return "BIGINT"


def _make_engine(url: str):
    if url.startswith("sqlite:///"):
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        # Bounded but roomy pool: a burst of page loads runs several requests per
        # user in parallel, and the old default (5 + 10 overflow) queued them
        # until the 30 s pool timeout. LIFO keeps the hot connections hot.
        engine = create_engine(
            url,
            echo=False,
            future=True,
            connect_args={"check_same_thread": False},
            pool_size=15,
            max_overflow=30,
            pool_timeout=15,
            pool_use_lifo=True,
        )

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_connection, _record):  # pragma: no cover - driver hook
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            # A strategy scan writes for many seconds while other requests keep
            # writing; 5 s made those writers fail with 'database is locked' and
            # the terminal showed a raw 500 instead of a read.
            cursor.execute("PRAGMA busy_timeout=30000")
            # WAL + NORMAL is durable enough for this workload and removes an
            # fsync from every commit (much faster under concurrent writes).
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA cache_size=-32000")
            cursor.execute("PRAGMA temp_store=MEMORY")
            cursor.close()

        return engine
    # Postgres / Neon: recycle before Neon's idle scale-to-zero drops a pooled
    # connection, and pre-ping so a recycled socket is replaced instead of
    # raising on the next request. The pool is sized for the threadpool's
    # concurrency so parallel page loads wait on the DB instead of the pool.
    return create_engine(
        url,
        echo=False,
        future=True,
        pool_pre_ping=True,
        pool_recycle=240,
        pool_size=10,
        max_overflow=20,
        pool_timeout=15,
        pool_use_lifo=True,
    )


engine = _make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_db() -> None:
    """Create tables. Import the model module first so metadata is populated."""
    from app import models  # noqa: F401  (import side-effect: register tables)
    from app.engines import learning_models  # noqa: F401  (engine signal/lesson tables)

    Base.metadata.create_all(bind=engine)
    _add_missing_columns()


#: Columns added after the first release. `create_all` never alters an existing
#: table, so a small idempotent pass keeps old databases usable without Alembic.
_ADDED_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("users", "is_admin", "BOOLEAN NOT NULL DEFAULT 0"),
    # Added with the unified strategy layer: regime at publication time, so
    # performance can be broken down per market state. Nullable: historical rows
    # stay NULL rather than being given an invented regime.
    ("signals", "regime", "VARCHAR(24)"),
    # Added with plan enforcement on the terminal: the read a plan last paid for,
    # so refreshing the same bar does not burn a second signal.
    ("usage_daily", "last_signal_key", "VARCHAR(64)"),
    # Staff-approved AI credit requests add to this day's credit ceiling only.
    ("usage_daily", "credits_bonus", "INTEGER NOT NULL DEFAULT 0"),
    # Admin visibility: signup address and latest sign-in address/timestamp.
    ("users", "signup_ip", "VARCHAR(64)"),
    ("users", "last_ip", "VARCHAR(64)"),
    ("users", "last_seen_at", "INTEGER"),
    # Added with self-learning memory: a stable key per derived lesson.
    ("engine_lessons", "dedupe_key", "VARCHAR(120)"),
    # Provenance of a graded signal. Demo/seed history must never drive the desk's
    # gating: a synthetic record that benches a real lane is worse than no record.
    ("signals", "source", "VARCHAR(16)"),
    # Added with Telegram signal broadcast: delivery stamp, so a signal is sent once.
    ("signals", "notified_at", "INTEGER"),
    # Added with desk-wide broadcasting: one result message per signal, and the
    # evidence that justified the entry.
    ("signals", "result_notified_at", "INTEGER"),
    ("signals", "why_json", "TEXT"),
    ("signals", "order_type", "VARCHAR(12)"),
    # Added with MAE/MFE capture: how far a trade went for and against before it
    # settled. Nullable: historical rows stay unknown rather than being invented.
    ("signals", "mfe_r", "FLOAT"),
    ("signals", "mae_r", "FLOAT"),
    # Three-target ladder (TP3 is the 2R final target); legacy rows stay NULL and are derived on read.
    ("cards", "tp3", "FLOAT"),
    ("trades", "tp3", "FLOAT"),
    ("agent_reads", "tp3", "FLOAT"),
    # Added with per-milestone results: which outcome was already announced.
    ("signals", "result_state", "VARCHAR(16)"),
    # Added with the profile page: the account logo is a preset id, not a URL.
    ("users", "avatar", "VARCHAR(120)"),
    # Added with staff-granted plans: when a granted paid plan ends, or NULL.
    ("users", "plan_expires_at", "INTEGER"),
    # Added with UI diagnostics: the shared gate ladder's rung, strength and grade
    # travel with the stored card instead of disappearing after creation.
    ("cards", "tier", "VARCHAR(32)"),
    ("cards", "tier_label", "VARCHAR(120)"),
    ("cards", "strength", "FLOAT"),
    ("cards", "grade", "VARCHAR(4)"),
    ("cards", "trade_ready", "BOOLEAN"),
    ("cards", "warnings_json", "TEXT"),
    # Added with the F-02 referral fix: when a referral code paid its reward.
    ("referrals", "rewarded_at", "INTEGER"),
    # Self-service security: e-mail 2FA, weak-password upgrade prompt, expiry reminder.
    ("users", "two_factor_enabled", "BOOLEAN NOT NULL DEFAULT 0"),
    ("users", "password_weak", "BOOLEAN NOT NULL DEFAULT 0"),
    ("users", "plan_reminded_at", "INTEGER"),
    # One verification-code table now serves verify / password_reset / 2fa.
    ("email_verifications", "purpose", "VARCHAR(24) NOT NULL DEFAULT 'verify'"),
    # Professional journal review fields. Nullable: older notes keep working.
    ("journal", "timeframe", "VARCHAR(8)"),
    ("journal", "rating", "INTEGER"),
    ("journal", "tags_json", "TEXT"),
    ("journal", "thesis", "TEXT"),
    ("journal", "review", "TEXT"),
    ("journal", "lesson", "TEXT"),
    ("journal", "updated_at", "INTEGER"),
)


def _add_missing_columns() -> None:
    from sqlalchemy import text

    inspector = inspect(engine)
    is_pg = engine.dialect.name == "postgresql"
    with engine.begin() as conn:
        for table, column, ddl in _ADDED_COLUMNS:
            existing = {col["name"] for col in inspector.get_columns(table)}
            if column in existing:
                continue
            # The DDL below is written for SQLite. On PostgreSQL a BOOLEAN
            # default must be a boolean literal, and an epoch-ms column must be
            # 64-bit (see _integer_as_bigint for why a plain INTEGER will not do).
            if is_pg and ddl.upper().startswith("BOOLEAN"):
                ddl = ddl.replace("DEFAULT 0", "DEFAULT FALSE")
            if is_pg and ddl.upper() == "INTEGER":
                ddl = "BIGINT"
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
        if is_pg:
            # Chart Analyzer provenance uses chart_analyzer_image/live (21 chars);
            # the original VARCHAR(16) was too narrow for Postgres.
            conn.execute(text("ALTER TABLE signals ALTER COLUMN source TYPE VARCHAR(32)"))
        # Seeded history has no card and no user: mark it so it can be excluded.
        conn.execute(
            text(
                "UPDATE signals SET source = 'seed' "
                "WHERE source IS NULL AND card_id IS NULL AND user_id IS NULL"
            )
        )
