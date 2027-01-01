"""Live market data endpoints.

These are the only routes that touch an external provider, and they are public
(no session) because a price is not private data. The response always says where
the number came from: `live: true` with the provider ticker, or `live: false`
when the desk fell back to its deterministic tape.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import uuid
from typing import Any

from fastapi import APIRouter, Query, Request

from app.core.deps import DB, OptionalUser, client_ip
from app.core.errors import ApiError
from app.core.timeutil import now_ms
from app.engines.llm import memory as desk_memory
from app.services import (
    analysis,
    calendar,
    decision,
    desk_ai,
    desk_llm,
    engine,
    event_desk,
    feed,
    market,
    market_hours,
    sentiment,
    structural,
    usage,
)

router = APIRouter(prefix="/markets", tags=["markets"])
log = logging.getLogger("spt.markets")


def _require_known_symbol(symbol: str) -> str:
    """Reject an unknown instrument instead of silently answering XAUUSD (RT-02)."""
    canonical = market.canonical_symbol(symbol)
    if canonical not in market.SYMBOLS:
        raise ApiError("bad_request", "Unknown instrument. Pick one of the symbols on the desk.")
    return canonical


@router.get("/quotes")
def quotes(symbol: str | None = Query(default=None, max_length=32)):
    """Last price and session change for every symbol on the desk.

    Pass ``symbol`` to filter to one instrument; an unknown symbol is a 400 rather
    than a silent fallback.
    """
    rows = market.live_quotes()
    if symbol is not None and str(symbol).strip():
        wanted = _require_known_symbol(symbol)
        rows = [row for row in rows if row.get("symbol") == wanted]
    return {
        "ok": True,
        "data": {
            "live": bool(rows),
            "server_time": now_ms(),
            "quotes": rows,
            "symbols": [
                {
                    "id": info.id,
                    "label": info.label,
                    "digits": info.digits,
                    "pip": info.pip,
                    "session": info.session,
                }
                for info in market.SYMBOLS.values()
            ],
        },
    }


@router.get("/candles")
def candles(
    symbol: str = Query(default="XAUUSD"),
    timeframe: str = Query(default="15m"),
    count: int = Query(default=200, ge=20, le=800),
):
    """Real OHLC bars for one instrument and timeframe."""
    if str(symbol).strip():
        _require_known_symbol(symbol)
    info = market.symbol_info(symbol)
    tf = timeframe if timeframe in market.TIMEFRAMES else "15m"
    chart = market.chart(info.id, tf, count)
    quote = feed.quote(info.id)
    if chart is None:
        # Provider refused and nothing is cached: an empty series with an honest
        # status beats a fabricated one.
        return {
            "ok": True,
            "data": {
                "symbol": info.id,
                "timeframe": tf,
                "digits": info.digits,
                "live": False,
                "quote": quote,
                "source": market.source(info.id),
                "candles": [],
                "forming": None,
                "data_status": "OFFLINE",
                "provider": None,
                "provider_symbol": None,
                "received_at": None,
                "provider_ts": None,
                "age_ms": None,
                "cache_age_ms": None,
                "closed_count": 0,
            },
        }
    return {
        "ok": True,
        "data": {
            "symbol": info.id,
            "timeframe": tf,
            "digits": info.digits,
            "live": quote is not None,
            "quote": quote,
            "source": market.source(info.id),
            # closed bars only — this is what the engines may use
            "candles": chart["candles"],
            "closed_count": len(chart["candles"]),
            # the bar that is still forming; display only, never analysed
            "forming": chart["forming"],
            "data_status": chart["data_status"],
            "provider": chart["provider"],
            "provider_symbol": chart["provider_symbol"],
            "received_at": chart["received_at"],
            "provider_ts": chart["provider_ts"],
            "age_ms": chart["age_ms"],
            "cache_age_ms": chart["cache_age_ms"],
        },
    }


@router.get("/calendar")
def economic_calendar(impact: str = Query(default="High"), limit: int = Query(default=80, ge=1, le=200)):
    """This week's releases. `available: false` means the provider refused — it is
    not the same thing as "no events", and the UI keeps them distinct."""
    data = calendar.week()
    now_ms = market.now_ms()
    rows = [
        e
        for e in data["events"]
        if e["impact"].lower() in ("high", "medium") and e["ts"] >= now_ms - 36 * 3_600_000
    ]
    if impact.lower() in ("high", "medium", "low"):
        rows = [e for e in rows if e["impact"].lower() == impact.lower()]
    return {
        "ok": True,
        "data": {
            "available": data["available"],
            "stale": data.get("stale", False),
            "fetched_at": data.get("fetched_at"),
            "error": data.get("error"),
            "events": rows[:limit],
            "upcoming": calendar.upcoming(limit=6),
        },
    }


@router.get("/analysis")
def analysis_read(
    db: DB,
    user: OptionalUser,
    symbol: str = Query(default="XAUUSD"),
    timeframe: str = Query(default="15m"),
    risk: str = Query(default="Medium"),
    playbook: str | None = Query(default=None, max_length=40),
):
    """The SABAY reasoning panel: decision, evidence, conflicts, invalidation.

    ``playbook`` may be any strategy id from ``/strategies``. That strategy is
    then actually run over the same bars, and its own verdict and evidence are
    attached — the picker is not decoration.
    """
    info = market.symbol_info(symbol)
    payload = analysis.analyze(symbol=info.id, timeframe=timeframe, risk=risk)
    payload["source"] = market.source(info.id)
    strategy = None
    if playbook and engine.resolve_strategy(playbook):
        bars = market.candles(info.id, timeframe, 120)
        if bars:
            card = engine.analyze(
                symbol=info.id,
                timeframe=timeframe,
                playbook=playbook,
                risk=risk,
                mode="Intraday",
                candle_ts=int(bars[-1]["t"]),
            )
            strategy = card.strategy
    payload["strategy"] = strategy
    # Record exactly which data snapshot produced this read, so a stored result
    # can never be mistaken for one computed on fresher bars.
    chart = market.chart(info.id, timeframe, 60)
    payload["snapshot"] = (
        {
            "symbol": info.id,
            "timeframe": timeframe,
            "provider": chart["provider"],
            "provider_symbol": chart["provider_symbol"],
            "data_status": chart["data_status"],
            "received_at": chart["received_at"],
            "provider_ts": chart["provider_ts"],
            "closed_bars": len(chart["candles"]),
            "forming_excluded": True,
        }
        if chart
        else {"symbol": info.id, "timeframe": timeframe, "data_status": "OFFLINE", "closed_bars": 0}
    )
    events = calendar.week()["events"]
    if events:
        now = market.now_ms()
        payload["events"] = analysis.markers_from_calendar(events, now - 3 * 86_400_000, now + 3 * 86_400_000)
    else:
        payload["events"] = []
    # This endpoint is the free read; the published card (POST /cards/analyze)
    # is the one that spends a signal, and only when the card is trade-ready.
    # A PLAN or NO_SETUP read therefore costs nothing, and a Terminal press
    # cannot be charged twice for the same setup. A plan at zero is refused
    # here with 402 before the read is handed out, not after.
    if user is not None:
        quota = usage.snapshot(db, user)
        trade_ready = bool(payload["decision"].get("trade_ready")) and not analysis.is_refused(
            payload["decision"]["direction"]
        )
        if trade_ready and quota.signals_left <= 0:
            raise ApiError(
                "quota_exceeded",
                "You have reached your plan's daily signal limit. Resets midnight GMT+7.",
                {
                    "limit": quota.signals_limit,
                    "used": quota.signals_used,
                    "reason": "signal_limit",
                },
            )
        payload["quota"] = quota.as_dict()
    return {"ok": True, "data": payload}


@router.get("/session")
def market_session(symbol: str = Query(default="XAUUSD")):
    """Open/closed state and exchange-holiday guard for one instrument."""
    info = market.symbol_info(symbol)
    return {
        "ok": True,
        "data": market_hours.state(info.id, now_ms(), getattr(info, "session", "")),
    }


@router.get("/plan")
def market_plan(
    symbol: str = Query(default="XAUUSD"),
    timeframe: str = Query(default="15m"),
    risk: str = Query(default="Medium"),
):
    """The one shared structural plan for a pair, without quota or an LLM call.

    Terminal, Chart Analyzer and the Chart page all read this same gate-ladder
    decision. The chart polls it instead of the strategy sweep so the trade drawn
    on the glass is the plan the other two surfaces publish.
    """
    info = market.symbol_info(symbol)
    tf = timeframe if timeframe in market.TIMEFRAMES else "15m"
    payload = analysis.analyze(symbol=info.id, timeframe=tf, risk=risk)
    decision = payload.get("decision") or {}
    return {
        "ok": True,
        "data": {
            "symbol": info.id,
            "timeframe": tf,
            "as_of": payload.get("as_of"),
            "direction": decision.get("direction"),
            "order_type": decision.get("order_type"),
            "entry": decision.get("entry"),
            "stop": decision.get("stop"),
            "tp1": decision.get("tp1"),
            "tp2": decision.get("tp2"),
            "tp3": decision.get("tp3"),
            "rr": decision.get("rr"),
            "tier": decision.get("tier"),
            "tier_label": decision.get("tier_label"),
            "engine": decision.get("engine"),
            "engine_version": decision.get("engine_version"),
            "engine_label": decision.get("engine_label"),
            "trade_ready": decision.get("trade_ready"),
            "strength": decision.get("strength"),
            "grade": decision.get("grade"),
            "source": "shared structural gate ladder",
        },
    }


GOLD_FOCUS_TIMEFRAMES = ("5m", "15m", "30m", "1h", "4h")


@router.get("/gold-focus")
def gold_focus():
    """XAUUSD across every published timeframe, scored by the same shared gate.

    The gold desk view: one fast read of all five timeframes with the structural
    card's own tier, grade, strength and trade-ready flag. No quota, no LLM, no
    second opinion - the same gate Terminal and Chart use. "best" is the
    strongest trade-ready row, or null when gold is ranging/contracting.
    """
    symbol = "XAUUSD"
    info = market.symbol_info(symbol)
    now = now_ms()
    price = market.quote(symbol, now)
    rows: list[dict[str, Any]] = []
    for timeframe in GOLD_FOCUS_TIMEFRAMES:
        row: dict[str, Any] = {
            "timeframe": timeframe,
            "available": False,
            "direction": None,
            "trade_ready": False,
            "tier": None,
            "tier_label": None,
            "grade": None,
            "strength": None,
            "strength_score": None,
            "order_type": None,
            "entry": None,
            "stop": None,
            "tp1": None,
            "tp2": None,
            "tp3": None,
            "rr": None,
            "trigger": None,
            "warnings": [],
            "reason": None,
        }
        try:
            bars = market.candles(symbol, timeframe, 260)
            if len(bars) < structural.MIN_FALLBACK_BARS:
                row["reason"] = (
                    f"{len(bars)} bars is not enough for a gold read "
                    f"(needs {structural.MIN_FALLBACK_BARS})."
                )
                rows.append(row)
                continue
            htf_bars = (
                decision.fetch_htf_bars(symbol, timeframe)
                if decision.higher_timeframe(timeframe)
                else None
            )
            setup = structural.evaluate_any(
                symbol=symbol,
                timeframe=timeframe,
                bars=bars,
                digits=info.digits,
                price=price,
                htf_bars=htf_bars,
            )
            card = setup.card
            if not setup.found or card is None:
                row["reason"] = setup.reason or "no structural setup on this series."
                rows.append(row)
                continue
            row.update(
                {
                    "available": True,
                    "direction": card.get("direction"),
                    "trade_ready": bool(card.get("trade_ready")),
                    "tier": card.get("tier"),
                    "tier_label": card.get("tier_label"),
                    "grade": card.get("grade"),
                    "strength": card.get("strength"),
                    "strength_score": card.get("strength_score"),
                    "order_type": card.get("order_type"),
                    "entry": card.get("entry"),
                    "stop": card.get("stop"),
                    "tp1": card.get("tp1"),
                    "tp2": card.get("tp2"),
                    "tp3": card.get("tp3"),
                    "rr": card.get("rr"),
                    "trigger": card.get("trigger"),
                    "warnings": list(card.get("warnings") or [])[:3],
                    "reason": card.get("trigger_note") or None,
                }
            )
        except Exception as exc:  # a dead feed is reported, never invented
            row["reason"] = f"gold read unavailable ({type(exc).__name__})."
        rows.append(row)
    ready = [row for row in rows if row.get("trade_ready")]
    ready.sort(key=lambda row: float(row.get("strength_score") or 0), reverse=True)
    return {
        "ok": True,
        "data": {
            "symbol": symbol,
            "engine": structural.GATE_ENGINE,
            "engine_version": structural.ENGINE_VERSION,
            "engine_label": structural.ENGINE_LABEL,
            "price": price,
            "as_of": now,
            "ready": len(ready),
            "best": ready[0] if ready else None,
            "rows": rows,
        },
    }


@router.post("/ask")
async def ask_desk(payload: dict, user: OptionalUser = None):
    """A real model turn grounded in the live read.

    F-07: this route used to have no limiter at all. Signed-in callers get a
    per-user bucket; anonymous callers share one small anon bucket so the
    public endpoint stays usable without being an open provider tap.
    """
    question = str(payload.get("question") or "").strip()[:600]
    symbol = str(payload.get("symbol") or "XAUUSD")
    timeframe = str(payload.get("timeframe") or "15m")
    risk = str(payload.get("risk") or "Medium")
    if not question:
        return {"ok": False, "error": {"code": "empty_question", "message": "Ask something first."}}
    ask_key = f"ask:{user.id}" if user is not None else "anon:ask"
    if not desk_ai._allow(ask_key):
        return {"ok": False, "error": {"code": "rate_limited", "message": "Too many questions; wait a moment."}}

    result = await desk_ai.ask(question, symbol, timeframe, risk)
    body = {
        "answer": result["answer"],
        "engine": result["engine"],
        "model": result["model"],
        "provider": result["provider"],
        "elapsed_ms": result["elapsed_ms"],
        "configured": result["configured"],
        "context": {
            "symbol": result["context"]["symbol"],
            "timeframe": result["context"]["timeframe"],
            "decision": result["context"]["decision"]["direction"],
            "confidence": result["context"]["decision"]["confidence"],
            "spot": result["context"]["spot"],
        },
    }
    if result.get("error"):
        body["error"] = result["error"]
    return {"ok": True, "data": body}


@router.post("/analyze")
async def analyze_with_llm(db: DB, user: OptionalUser, payload: dict | None = None) -> dict:
    """Deterministic read **plus** an LLM desk read grounded in engines, macro and news.

    The deterministic part is returned even when every model provider is down; the
    `ai` block then says `engine: "fallback"` and carries the reason, so the UI can
    never present a template as a model answer.
    """
    body = payload or {}
    symbol = market.symbol_info(str(body.get("symbol") or "XAUUSD")).id
    timeframe = str(body.get("timeframe") or "15m")
    risk = str(body.get("risk") or "Medium")
    if timeframe not in market.TIMEFRAMES:
        return {"ok": False, "error": {"code": "bad_timeframe", "message": f"unsupported timeframe {timeframe!r}"}}
    # F-07: anonymous callers share a separate anon bucket; their traffic can
    # never consume the per-symbol budget signed-in users read with.
    bucket_key = f"analyze:{symbol}:{timeframe}" if user is not None else f"anon:analyze:{symbol}:{timeframe}"
    if not desk_ai._allow(bucket_key):
        return {"ok": False, "error": {"code": "rate_limited", "message": "Too many reads; wait a moment."}}
    async with usage.charged(db, user, "desk_analyze") as note:
        base = await asyncio.to_thread(analysis.analyze, symbol=symbol, timeframe=timeframe, risk=risk)
        base["source"] = market.source(symbol)
        # Market, limit or plan — the card engine decides, and the terminal shows it.
        base["execution"] = await asyncio.to_thread(
            engine.preview_execution,
            symbol=symbol,
            timeframe=timeframe,
            risk=risk,
            playbook=str(body.get("playbook") or "Auto (AI picks best)"),
            mode=str(body.get("mode") or "Intraday"),
        )
        ai = await desk_llm.ai_read(
            symbol,
            timeframe,
            risk,
            deep=bool(body.get("deep")),
            profile=str(body.get("profile") or "") or None,
            style=str(body.get("style") or "") or None,
            # Self-learning: the model is told what this desk has measured about its
            # own closed reads on this pair. None when there is no history, so an
            # empty memory can never read as a model opinion.
            memory=desk_memory.prompt_block(db, symbol, timeframe),
        )
        return {"ok": True, "data": {"read": base, "ai": ai, "quota": note.as_dict() if note else None}}


# The six-agent panel takes 12-40 s. A single long request dies at the web
# proxy's 30 s ceiling (measured: 500 / "socket hang up"), so the panel is a job:
# start it, then poll. The job store is in-process and pruned on every start.
_PANEL_JOBS: dict[str, dict[str, Any]] = {}
# Tasks are kept referenced until they finish: an unreferenced task can be
# garbage-collected mid-flight, which would leave a job stuck at "running".
_PANEL_TASKS: set[asyncio.Task[None]] = set()
_PANEL_TTL_SECONDS = 600.0


def _prune_jobs() -> None:
    cutoff = now_ms() - _PANEL_TTL_SECONDS * 1000
    for key in [k for k, job in _PANEL_JOBS.items() if job["started"] < cutoff]:
        _PANEL_JOBS.pop(key, None)


async def _run_panel(
    job_id: str, symbol: str, timeframe: str, risk: str, memory_block: str | None = None
) -> None:
    job = _PANEL_JOBS.get(job_id)
    if job is None:
        return
    try:
        ai = await desk_llm.ai_read(
            symbol,
            timeframe,
            risk,
            deep=True,
            memory=memory_block,
        )
    except Exception as exc:  # a crashed panel reports itself, it does not hang
        # F-14: log the detail, return a generic message to the caller.
        log.warning("panel job failed: %s", type(exc).__name__)
        job.update(status="failed", error="The panel could not finish. Please try again.", finished=now_ms())
        return
    job.update(status="done", ai=ai, finished=now_ms())


@router.post("/panel")
async def start_panel(db: DB, user: OptionalUser, payload: dict | None = None) -> dict:
    """Start the six-agent panel and return a job id immediately."""
    body = payload or {}
    symbol = market.symbol_info(str(body.get("symbol") or "XAUUSD")).id
    timeframe = str(body.get("timeframe") or "15m")
    risk = str(body.get("risk") or "Medium")
    if timeframe not in market.TIMEFRAMES:
        return {"ok": False, "error": {"code": "bad_timeframe", "message": f"unsupported timeframe {timeframe!r}"}}
    bucket_key = f"panel:{symbol}:{timeframe}" if user is not None else f"anon:panel:{symbol}:{timeframe}"
    if not desk_ai._allow(bucket_key):
        return {"ok": False, "error": {"code": "rate_limited", "message": "Too many panels; wait a moment."}}
    async with usage.charged(db, user, "panel") as note:
        _prune_jobs()
        job_id = uuid.uuid4().hex[:12]
        _PANEL_JOBS[job_id] = {
            "status": "running",
            "started": now_ms(),
            "user_id": user.id if user is not None else None,
            "symbol": symbol,
            "timeframe": timeframe,
            "ai": None,
            "error": None,
        }
        memory = desk_memory.prompt_block(db, symbol, timeframe)
        task = asyncio.create_task(_run_panel(job_id, symbol, timeframe, risk, memory))
        _PANEL_TASKS.add(task)
        task.add_done_callback(_PANEL_TASKS.discard)
        return {
            "ok": True,
            "data": {
                "job_id": job_id,
                "status": "running",
                "symbol": symbol,
                "timeframe": timeframe,
                "quota": note.as_dict() if note else None,
            },
        }


@router.get("/panel/{job_id}")
def panel_status(job_id: str, user: OptionalUser = None) -> dict:
    """Poll one panel job: running, done (with the full `ai` block) or failed."""
    job = _PANEL_JOBS.get(job_id)
    # F-10: a job an account started is readable only by that account. An
    # anonymous job (no owner) stays readable by whoever holds its random id.
    owner = job.get("user_id") if job is not None else None
    if job is None or (owner is not None and owner != (user.id if user is not None else None)):
        return {"ok": False, "error": {"code": "unknown_job", "message": "that panel job is gone; start a new one"}}
    payload = {
        "job_id": job_id,
        "status": job["status"],
        "symbol": job["symbol"],
        "timeframe": job["timeframe"],
        "error": job.get("error"),
        "elapsed_ms": int((job.get("finished") or now_ms()) - job["started"]),
    }
    if job["status"] == "done":
        payload["ai"] = job["ai"]
    return {"ok": True, "data": payload}


@router.post("/best-setup")
async def best_setup(db: DB, user: OptionalUser, payload: dict | None = None) -> dict:
    """Compare timeframes with engines, then let one model call rank them."""
    body = payload or {}
    symbol = market.symbol_info(str(body.get("symbol") or "XAUUSD")).id
    risk = str(body.get("risk") or "Medium")
    raw = body.get("timeframes") or ["5m", "15m", "1h"]
    timeframes = tuple(tf for tf in raw if tf in market.TIMEFRAMES)[:4] or ("5m", "15m", "1h")
    best_key = f"best:{symbol}" if user is not None else f"anon:best:{symbol}"
    if not desk_ai._allow(best_key):
        return {"ok": False, "error": {"code": "rate_limited", "message": "Too many scans; wait a moment."}}
    async with usage.charged(db, user, "best_setup") as note:
        result = await desk_llm.best_setup(symbol, risk, timeframes)
        result["quota"] = note.as_dict() if note else None
        return {"ok": True, "data": result}


@router.get("/news")
def market_news(symbol: str = Query(default="XAUUSD"), limit: int = Query(default=8, ge=1, le=30)) -> dict:
    """Headlines that mention this instrument, with source and age.

    `available: false` means the feeds refused or nothing relevant arrived; the
    desk never fills the gap with a headline it did not read.
    """
    info = market.symbol_info(symbol)
    return {"ok": True, "data": desk_llm.symbol_news(info.id, limit)}


@router.get("/events")
async def high_impact_events(limit: int = Query(default=12, ge=1, le=40), include_past: bool = True) -> dict:
    """The releases a desk trades, in Cambodia time, with an automatic read.

    Only CPI / PPI / PCE / NFP / FOMC / GDP / retail / ISM / claims / inventories
    class events survive the filter — the provider's bond auctions and USDA
    inspections are dropped, not shown. As a release enters its window the desk
    asks one model what each exposed instrument leans toward.
    """
    return {"ok": True, "data": await event_desk.board(limit=limit, include_past=include_past)}


@router.get("/events/{event_id}/read")
async def high_impact_event_read(event_id: str, db: DB, user: OptionalUser) -> dict:
    """Read one event on demand (bypasses the 10-minute cache)."""
    listing = event_desk.events(limit=40, include_low_grade=True)
    row = next((item for item in listing["events"] if item["id"] == event_id), None)
    if row is None:
        return {"ok": False, "error": {"code": "not_found", "message": "That release is not in the current window."}}
    event_key = f"event:{event_id}" if user is not None else f"anon:event:{event_id}"
    if not desk_ai._allow(event_key):
        return {"ok": False, "error": {"code": "rate_limited", "message": "Too many event reads; wait a moment."}}
    async with usage.charged(db, user, "event_read"):
        read = await event_desk.read(row, force=True)
    return {"ok": True, "data": {**row, "read": read}}


@router.get("/news/impact")
def news_impact(limit: int = Query(default=24, ge=1, le=60)) -> dict:
    """Headlines tagged with the instruments they mention.

    Relevance is keyword-based (`gold`, `bitcoin`, `euro`, ...) so a reader can see
    *why* a headline is attached to a symbol, and an untagged headline is not shown
    at all rather than guessed at.
    """
    return {"ok": True, "data": desk_llm.news_impact(limit)}


@router.post("/news/analyze")
async def news_analyze(db: DB, user: OptionalUser, payload: dict | None = None) -> dict:
    """One gated model call: how do these headlines lean, per instrument?"""
    body = payload or {}
    items = body.get("items")
    if not isinstance(items, list) or not items:
        impact = desk_llm.news_impact(int(body.get("limit") or 12))
        items = impact.get("items") or []
    focus = [str(symbol) for symbol in (body.get("symbols") or []) if symbol]
    news_key = "news:analyze" if user is not None else "anon:news:analyze"
    if not desk_ai._allow(news_key):
        return {"ok": False, "error": {"code": "rate_limited", "message": "Too many news reads; wait a moment."}}
    async with usage.charged(db, user, "news_read") as note:
        result = await desk_llm.news_read(items, focus=focus or None)
        if note is not None:
            result["quota"] = note.as_dict()
        return {"ok": True, "data": result}


@router.get("/diagnostics")
def market_diagnostics():
    """Freshness, cache age and breaker state per symbol. No secrets, no payloads."""
    return {"ok": True, "data": market.diagnostics()}


@router.get("/sentiment")
def desk_sentiment(symbol: str = Query(default="XAUUSD")):
    """Regime strip: real Fear & Greed plus volatility and trend read from bars."""
    info = market.symbol_info(symbol)
    return {"ok": True, "data": sentiment.snapshot(info.id)}


@router.get("/status")
def status():
    """Provider health, so the UI can label a fallback as a fallback."""
    payload = feed.status()
    return {"ok": True, "data": payload}


# --------------------------------------------------------------------------- read


def _ema(values: list[float], span: int) -> float:
    k = 2 / (span + 1)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def _rsi(values: list[float], period: int = 14) -> float:
    gains = losses = 0.0
    for i in range(1, period + 1):
        delta = values[i] - values[i - 1]
        gains += max(delta, 0.0)
        losses += max(-delta, 0.0)
    if losses == 0:
        return 100.0
    rs = (gains / period) / (losses / period)
    return 100 - 100 / (1 + rs)


def _atr(bars: list[dict], period: int = 14) -> float:
    ranges = []
    for prev, bar in itertools.pairwise(bars):
        ranges.append(max(bar["h"] - bar["l"], abs(bar["h"] - prev["c"]), abs(bar["l"] - prev["c"])))
    window = ranges[-period:]
    return sum(window) / len(window) if window else 0.0


@router.get("/read")
def read(
    symbol: str = Query(default="XAUUSD"),
    timeframe: str = Query(default="15m"),
    risk: str = Query(default="Medium"),
):
    """One desk read computed from the real bars.

    No seed, no stored state: the direction comes from the actual EMA/RSI/ATR of
    the series that was just fetched, and the levels are ATR multiples of the last
    close. It is analysis, not advice, and it is reproducible from the same bars.
    """
    info = market.symbol_info(symbol)
    tf = timeframe if timeframe in market.TIMEFRAMES else "15m"
    bars = market.candles(info.id, tf, 220)
    quote = feed.quote(info.id)
    if len(bars) < 60:
        return {"ok": False, "error": {"code": "no_data", "message": "Not enough real bars for this symbol."}}

    closes = [b["c"] for b in bars]
    last = closes[-1]
    ema20, ema50 = _ema(closes[-60:], 20), _ema(closes[-120:], 50)
    rsi = _rsi(closes[-15:])
    atr = _atr(bars[-30:]) or abs(last) * 0.002
    hi = max(b["h"] for b in bars[-40:])
    lo = min(b["l"] for b in bars[-40:])

    bullish = ema20 > ema50
    direction = "BUY" if bullish else "SELL"
    drift = (last - ema50) / max(atr, 1e-9)

    risk_mult = {"Low": 0.9, "Medium": 1.1, "High": 1.35}.get(risk, 1.1)
    stop_dist = round(atr * 1.5 * risk_mult, info.digits)
    entry = round(last, info.digits)
    stop = round(entry - stop_dist if direction == "BUY" else entry + stop_dist, info.digits)
    from app.engines.targets import TP_R, ladder_prices

    tp1, tp2, tp3 = (
        round(value, info.digits) for value in ladder_prices(direction, entry, stop_dist, TP_R)
    )

    factors = [
        {"name": "Trend alignment", "met": bullish == (last > ema20), "value": round(ema20, info.digits)},
        {"name": "Momentum (RSI)", "met": (rsi > 52) if bullish else (rsi < 48), "value": round(rsi, 1)},
        {"name": "Volatility (ATR)", "met": atr > abs(last) * 0.0004, "value": round(atr, info.digits)},
        {
            "name": "Structure",
            "met": (last >= hi * 0.995) if bullish else (last <= lo * 1.005),
            "value": round(hi if bullish else lo, info.digits),
        },
        {"name": "Distance from mean", "met": abs(drift) < 2.5, "value": round(drift, 2)},
    ]
    met = sum(1 for f in factors if f["met"])
    read_text = (
        f"{info.label} is {'above' if bullish else 'below'} its 50-EMA on {tf}; RSI {rsi:.0f} and ATR "
        f"{atr:.{info.digits}f}. A {direction} at {entry} risks {stop_dist:.{info.digits}f} to the stop, "
        f"with targets TP1 {tp1}, TP2 {tp2} and TP3 {tp3}. "
        f"{met}/{len(factors)} rules agree."
    )

    return {
        "ok": True,
        "data": {
            "symbol": info.id,
            "timeframe": tf,
            "digits": info.digits,
            "direction": direction,
            "entry": entry,
            "stop": stop,
            "tp1": tp1,
            "tp2": tp2,
            "tp3": tp3,
            "rr": round(abs(tp3 - entry) / max(stop_dist, 1e-9), 2),
            "factors": factors,
            "factors_met": met,
            "factors_total": len(factors),
            "atr": round(atr, info.digits),
            "rsi": round(rsi, 1),
            "ema20": round(ema20, info.digits),
            "ema50": round(ema50, info.digits),
            "reasoning": read_text,
            "live": quote is not None,
            "source": market.source(info.id),
            "as_of": bars[-1]["t"],
        },
    }


# ------------------------------------------------------------ Biquote feed
@router.get("/biquote/status")
def biquote_status(symbol: str = Query(default="")):
    """Provider, connection, market state and measured freshness (Phases 7-8).

    Public on purpose: the same block is what the chart header prints, and a
    closed market or a stale tick must be visible without an account. Pass
    ``?symbol=`` for a specific instrument; the default is the primary one.
    """
    resolved = symbol.strip().upper() or None
    return {"ok": True, "data": feed.biquote.snapshot(resolved)}


# N-06: anonymous SSE holders are capped per client and overall so a handful of
# connections cannot pin every worker task. Single-process app → a plain dict.
_ACTIVE_STREAMS: dict[str, int] = {}
MAX_STREAMS_PER_IP = 6
MAX_STREAMS_TOTAL = 240


def _stream_key(request: Request) -> str:
    """Bucket for one viewer's SSE quota.

    The web app proxies every browser stream through its own server, so all
    users arrive from loopback. Counting them under the small per-IP cap would
    lock out the seventh viewer; they share the global cap instead, while any
    direct internet client still gets its own per-IP bucket.
    """
    ip = client_ip(request)
    if ip in {"127.0.0.1", "::1", "::ffff:127.0.0.1", "local"}:
        return "proxy"
    return ip


def _reserve_stream(ip: str) -> bool:
    if sum(_ACTIVE_STREAMS.values()) >= MAX_STREAMS_TOTAL:
        return False
    limit = MAX_STREAMS_TOTAL if ip == "proxy" else MAX_STREAMS_PER_IP
    if _ACTIVE_STREAMS.get(ip, 0) >= limit:
        return False
    _ACTIVE_STREAMS[ip] = _ACTIVE_STREAMS.get(ip, 0) + 1
    return True


def _release_stream(ip: str) -> None:
    remaining = _ACTIVE_STREAMS.get(ip, 1) - 1
    if remaining <= 0:
        _ACTIVE_STREAMS.pop(ip, None)
    else:
        _ACTIVE_STREAMS[ip] = remaining


@router.get("/stream")
async def stream(
    request: Request,
    symbol: str = Query(default="XAUUSD"),
    timeframe: str = Query(default="1m"),
):
    """Server-sent events: validated ticks, closed candles and feed status.

    The frontend never opens its own provider connection — it reads this stream,
    which is fed by the single managed Biquote socket in the backend.
    """
    import asyncio
    import json

    from fastapi.responses import StreamingResponse

    ip = _stream_key(request)
    if not _reserve_stream(ip):
        raise ApiError(
            "rate_limited",
            "Too many live market streams are open. Close a chart tab and retry.",
            {"retry": "stream"},
        )

    info = market.symbol_info(symbol)
    tf = timeframe if timeframe in market.TIMEFRAMES else "1m"
    configured = feed.FEED.get(info.id)
    use_biquote = configured is not None and configured.provider == "biquote"

    async def events():
        last_tick = -1
        last_candle: tuple[Any, ...] | None = None
        last_status = None
        last_snapshot: tuple[Any, Any, Any, Any] | None = None
        heartbeat = 0.0
        try:
            while True:
                now = now_ms()
                if use_biquote:
                    snapshot = feed.biquote.snapshot(info.id)
                    if snapshot["data_status"] != last_status:
                        last_status = snapshot["data_status"]
                        status_payload = {
                            "provider": "biquote",
                            "status": last_status,
                            "connection": snapshot["connection"],
                            "market_state": snapshot["market_state"],
                            "data_status": last_status,
                            "last_tick_at": snapshot["last_tick_at"],
                            "last_tick_age_ms": snapshot["last_tick_age_ms"],
                            "bid": snapshot["bid"],
                            "ask": snapshot["ask"],
                            "mid": snapshot["mid"],
                            "spread": snapshot["spread"],
                            "feed_source": snapshot["feed_source"],
                            "last_candle_at": snapshot["last_candle_at"],
                            "last_candle_age_ms": snapshot["last_candle_age_ms"],
                            "reconnects": snapshot["reconnects"],
                            "server_time": snapshot["server_time"],
                        }
                        yield ("event: status\ndata: " + json.dumps(status_payload) + "\n\n").encode()
                    number = feed.biquote.tick_number(info.id)
                    if number != last_tick:
                        last_tick = number
                        tick = feed.biquote.latest_tick(info.id)
                        if tick is not None:
                            payload = {
                                "symbol": info.id,
                                "bid": tick["bid"],
                                "ask": tick["ask"],
                                "mid": tick["mid"],
                                "spread": tick["spread"],
                                "source": tick["source"],
                                "ts": tick["ts"],
                                "received_at": tick["received_at"],
                                "provider_age_ms": max(0, now - int(tick["ts"])),
                            }
                            yield f"event: tick\ndata: {json.dumps(payload)}\n\n".encode()

                    series = feed.biquote.bars(tf, 2, symbol=info.id)
                    if series is not None:
                        candles = series["candles"]
                        candle_key = (
                            len(candles),
                            candles[-1]["t"] if candles else None,
                            series["forming"]["t"] if series["forming"] else None,
                        )
                        if candle_key != last_candle:
                            last_candle = candle_key
                            payload = {
                                "symbol": info.id,
                                "timeframe": tf,
                                "candle": candles[-1] if candles else None,
                                "forming": series["forming"],
                                "provider": series["provider"],
                                "data_status": series["data_status"],
                            }
                            yield f"event: candle\ndata: {json.dumps(payload)}\n\n".encode()
                else:
                    # Non-Biquote symbols: poll the desk feed at a sane cadence and
                    # label the provider that actually answered.
                    quote = feed.quote(info.id)
                    chart = market.chart(info.id, tf, 2)
                    payload = {
                        "symbol": info.id,
                        "price": (quote or {}).get("price"),
                        "provider": (quote or {}).get("provider"),
                        "data_status": (quote or {}).get("data_status"),
                        "bid": None,
                        "ask": None,
                        "mid": (quote or {}).get("price"),
                        "spread": None,
                        "source": (quote or {}).get("note"),
                        "ts": (quote or {}).get("provider_ts"),
                        "forming": (chart or {}).get("forming"),
                        "candle": ((chart or {}).get("candles") or [None])[-1],
                        "timeframe": tf,
                    }
                    # Polled symbols often have nothing new between loops; only
                    # send when the price, provider timestamp or bar actually
                    # changed so idle viewers do not re-render twice a second.
                    snapshot_key = (
                        payload["ts"],
                        payload["mid"],
                        payload["candle"]["t"] if payload["candle"] else None,
                        payload["forming"]["t"] if payload["forming"] else None,
                    )
                    if snapshot_key != last_snapshot:
                        last_snapshot = snapshot_key
                        yield f"event: snapshot\ndata: {json.dumps(payload)}\n\n".encode()

                heartbeat += 0.5
                if heartbeat >= 15:
                    heartbeat = 0.0
                    yield b": keep-alive\n\n"
                # 2 Hz is plenty: ticks land on a 1 s forming bar and halving the
                # wakeups keeps hundreds of concurrent streams cheap.
                await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            return
        finally:
            _release_stream(ip)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )
