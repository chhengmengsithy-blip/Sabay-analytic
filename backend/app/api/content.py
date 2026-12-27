"""News, market pulse, the news calendar and the desk assistant."""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.config import settings as cfg
from app.core.deps import DB, CurrentUser, OptionalUser, rate_limit
from app.core.errors import ApiError
from app.core.plans import require_feature, require_feature_optional
from app.core.security import new_id
from app.core.timeutil import now_ms
from app.engines.llm.providers import router_from_env
from app.models import ChatMessage, ChatThread
from app.schemas import ChatIn
from app.services import agent, translate, usage
from app.services import news as news_service

router = APIRouter(tags=["content"])

# Same provider order as the engine panel: the assistant fails over the same way.
chat_router = router_from_env()

_bucket: dict[str, tuple[int, int]] = {}

#: The pulse is derived from hourly closes (EMA20/50 + RSI) for seven symbols —
#: that is real numpy work per call. A short shared cache turns a burst of
#: dashboard loads into one computation every few seconds without making the
#: read stale (an hourly bar moves far slower than the TTL).
_PULSE_TTL_MS = 10_000
_pulse_cache: dict[str, Any] = {"at": 0, "data": None}
_pulse_lock = threading.Lock()


@router.get("/news")
def news(
    user: OptionalUser,
    tag: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=40, ge=1, le=120),
):
    require_feature_optional(user, "news")
    """Real headlines from public newsroom feeds (see ``app/services/news.py``).

    Every item carries the publisher, its own publication time and the article
    link. When the feeds cannot be reached the response says so — it never
    replays a remembered headline as if it were new.
    """
    data = news_service.snapshot(limit=limit, tag=tag)
    return {"ok": True, "data": {**data, "lang": "en"}}


class TranslateIn(BaseModel):
    """A batch of English strings to render in Khmer."""

    texts: list[str] = Field(default_factory=list, max_length=translate.MAX_BATCH)
    target: str = "km"


@router.post("/translate")
async def translate_texts(payload: TranslateIn, user: CurrentUser) -> dict:
    """Translate headlines and calendar labels, keeping the original.

    The desk publishes the translation *beside* the source text, never instead of
    it, and it says which model produced it. A refused or partial translation is
    reported with the number of items it could not do, so the UI can fall back to
    English for those rows rather than showing an empty line.
    """
    require_feature(user, "news")
    texts = [text for text in payload.texts if isinstance(text, str)][: translate.MAX_BATCH]
    if not texts:
        return {"ok": True, "data": {"items": [], "provider": None, "failed": 0, "reason": "nothing to translate"}}
    rate_limit(_bucket, f"translate:{user.id}", 20, 60_000)
    data = await translate.translate(texts, target=payload.target)
    return {"ok": True, "data": {**data, "target": payload.target, "lang": payload.target}}


@router.get("/pulse")
def pulse(user: OptionalUser):
    require_feature_optional(user, "news")
    """Per-symbol trend read computed from real 1h closes (EMA20/50 + RSI).

    This used to be a stored opinion. It is now derived from the same bars the
    chart and the engines use, and it says `available: false` when a symbol has
    no usable history — a bias must never be invented.
    """
    current = now_ms()
    cached = _pulse_cache["data"]
    if cached is not None and current - int(_pulse_cache["at"]) < _PULSE_TTL_MS:
        return {"ok": True, "data": cached}

    with _pulse_lock:
        current = now_ms()
        cached = _pulse_cache["data"]
        if cached is not None and current - int(_pulse_cache["at"]) < _PULSE_TTL_MS:
            return {"ok": True, "data": cached}

        import numpy as np

        from app.engines.indicators.momentum import rsi as rsi_series
        from app.engines.indicators.moving_averages import ema as ema_series
        from app.services import market as market_service

        symbols = ("XAUUSD", "BTCUSDT", "ETHUSDT", "EURUSD", "GBPUSD", "NAS100", "USO")
        rows: list[dict[str, Any]] = []
        for symbol in symbols:
            info = market_service.symbol_info(symbol)
            series = market_service.candles(info.id, "1h", 160)
            if not series or len(series) < 60:
                continue
            close = np.array([bar["c"] for bar in series], dtype=float)
            fast, slow = ema_series(close, 20), ema_series(close, 50)
            rsi_last = float(rsi_series(close, 14)[-1])
            last, ema_fast, ema_slow = float(close[-1]), float(fast[-1]), float(slow[-1])
            if np.isnan([ema_fast, ema_slow, rsi_last]).any():
                continue
            if last > ema_fast > ema_slow:
                bias = "Up"
            elif last < ema_fast < ema_slow:
                bias = "Down"
            else:
                bias = "Sideways"
            rows.append(
                {
                    "symbol": info.id,
                    "bias": bias,
                    "factors": f"EMA20 {'above' if last > ema_fast else 'below'} price · RSI {rsi_last:.0f}",
                    "note": (
                        f"1h closes vs EMA20/50: {last:.{info.digits}f} / "
                        f"{ema_fast:.{info.digits}f} / {ema_slow:.{info.digits}f} · RSI(14) {rsi_last:.1f} · "
                        f"{len(series)} bars from {series[-1].get('provider', 'feed')}"
                    ),
                    "key_level": round(ema_slow, info.digits),
                    "updated_at": int(series[-1]["t"]),
                }
            )
        data = {
            "available": bool(rows),
            "updated_at": max((row["updated_at"] for row in rows), default=None),
            "source": "computed from 1h bars (EMA20/50, RSI14)",
            "symbols": rows,
            "note": "Trend context, not an entry signal.",
        }
        # Only cache a real result; an empty outage read is retried next call.
        if rows:
            _pulse_cache["at"] = current
            _pulse_cache["data"] = data
        return {"ok": True, "data": data}


