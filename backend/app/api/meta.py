"""Operational endpoints: health, capability map, backtest and the live tick stream."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, text

from app.core.config import PLAN_LIMITS, settings
from app.core.db import SessionLocal
from app.core.deps import DB, CurrentUser
from app.core.errors import ApiError
from app.core.plans import require_feature
from app.core.timeutil import now_ms
from app.models import NewsItem, Signal, User
from app.schemas import BacktestIn, BookBacktestIn, StrategyBacktestIn, available_symbols
from app.services import backtest as backtest_service
from app.services import grading, market

router = APIRouter(tags=["ops"])
_started = time.time()


@router.get("/health")
def health(db: DB):
    db.execute(text("SELECT 1"))
    return {
        "ok": True,
        "data": {
            "status": "ok",
            "version": settings.version,
            "env": settings.env,
            "uptime_seconds": round(time.time() - _started, 1),
            "database": "sqlite" if settings.database_url.startswith("sqlite") else "external",
            "server_time": now_ms(),
            "tz": "GMT+7",
        },
    }


@router.get("/meta")
def meta(db: DB):
    return {
        "ok": True,
        "data": {
            "product": "SABAY Analytics Desk",
            "version": settings.version,
            "tz_offset_minutes": settings.tz_offset_minutes,
            "symbols": available_symbols(),
            "timeframes": list(market.TIMEFRAMES),
            "rules": {
                "min_rr": settings.min_rr,
                "plan_ttl_minutes": settings.plan_ttl_minutes,
                "rechecks_per_card_per_day": settings.rechecks_per_card_per_day,
                "signal_cooldown_stops": settings.signal_cooldown_stops,
                "signal_cooldown_minutes": settings.signal_cooldown_minutes,
                "news_blackout_before_minutes": settings.news_blackout_before_minutes,
                "news_blackout_after_minutes": settings.news_blackout_after_minutes,
            },
            "credits": {
                "chat_question": settings.credit_chat_question,
                "chart_snap": settings.credit_chart_snap,
                "analyzer_read": settings.credit_analyzer_read,
                "indicator_ask": settings.credit_indicator_ask,
            },
            "plans": {
                plan: {
                    "signals_per_day": limits.signals_per_day,
                    "chat_credits_per_day": limits.chat_credits_per_day,
                    "alerts": limits.alerts,
                    "analyzer_per_day": limits.analyzer_per_day,
                    "price": limits.price,
                }
                for plan, limits in PLAN_LIMITS.items()
            },
            "counts": {
                "users": db.scalar(select(func.count()).select_from(User)) or 0,
                "signals": db.scalar(select(func.count()).select_from(Signal)) or 0,
                "news": db.scalar(select(func.count()).select_from(NewsItem)) or 0,
            },
        },
    }


@router.get("/backtest/presets")
def presets():
    return {
        "ok": True,
        "data": {
            "presets": [{"id": key, **value} for key, value in backtest_service.RULESETS.items()],
            "limits": {"min_bars": 80, "max_bars": settings.max_bars_backtest, "min_trades_for_win_rate": 30},
        },
    }


@router.post("/backtest")
def run_backtest(body: BacktestIn, user: CurrentUser, db: DB):
    require_feature(user, "backtest")
    result = backtest_service.run(
        rules=body.rules,
        symbol=body.symbol,
        timeframe=body.timeframe,
        bars=body.bars,
        rr=body.rr,
        spread=body.spread,
        slippage=body.slippage,
        commission=body.commission,
        walk_forward=body.walk_forward,
    )
    return {"ok": True, "data": result}


@router.get("/backtest/strategies")
def backtest_strategies():
    """Every strategy the desk ships, so the backtester can offer all of them."""
    from app.services import strategy_backtest

    return {
        "ok": True,
        "data": {
            "strategies": strategy_backtest.catalog(),
            "families": strategy_backtest.families(),
        },
    }


@router.post("/backtest/strategy")
def run_strategy_backtest(body: StrategyBacktestIn, user: CurrentUser, db: DB):
    from app.services import strategy_backtest

    require_feature(user, "backtest")
    result = strategy_backtest.run(
        body.strategy,
        symbol=body.symbol,
        timeframe=body.timeframe,
        bars=body.bars,
        samples=body.samples,
        spread=getattr(body, "spread", None),
        slippage=getattr(body, "slippage", None),
        commission=getattr(body, "commission", None),
        walk_forward=getattr(body, "walk_forward", False),
    )
    if result.get("ok") is False:
        error = result["error"]
        code = str(error.get("code") or "bad_request")
        # An unknown strategy is a 404; a bad window or missing data is a 400.
        raise ApiError("not_found" if code == "unknown_strategy" else code, error.get("message", "replay failed"))
    return {"ok": True, "data": result}


@router.post("/backtest/strategy/book")
def run_book_backtest(body: BookBacktestIn, user: CurrentUser, db: DB):
    """Replay every strategy on shared cut points and rank strategies/families."""
    from app.services import strategy_backtest

    require_feature(user, "backtest")
    result = strategy_backtest.run_book(
        symbol=body.symbol,
        timeframe=body.timeframe,
        bars=body.bars,
        samples=body.samples,
        strategies=body.strategies,
        spread=body.spread,
        slippage=body.slippage,
        commission=body.commission,
        walk_forward=body.walk_forward,
    )
    if result.get("ok") is False:
        error = result["error"]
        code = str(error.get("code") or "bad_request")
        raise ApiError("not_found" if code == "unknown_strategy" else code, error.get("message", "replay failed"))
    return {"ok": True, "data": result}


@router.get("/track-record/summary")
def record_summary(db: DB):
    # Read-only: grading runs in the background worker, never on a GET.
    return {"ok": True, "data": {w: grading.track_record(db, w) for w in ("7d", "30d", "all")}}


@router.get("/stream")
async def stream(symbol: str = Query(default="XAUUSD"), interval_ms: int = Query(default=2000, ge=500, le=10_000)):
    """Server-sent events: a price tick every `interval_ms`, plus the active news flag."""
    info = market.symbol_info(symbol)

    async def events() -> AsyncIterator[bytes]:
        try:
            while True:
                at = now_ms()
                with SessionLocal() as db:
                    event = None
                    from app.services.plans import active_news_event

                    event = active_news_event(db, at)
                payload = {
                    "symbol": info.id,
                    "price": market.quote(info.id, at),
                    "at": at,
                    "session": market.session_now(at),
                    "news_blackout": None if event is None else {"name": event.name, "release_at": event.release_at},
                }
                yield f"event: tick\ndata: {json.dumps(payload)}\n\n".encode()
                await asyncio.sleep(interval_ms / 1000)
        except asyncio.CancelledError:  # client went away
            return

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


@router.get("/strategies")
def strategies():
    """Every strategy the desk can run, grouped for the terminal's playbook picker.

    Public and straight from the engine registry: if an engine is registered it
    appears here, and selecting it makes the card actually run that engine.
    """
    from app.engines.bootstrap import ENGINE_REGISTRY

    engines = ENGINE_REGISTRY.catalog()
    rows = [
        {
            "id": engine.id,
            "name": engine.name,
            "category": engine.category,
            "summary": engine.description,
            "min_bars": engine.min_bars,
            "tags": engine.tags,
        }
        for engine in engines
    ]
    rows.sort(key=lambda row: (row["category"], row["name"]))
    return {
        "ok": True,
        "data": {
            "count": len(rows),
            "auto": {"id": "auto", "name": "Auto (AI picks best)"},
            "strategies": rows,
            "categories": sorted({row["category"] for row in rows}),
        },
    }
