"""Local persistent archive of validated provider bars.

The providers cap how far back one request can reach (Biquote publishes a bounded
window; Yahoo caps intraday spans). This module keeps every validated real bar the
desk has already seen in the existing SQLite/Postgres database (additive
``history_bars`` table) so coverage grows over time and survives restarts.

Rules:
* Only bars that already passed ``feed._validate_history_bars`` are written.
* The synthetic tape is never written here.
* Any database failure degrades to "no archive" and never breaks a read.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.db import SessionLocal
from app.models import HistoryBar

ARCHIVE_SOURCE = "local_archive"


def read(symbol: str, timeframe: str, start_ms: int, end_ms: int) -> dict[str, Any]:
    """Archived bars for [start_ms, end_ms], oldest first. Empty on any failure."""
    try:
        db = SessionLocal()
        try:
            rows = db.scalars(
                select(HistoryBar)
                .where(
                    HistoryBar.symbol == symbol.upper(),
                    HistoryBar.timeframe == timeframe,
                    HistoryBar.t >= int(start_ms),
                    HistoryBar.t <= int(end_ms),
                )
                .order_by(HistoryBar.t.asc())
            ).all()
            bars = [
                {"t": int(row.t), "o": row.o, "h": row.h, "l": row.l, "c": row.c, "v": row.v}
                for row in rows
            ]
            providers = sorted({str(row.provider) for row in rows if row.provider})
            return {
                "bars": bars,
                "count": len(bars),
                "earliest": bars[0]["t"] if bars else None,
                "latest": bars[-1]["t"] if bars else None,
                "providers": providers,
            }
        finally:
            db.close()
    except Exception:
        return {"bars": [], "count": 0, "earliest": None, "latest": None, "providers": []}


def upsert(
    symbol: str,
    timeframe: str,
    bars: list[dict[str, Any]],
    *,
    provider: str | None,
    provider_symbol: str | None = None,
    basis: str | None = None,
    fetched_at: int | None = None,
) -> int:
    """Insert or refresh archived bars for one instrument/timeframe. Returns rows written."""
    if not bars:
        return 0
    written = 0
    try:
        db = SessionLocal()
        try:
            dialect = db.bind.dialect.name if db.bind is not None else ""
            now = int(fetched_at or 0)
            rows = [
                {
                    "symbol": symbol.upper()[:32],
                    "timeframe": timeframe[:8],
                    "t": int(bar["t"]),
                    "o": float(bar["o"]),
                    "h": float(bar["h"]),
                    "l": float(bar["l"]),
                    "c": float(bar["c"]),
                    "v": float(bar.get("v") or 0.0),
                    "provider": (provider or "")[:24] or None,
                    "provider_symbol": (provider_symbol or "")[:32] or None,
                    "basis": (basis or "")[:24] or None,
                    "fetched_at": now,
                }
                for bar in bars
            ]
            if dialect == "sqlite":
                for chunk_start in range(0, len(rows), 400):
                    chunk = rows[chunk_start : chunk_start + 400]
                    stmt = sqlite_insert(HistoryBar).values(chunk)
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["symbol", "timeframe", "t"],
                        set_={
                            "o": stmt.excluded.o,
                            "h": stmt.excluded.h,
                            "l": stmt.excluded.l,
                            "c": stmt.excluded.c,
                            "v": stmt.excluded.v,
                            "provider": stmt.excluded.provider,
                            "provider_symbol": stmt.excluded.provider_symbol,
                            "basis": stmt.excluded.basis,
                            "fetched_at": stmt.excluded.fetched_at,
                        },
                    )
                    db.execute(stmt)
                    written += len(chunk)
                db.commit()
            else:  # pragma: no cover - PostgreSQL/other dialect: portable upsert
                from sqlalchemy.dialects.postgresql import insert as pg_insert

                for chunk_start in range(0, len(rows), 400):
                    chunk = rows[chunk_start : chunk_start + 400]
                    pg_stmt: Any = pg_insert(HistoryBar).values(chunk)
                    pg_stmt = pg_stmt.on_conflict_do_update(
                        index_elements=["symbol", "timeframe", "t"],
                        set_={
                            "o": pg_stmt.excluded.o,
                            "h": pg_stmt.excluded.h,
                            "l": pg_stmt.excluded.l,
                            "c": pg_stmt.excluded.c,
                            "v": pg_stmt.excluded.v,
                            "provider": pg_stmt.excluded.provider,
                            "provider_symbol": pg_stmt.excluded.provider_symbol,
                            "basis": pg_stmt.excluded.basis,
                            "fetched_at": pg_stmt.excluded.fetched_at,
                        },
                    )
                    db.execute(pg_stmt)
                    written += len(chunk)
                db.commit()
        finally:
            db.close()
    except Exception:
        return 0
    return written


def counts() -> dict[str, Any]:
    """Operator snapshot: rows and distinct symbols/timeframes in the archive."""
    try:
        db = SessionLocal()
        try:
            total = db.scalar(select(func.count()).select_from(HistoryBar)) or 0
            series = db.execute(
                select(HistoryBar.symbol, HistoryBar.timeframe, func.count())
                .group_by(HistoryBar.symbol, HistoryBar.timeframe)
                .order_by(HistoryBar.symbol, HistoryBar.timeframe)
            ).all()
            return {
                "bars": int(total),
                "series": [
                    {"symbol": row[0], "timeframe": row[1], "bars": int(row[2])} for row in series
                ],
            }
        finally:
            db.close()
    except Exception:
        return {"bars": 0, "series": []}