@router.get("/news-signals")
def news_signals(user: CurrentUser):
    require_feature(user, "news")
    """The real economic calendar, not a scripted demo.

    Names, times, importance, forecast and actual come from the public
    TradingView calendar feed. The desk publishes **no directional lean** here:
    a lean would be invented, so the field is explicitly ``None`` and the UI
    says so.
    """
    from app.services import calendar as calendar_service

    week = calendar_service.week()
    now = now_ms()
    window_before = cfg.news_blackout_before_minutes * 60_000
    window_after = cfg.news_blackout_after_minutes * 60_000
    rank = {"High": 3, "Medium": 2, "Low": 1}
    # The provider lists each bond auction four times (allotted/bid-to-cover/
    # accepted/high yield). Those sub-rows are noise on a trading desk.
    noise = ("allotted at high", "bid-to-cover", "total accepted", "high yield", "average yield")
    events: list[dict[str, Any]] = []
    for event in week["events"]:
        if rank.get(str(event["impact"]).title(), 1) < 2:
            continue
        if any(fragment in str(event["title"]).lower() for fragment in noise):
            continue
        release = int(event["ts"])
        actual = event.get("actual") or ""
        if actual:
            state = "Released"
        elif release > now:
            state = "Scheduled"
        elif now - release <= window_after:
            state = "Waiting for print"
        else:
            state = "No print yet"
        events.append(
            {
                "id": event["id"],
                "name": event["title"],
                "short": event.get("short") or "",
                "country": event.get("country") or "",
                "impact": str(event["impact"]).title(),
                "when_text": datetime.fromtimestamp(release / 1000, tz=UTC).strftime("%a %d %b · %H:%M UTC"),
                "release_at": release,
                "state": state,
                "lean": None,
                "factors": "",
                "forecast": event.get("forecast") or "",
                "previous": event.get("previous") or "",
                "actual": actual or None,
                "period": event.get("period") or "",
                "in_blackout": abs(now - release) <= (window_before if release > now else window_after),
                "note": (
                    "No desk lean is published for calendar events: the desk trades the "
                    "price reaction, not a prediction of the number."
                    if not actual
                    else "Released. The printed number is the provider's, unchanged."
                ),
            }
        )
    events.sort(key=lambda row: int(row["release_at"]))
    upcoming = [row for row in events if int(row["release_at"]) >= now - window_after]
    past = [row for row in events if int(row["release_at"]) < now - window_after]
    selected = (upcoming[:12] + list(reversed(past[-6:])))
    return {
        "ok": True,
        "data": {
            "beta": False,
            "source": "TradingView economic calendar",
            "available": week.get("available", False),
            "stale": week.get("stale", True),
            "fetched_at": week.get("fetched_at"),
            "error": week.get("error"),
            "blackout": {
                "before_minutes": cfg.news_blackout_before_minutes,
                "after_minutes": cfg.news_blackout_after_minutes,
            },
            "events": selected,
        },
    }


@router.get("/chat/models")
def chat_models(user: CurrentUser):
    """The models the trader can pin the AI chat to.

    Only configured providers are listed; the desk's own default is always
    first so the picker opens on the fast, measured model.
    """
    rows = chat_router.available_models() if chat_router is not None else []
    default = {"provider": agent.CHAT_PROVIDER, "model": agent.CHAT_MODEL}
    models = [
        {
            **row,
            "default": row["provider"] == default["provider"] and row["model"] == default["model"],
        }
        for row in rows
    ]
    if not any(row["default"] for row in models):
        models.insert(0, {**default, "provider_label": default["provider"].title(), "default": True})
    return {"ok": True, "data": {"models": models, "default": default}}


