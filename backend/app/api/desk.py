"""The desk: analyze a chart, read cards, re-check plans, indicators, analyzer."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
from typing import Any

import numpy as np
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.core.config import limits_for
from app.core.db import SessionLocal
from app.core.deps import DB, CurrentUser, OptionalUser, client_ip, rate_limit
from app.core.errors import ApiError
from app.core.plans import require_feature
from app.core.security import new_id
from app.core.timeutil import floor_candle, now_ms
from app.engines.indicators.momentum import macd, rsi
from app.engines.indicators.moving_averages import ema
from app.engines.indicators.volatility import atr
from app.engines.llm.providers import router_from_env
from app.models import Alert, AnalyzerFeedback, AnalyzerJob, Card, CardEvent, User, UserSettings
from app.schemas import AnalyzeIn, AnalyzerIn
from app.services import (
    chart_read,
    desk_ai,
    engine,
    grading,
    market,
    plans,
    usage,
)

router = APIRouter(tags=["desk"])
"""Vision reads a whole candle series, which measured 40-95 s on a free tier.
A 60 s transport timeout cut the reply mid-JSON, so this router waits longer."""
chart_router = router_from_env(timeout=150.0)

_bucket: dict[str, tuple[int, int]] = {}
log = logging.getLogger("spt.desk")
#: image digest -> (timestamp, reading). Kept in memory only; the image itself is never stored.
_VISION_CACHE: dict[str, tuple[float, Any]] = {}


def _owned(db, user, card_id: str) -> Card:
    card = db.get(Card, card_id)
    if card is None or card.user_id != user.id:
        raise ApiError("not_found", "Card not found.")
    return card


def _card_alerts(db, card: Card) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Alert).where(Alert.card_id == card.id).order_by(Alert.created_at.asc())
    ).all()
    return [
        {
            "id": a.id,
            "symbol": a.symbol,
            "kind": a.kind,
            "level": a.level,
            "state": a.state,
            "card_id": a.card_id,
            "created_at": a.created_at,
            "fired_at": a.fired_at,
        }
        for a in rows
    ]


@router.post("/cards/analyze")
def analyze(body: AnalyzeIn, request: Request, user: CurrentUser, db: DB):
    """One press of Analyze. A PLAN costs no daily signal; TRADE NOW does."""
    rate_limit(_bucket, f"analyze:{user.id}:{client_ip(request)}", 30, 60_000)
    prefs = db.get(UserSettings, user.id)
    card, cached, snap = plans.create_card(
        db,
        user,
        symbol=body.symbol,
        timeframe=body.timeframe,
        source=body.source,
        playbook=body.playbook or (prefs.playbook if prefs else None),
        risk=body.risk or (prefs.risk if prefs else None),
        mode=body.mode or (prefs.mode if prefs else None),
    )
    return {
        "ok": True,
        "data": {
            "card": plans.serialize_card(card, cached=cached, snapshot=snap),
            "cached": cached,
            "alerts": _card_alerts(db, card),
        },
    }


@router.get("/cards")
def list_cards(
    user: CurrentUser,
    db: DB,
    state: str | None = Query(default=None),
    symbol: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
):
    stmt = select(Card).where(Card.user_id == user.id)
    if state:
        stmt = stmt.where(Card.state == state.upper())
    if symbol:
        stmt = stmt.where(Card.symbol == symbol.upper())
    rows = db.scalars(stmt.order_by(Card.created_at.desc()).limit(limit)).all()
    return {"ok": True, "data": {"cards": [plans.serialize_card(c) for c in rows], "count": len(rows)}}


@router.get("/cards/{card_id}")
def get_card(card_id: str, user: CurrentUser, db: DB):
    card = _owned(db, user, card_id)
    events = db.scalars(select(CardEvent).where(CardEvent.card_id == card.id).order_by(CardEvent.id)).all()
    return {
        "ok": True,
        "data": {
            "card": plans.serialize_card(card, snapshot=usage.snapshot(db, user).as_dict()),
            "events": [{"kind": e.kind, "detail": e.detail, "at": e.created_at} for e in events],
            "alerts": _card_alerts(db, card),
        },
    }


@router.post("/cards/{card_id}/arm")
def arm_card_alerts(card_id: str, user: CurrentUser, db: DB):
    """Arm plan alerts at the entry/level, the stop and TP1 (idempotent).

    Mirrors the Zoqira card action: one press arms alerts at the three levels a
    trader watches. Alerts already armed for this card are kept, missing ones
    are added while the plan's alert allowance lasts. Nothing is placed with a
    broker.
    """
    card = _owned(db, user, card_id)
    if card.kind == "REFUSED":
        raise ApiError("conflict", "This read is refused; there is no plan to arm.")
    limit = limits_for(user).alerts
    existing_rows = db.scalars(select(Alert).where(Alert.card_id == card.id)).all()
    existing_levels = [
        (a.kind, float(a.level)) for a in existing_rows
    ]
    entry_level = float(card.alert_at or card.entry)
    wanted: list[tuple[str, float, str]] = [
        ("Plan level", entry_level, "entry"),
        ("Price", float(card.stop), "stop"),
        ("Price", float(card.tp1), "tp1"),
    ]
    used = int(db.scalar(select(func.count()).select_from(Alert).where(Alert.user_id == user.id)) or 0)
    missing: list[tuple[str, float, str]] = []
    kept: list[str] = []
    for kind, level, label in wanted:
        already = any(
            k == kind and abs(lvl - level) <= max(1e-9, abs(level) * 1e-7)
            for k, lvl in existing_levels
        )
        if already:
            kept.append(label)
        else:
            missing.append((kind, level, label))
    if missing and used + len(missing) > limit:
        raise ApiError(
            "quota_exceeded",
            f"Alert limit reached for your plan ({used}/{limit}); "
            f"free a slot or upgrade to arm {len(missing)} more.",
            {"limit": limit, "used": used, "needed": len(missing)},
        )
    now = now_ms()
    added: list[dict[str, Any]] = []
    for kind, level, label in missing:
        row = Alert(
            id=new_id("alr"),
            user_id=user.id,
            symbol=card.symbol,
            kind=kind,
            level=level,
            state="armed",
            card_id=card.id,
            created_at=now,
        )
        db.add(row)
        added.append({"id": row.id, "kind": kind, "level": level, "label": label, "state": "armed"})
        existing_levels.append((kind, level))
    if added:
        plans._event(
            db,
            card,
            "alerts_armed",
            "alerts armed at " + ", ".join(label for _, _, label in missing),
        )
    db.flush()
    return {
        "ok": True,
        "data": {
            "card": plans.serialize_card(card, snapshot=usage.snapshot(db, user).as_dict()),
            "alerts": _card_alerts(db, card),
            "added": added,
            "already_armed": kept,
            "count": len(added),
            "used": used + len(added),
            "limit": limit,
        },
    }


@router.post("/cards/{card_id}/recheck")
def recheck(card_id: str, user: CurrentUser, db: DB):
    card = _owned(db, user, card_id)
    return {"ok": True, "data": plans.recheck(db, user, card)}


@router.post("/cards/{card_id}/dismiss")
def dismiss(card_id: str, user: CurrentUser, db: DB):
    card = _owned(db, user, card_id)
    plans.dismiss(db, user, card)
    return {"ok": True, "data": {"card": plans.serialize_card(card), "usage": usage.snapshot(db, user).as_dict()}}


@router.post("/plans/expire")
def expire(user: CurrentUser, db: DB):
    swept = plans.expire_due(db, user)
    return {"ok": True, "data": {"expired": swept, "usage": usage.snapshot(db, user).as_dict()}}


@router.get("/indicators")
def indicators(
    user: OptionalUser,
    db: DB,
    symbol: str = Query(default="XAUUSD"),
    timeframe: str = Query(default="15m"),
    candles: int = Query(default=64, ge=20, le=240),
):
    """Markers sit on real swing pivots; the factor count is rule agreement."""
    info = market.symbol_info(symbol)
    tf = timeframe if timeframe in market.TIMEFRAMES else "15m"
    series = market.candles(info.id, tf, candles)
    factors = engine.factors_breakdown(info.id, tf, series[-1]["t"])
    met = sum(1 for f in factors if f["met"])
    markers = grading.pivot_markers(series)
    fresh = grading.market_marker_record(info.id, tf, series[-1]["t"])

    close = np.array([bar["c"] for bar in series], dtype=float)
    high = np.array([bar["h"] for bar in series], dtype=float)
    low = np.array([bar["l"] for bar in series], dtype=float)
    macd_line, signal_line, hist = macd(close, 12, 26, 9)
    rsi14 = rsi(close, 14)
    ema20 = ema(close, 20)
    atr14 = atr(high, low, close, 14)

    def _last(series: np.ndarray) -> float | None:
        value = float(series[-1])
        return None if np.isnan(value) else round(value, info.digits if info.digits > 2 else 2)

    return {
        "ok": True,
        "data": {
            "symbol": info.id,
            "timeframe": tf,
            "digits": info.digits,
            "price": market.quote(info.id, now_ms()),
            "candles": series,
            "markers": markers,
            "values": {
                "rsi14": _last(rsi14),
                "macd": _last(macd_line),
                "macd_signal": _last(signal_line),
                "macd_hist": _last(hist),
                "ema20": _last(ema20),
                "atr14": _last(atr14),
                "bars": len(series),
            },
            "factors": factors,
            "factors_met": met,
            "factors_total": len(factors),
            "record": fresh,
            "read": engine.analyze(
                symbol=info.id,
                timeframe=tf,
                playbook="Auto (AI picks best)",
                risk="Medium",
                mode="Intraday",
                candle_ts=floor_candle(now_ms(), tf),
            ).reasoning,
            # Public tape: the chart is readable without an account. Anything that
            # spends quota (Ask QRA1.0, analyzer reads) still requires auth.
            "usage": usage.snapshot(db, user).as_dict() if user is not None else None,
        },
    }


@router.post("/chart-analyzer/analyze")
async def analyzer_read(body: AnalyzerIn, user: CurrentUser, db: DB):
    """Read a chart screenshot in one request.

    Kept for clients that can hold a long request open, and for the tests. The
    analyzer page uses the job endpoints below instead: a vision read plus six
    agents plus a higher-timeframe check outlives a normal web request.
    """
    require_feature(user, "chart_analyzer")
    limits = limits_for(user)
    if limits.analyzer_per_day == 0:
        raise ApiError("forbidden", "Chart Analyzer is not included in your plan.", {"plan": user.plan})

    if body.image_base64:
        if len(body.image_base64) * 3 // 4 > 6 * 1024 * 1024:
            raise ApiError("bad_request", "The screenshot is larger than 6 MB.")
        if body.image_mime is None:
            raise ApiError("bad_request", "image_mime is required with image_base64.")

    chart_read.consume_quota(db, user)
    data = await chart_read.run(
        db,
        user,
        image_base64=body.image_base64,
        image_mime=body.image_mime,
        platform=body.platform,
        symbol=body.symbol,
        timeframe=body.timeframe,
        risk=getattr(body, "risk", "Medium"),
        router=chart_router,
    )
    return {"ok": True, "data": data}


# ---------------------------------------------------------------- analyzer jobs
# A screenshot read is 20-90 s of real work. A job lets the page show which step is
# running instead of spinning, and it removes every proxy timeout from the path.
_ANALYZER_JOBS: dict[str, dict[str, Any]] = {}
_ANALYZER_TASKS: set[asyncio.Task[None]] = set()
_ANALYZER_TTL_MS = 15 * 60_000


def _prune_analyzer_jobs() -> None:
    cutoff = now_ms() - _ANALYZER_TTL_MS
    for key in [k for k, job in _ANALYZER_JOBS.items() if job["started"] < cutoff]:
        _ANALYZER_JOBS.pop(key, None)
    try:
        with SessionLocal() as db:
            for row in db.scalars(select(AnalyzerJob).where(AnalyzerJob.started < cutoff)).all():
                db.delete(row)
            db.commit()
    except Exception:
        pass


def _persist_analyzer_job(job: dict[str, Any]) -> None:
    """Mirror a job transition to the database; a mirror failure never kills the job."""
    try:
        with SessionLocal() as db:
            row = db.get(AnalyzerJob, str(job.get("id")))
            if row is None:
                row = AnalyzerJob(id=str(job.get("id")), user_id=str(job.get("user_id")))
                db.add(row)
            row.user_id = str(job.get("user_id") or "")
            row.status = str(job.get("status") or "running")
            row.stage = str(job.get("stage") or "queued")[:32]
            row.stage_label = str(job.get("stage_label") or "")[:120]
            row.stage_detail_json = json.dumps(job.get("stage_detail") or {}, default=str)
            row.steps_json = json.dumps(job.get("steps") or [], default=str)
            row.steps_planned_json = json.dumps(job.get("steps_planned") or [], default=str)
            row.started = int(job.get("started") or now_ms())
            row.finished = int(job["finished"]) if job.get("finished") is not None else None
            row.data_json = json.dumps(job["data"], default=str) if job.get("data") is not None else None
            row.error = job.get("error")
            db.commit()
    except Exception:
        pass


def _job_from_record(row: AnalyzerJob) -> dict[str, Any]:
    def _load(raw: str | None, default: Any) -> Any:
        try:
            return json.loads(raw) if raw else default
        except (TypeError, ValueError):
            return default

    return {
        "id": row.id,
        "user_id": row.user_id,
        "status": row.status,
        "stage": row.stage,
        "stage_label": row.stage_label,
        "stage_detail": _load(row.stage_detail_json, {}),
        "steps": _load(row.steps_json, []),
        "steps_planned": _load(row.steps_planned_json, []),
        "started": row.started,
        "finished": row.finished,
        "data": _load(row.data_json, None),
        "error": row.error,
    }


def _analyzer_progress(job_id: str, key: str, label: str, detail: dict[str, Any] | None = None) -> None:
    job = _ANALYZER_JOBS.get(job_id)
    if job is None:
        return
    job["stage"] = key
    job["stage_label"] = label
    job["stage_detail"] = detail or {}
    job["steps"].append({"key": key, "label": label, "at": now_ms(), "detail": detail or {}})
    _persist_analyzer_job(job)


async def _run_analyzer_job(job_id: str, body: AnalyzerIn, user_id: str) -> None:
    job = _ANALYZER_JOBS.get(job_id)
    if job is None:
        return
    db = SessionLocal()
    try:
        user = db.get(User, user_id)
        if user is None:
            job.update(status="failed", error="the account disappeared mid-read", finished=now_ms())
            return
        data = await chart_read.run(
            db,
            user,
            image_base64=body.image_base64,
            image_mime=body.image_mime,
            platform=body.platform,
            symbol=body.symbol,
            timeframe=body.timeframe,
            risk=getattr(body, "risk", "Medium"),
            progress=lambda key, label, detail: _analyzer_progress(job_id, key, label, detail),
            router=chart_router,
        )
        job.update(status="done", data=data, finished=now_ms(), stage="verdict", stage_label="Verdict")
        _persist_analyzer_job(job)
    except Exception as exc:  # a crashed read reports itself; it never hangs
        # F-14: the detail goes to the server log; the client gets a stable,
        # generic message instead of raw exception text.
        log.warning("analyzer job %s failed: %s", job_id, type(exc).__name__)
        job.update(
            status="failed",
            error="The analysis could not finish. Please try again.",
            finished=now_ms(),
            stage_label="Failed",
        )
        _persist_analyzer_job(job)
    finally:
        db.close()


@router.post("/chart-analyzer/jobs")
async def start_analyzer_job(body: AnalyzerIn, user: CurrentUser, db: DB):
    """Start a read and return its id immediately."""
    require_feature(user, "chart_analyzer")
    limits = limits_for(user)
    if limits.analyzer_per_day == 0:
        raise ApiError("forbidden", "Chart Analyzer is not included in your plan.", {"plan": user.plan})
    if body.image_base64:
        if len(body.image_base64) * 3 // 4 > 6 * 1024 * 1024:
            raise ApiError("bad_request", "The screenshot is larger than 6 MB.")
        if body.image_mime is None:
            raise ApiError("bad_request", "image_mime is required with image_base64.")
    if not desk_ai._allow(f"analyzer:{user.id}"):
        raise ApiError("rate_limited", "Too many analyses; wait a moment.")

    chart_read.consume_quota(db, user)
    _prune_analyzer_jobs()
    job_id = f"an_{secrets.token_hex(8)}"
    _ANALYZER_JOBS[job_id] = {
        "id": job_id,
        "user_id": user.id,
        "status": "running",
        "stage": "queued",
        "stage_label": "Queued",
        "stage_detail": {},
        "steps": [],
        "started": now_ms(),
        "finished": None,
        "data": None,
        "error": None,
        "steps_planned": [{"key": key, "label": label} for key, label in chart_read.STEPS],
    }
    _persist_analyzer_job(_ANALYZER_JOBS[job_id])
    task = asyncio.create_task(_run_analyzer_job(job_id, body, user.id))
    _ANALYZER_TASKS.add(task)
    task.add_done_callback(_ANALYZER_TASKS.discard)
    return {"ok": True, "data": {"job_id": job_id, "steps": _ANALYZER_JOBS[job_id]["steps_planned"]}}


@router.get("/chart-analyzer/jobs/{job_id}")
def analyzer_job(job_id: str, user: CurrentUser):
    """Poll one read: the step it is on, the steps behind it, and the result."""
    job = _ANALYZER_JOBS.get(job_id)
    if job is None:
        # Not in memory: either this process restarted, or the job belongs to
        # another account. Read the durable mirror and keep the same ownership rule.
        with SessionLocal() as db:
            row = db.get(AnalyzerJob, job_id)
            if row is None or row.user_id != user.id:
                raise ApiError("not_found", "That analysis is no longer here. Run it again.")
            job = _job_from_record(row)
            if job["status"] == "running":
                job.update(
                    status="failed",
                    error="The backend restarted during the read. Run it again.",
                    finished=now_ms(),
                    stage_label="Interrupted",
                )
                _persist_analyzer_job(job)
            _ANALYZER_JOBS[job_id] = job
    # F-10: a job id is a capability only for the account that started it.
    if job.get("user_id") != user.id:
        raise ApiError("not_found", "That analysis is no longer here. Run it again.")
    payload = {
        "job_id": job_id,
        "status": job["status"],
        "stage": job["stage"],
        "stage_label": job["stage_label"],
        "stage_detail": job["stage_detail"],
        "steps": job["steps"],
        "steps_planned": job["steps_planned"],
        "elapsed_ms": (job["finished"] or now_ms()) - job["started"],
        "error": job["error"],
        "result": job["data"],
    }
    return {"ok": True, "data": payload}


class AnalyzerFeedbackIn(BaseModel):
    rating: str = Field(pattern="^(up|down)$")
    note: str | None = Field(default=None, max_length=400)


@router.post("/chart-analyzer/jobs/{job_id}/feedback")
def analyzer_feedback(job_id: str, body: AnalyzerFeedbackIn, user: CurrentUser, db: DB):
    """Record whether an analyzer read was helpful; later reads of the pair see it."""
    row = db.get(AnalyzerJob, job_id)
    if row is None or row.user_id != user.id:
        raise ApiError("not_found", "That analysis is no longer here.")
    job = _ANALYZER_JOBS.get(job_id) or _job_from_record(row)
    raw_data = job.get("data")
    data: dict[str, Any] = raw_data if isinstance(raw_data, dict) else {}
    symbol = str(data.get("symbol") or "").upper()[:32]
    timeframe = str(data.get("timeframe") or "")[:16]
    note = (body.note or "").strip()[:400]
    existing = db.scalar(
        select(AnalyzerFeedback).where(
            AnalyzerFeedback.job_id == job_id, AnalyzerFeedback.user_id == user.id
        )
    )
    if existing is None:
        existing = AnalyzerFeedback(
            id="afb_" + secrets.token_hex(8),
            user_id=user.id,
            job_id=job_id,
            symbol=symbol,
            timeframe=timeframe,
            rating=body.rating,
            note=note,
            created_at=now_ms(),
        )
        db.add(existing)
    else:
        existing.rating = body.rating
        existing.note = note
        existing.symbol = symbol or existing.symbol
        existing.timeframe = timeframe or existing.timeframe
        existing.created_at = now_ms()
    db.commit()
    return {
        "ok": True,
        "data": {"job_id": job_id, "rating": existing.rating, "recorded": True},
    }