@router.get("/chat/threads")
def threads(user: CurrentUser, db: DB):
    rows = db.scalars(
        select(ChatThread).where(ChatThread.user_id == user.id).order_by(ChatThread.created_at.desc())
    ).all()
    return {
        "ok": True,
        "data": {"threads": [{"id": t.id, "title": t.title, "created_at": t.created_at} for t in rows]},
    }


@router.get("/chat/threads/{thread_id}/messages")
def thread_messages(thread_id: str, user: CurrentUser, db: DB):
    thread = db.get(ChatThread, thread_id)
    if thread is None or thread.user_id != user.id:
        raise ApiError("not_found", "Conversation not found.")
    rows = db.scalars(
        select(ChatMessage).where(ChatMessage.thread_id == thread.id).order_by(ChatMessage.created_at)
    ).all()
    return {
        "ok": True,
        "data": {
            "thread_id": thread.id,
            "messages": [
                {"id": m.id, "role": m.role, "body": m.body, "credits": m.credits, "created_at": m.created_at}
                for m in rows
            ],
        },
    }


@router.post("/chat/ask")
async def ask(body: ChatIn, user: CurrentUser, db: DB):
    rate_limit(_bucket, f"chat:{user.id}", 40, 60_000)
    cost = cfg.credit_chart_snap if body.chart_snap else cfg.credit_chat_question

    thread = db.get(ChatThread, body.thread_id) if body.thread_id else None
    if body.thread_id and (thread is None or thread.user_id != user.id):
        raise ApiError("not_found", "Conversation not found.")
    reason = "a chart snap" if body.chart_snap else "a question"
    async with usage.charged_amount(db, user, cost, reason) as snap:
        if thread is None:
            thread = ChatThread(id=new_id("thr"), user_id=user.id, title=body.question[:60], created_at=now_ms())
            db.add(thread)
            db.flush()

        extra: dict = {}
        if body.snapshot:
            extra["chart"] = {
                **body.snapshot,
                "symbol": body.symbol or body.snapshot.get("symbol"),
                "timeframe": body.timeframe or body.snapshot.get("timeframe"),
            }
        # Multi-turn memory: replay the tail of this conversation to the model so
        # follow-up questions ("why?", "what about the stop?") keep their context.
        prior = db.scalars(
            select(ChatMessage)
            .where(ChatMessage.thread_id == thread.id)
            .order_by(ChatMessage.created_at.desc())
            .limit(16)
        ).all()
        # Keep the model request small: Groq's free tier enforces a per-minute
        # input-token cap and rejects oversized threads outright (413). Replay
        # the newest turns within a character budget instead of every old reply.
        history: list[dict[str, str]] = []
        budget = 3000
        for row in prior:
            content = (row.body or "").strip()
            if not content:
                continue
            if len(content) > 1200:
                content = content[:1200] + "…"
            if len(content) > budget:
                break
            history.append(
                {"role": "user" if row.role == "user" else "assistant", "content": content}
            )
            budget -= len(content)
        history.reverse()
        reply = await agent.answer(
            db,
            user,
            body.question,
            chat_router,
            extra or None,
            history or None,
            provider=body.provider,
            model=body.model,
        )
        context = reply["context"]
        answer = reply["answer"]
        if body.chart_snap:
            answer = (
                "Chart received. " + answer + " Levels are aligned to your screenshot, not to the desk's feed — "
                "if the two disagree by more than the spread, trust the screenshot."
            )

        db.add(
            ChatMessage(
                id=new_id("msg"),
                thread_id=thread.id,
                role="user",
                body=body.question,
                credits=cost,
                created_at=now_ms(),
            )
        )
        db.add(
            ChatMessage(
                id=new_id("msg"),
                thread_id=thread.id,
                role="desk",
                body=answer,
                credits=0,
                created_at=now_ms() + 1,
            )
        )
        db.flush()

        return {
            "ok": True,
            "data": {
                "thread_id": thread.id,
                "answer": answer,
                "credits_charged": cost,
                "usage": snap.as_dict() if snap else None,
                "source": reply.get("source", "rules"),
                "provider": reply.get("provider"),
                "model": reply.get("model"),
                "fallback_reason": reply.get("fallback_reason"),
                "drawings": reply.get("drawings") or [],
                "grounded_in": {
                    "card_id": (context.get("latest_card") or {}).get("id"),
                    "open_trades": len(context.get("open_trades") or []),
                },
            },
        }


@router.post("/indicators/ask")
async def indicator_ask(body: ChatIn, user: CurrentUser, db: DB):
    amount = cfg.credit_indicator_ask
    async with usage.charged_amount(db, user, amount, "a QRA1.0 question") as snap:
        reply = await agent.answer(db, user, body.question, chat_router)
        return {
            "ok": True,
            "data": {
                "answer": reply["answer"],
                "source": reply.get("source", "rules"),
                "provider": reply.get("provider"),
                "usage": snap.as_dict() if snap else None,
            },
        }
