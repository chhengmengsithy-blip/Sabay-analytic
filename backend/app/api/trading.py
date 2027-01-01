"""Trades, journal, alerts, signals, performance and the public track record."""

from __future__ import annotations

import json
import threading

from fastapi import APIRouter
from sqlalchemy import func, or_, select, update

from app.core.config import limits_for, settings
from app.core.deps import DB, CurrentUser, OptionalUser
from app.core.errors import ApiError
from app.core.plans import require_feature, require_feature_optional
from app.core.security import new_id
from app.core.timeutil import now_ms
from app.models import Alert, Card, JournalEntry, Signal, Trade
from app.schemas import AlertIn, JournalIn, JournalUpdateIn, TradeCloseIn, TradeIn
from app.services import alerts as alerts_service
from app.services import grading, market

router = APIRouter(tags=["trading"])


def _serialize_trade(t: Trade) -> dict:
    return {
        "id": t.id,
        "symbol": t.symbol,
        "side": t.side,
        "size": t.size,
        "entry": t.entry,
        "exit": t.exit,
        "stop": t.stop,
        "tp1": t.tp1,
        "tp2": t.tp2,
        "tp3": getattr(t, "tp3", None),
        "r_multiple": t.r_multiple,
        "state": t.state,
        "origin": t.origin,
        "note": t.note,
        "opened_at": t.opened_at,
        "closed_at": t.closed_at,
    }


def _serialize_signal(s: Signal) -> dict:
    import json

    try:
        why = json.loads(s.why_json or "{}")
        if not isinstance(why, dict):
            why = {}
    except (TypeError, ValueError):
        why = {}
    warnings_raw = why.get("warnings")
    warnings = [str(item) for item in warnings_raw] if isinstance(warnings_raw, list) else []
    risk = abs(float(s.entry) - float(s.stop)) if s.entry is not None and s.stop is not None else 0.0

    def _rr(level: object) -> float | None:
        if not isinstance(level, (int, float, str)):
            return None
        try:
            value = float(level)
        except (TypeError, ValueError):
            return None
        return round(abs(value - float(s.entry)) / risk, 2) if risk > 0 else None

    rr_tp1 = why.get("rr_tp1")
    if rr_tp1 is None:
        rr_tp1 = _rr(s.target)
    rr_tp2 = why.get("rr_tp2")
    if rr_tp2 is None:
        rr_tp2 = _rr(why.get("tp2"))
    rr_tp3 = why.get("rr_tp3")
    if rr_tp3 is None:
        rr_tp3 = _rr(why.get("tp3"))

    return {
        "id": s.id,
        "symbol": s.symbol,
        "timeframe": s.timeframe,
        "kind": s.kind,
        "direction": s.direction,
        "entry": s.entry,
        "target": s.target,
        "tp1": s.target,
        "stop": s.stop,
        "conviction": s.conviction,
        "cautions": json.loads(s.cautions_json or "[]"),
        "playbook": s.playbook,
        "state": s.state,
        "filled": s.filled,
        "r_multiple": s.r_multiple,
        "opened_at": s.opened_at,
        "closed_at": s.closed_at,
        #: Provenance. "seed" rows are the demo history the desk shipped with; a chart
        #: must be able to tell them apart from the record the desk actually made.
        "source": s.source,
        "order_type": s.order_type,
        "tp2": why.get("tp2"),
        "tp3": why.get("tp3"),
        "rr_tp1": rr_tp1,
        "rr_tp2": rr_tp2,
        "rr_tp3": rr_tp3,
        "first_published_at": why.get("first_published_at"),
        "refreshed_at": why.get("refreshed_at"),
        "refresh_count": why.get("refresh_count"),
        "exit_policy": why.get("exit_policy"),
        "tier": why.get("tier"),
        "tier_label": why.get("tier_label"),
        "engine": why.get("engine"),
        "engine_version": why.get("engine_version"),
        "engine_label": why.get("engine_label"),
        "strength": why.get("strength"),
        "grade": why.get("grade"),
        "trade_ready": why.get("trade_ready"),
        "warnings": warnings,
    }


# ── signals ────────────────────────────────────────────────────────────────


@router.get("/signals")
def list_signals(
    user: OptionalUser,
    db: DB,
    symbol: str | None = None,
    timeframe: str | None = None,
    result: str | None = None,
    limit: int = 30,
):
    require_feature_optional(user, "signals")
    # Read-only: the background grader owns writes; a GET must not grade.
    # Scope matches the desk rule: a user sees desk-wide signals plus their own,
    # never another account's private reads (which also stops cross-account spam).
    stmt = select(Signal)
    if user is None:
        stmt = stmt.where(Signal.user_id.is_(None))
    else:
        stmt = stmt.where(or_(Signal.user_id == user.id, Signal.user_id.is_(None)))
    if symbol:
        stmt = stmt.where(Signal.symbol == symbol.upper())
    if timeframe:
        stmt = stmt.where(Signal.timeframe == timeframe)
    if result in {"wins", "losses"}:
        # The result filter follows realized R, not a single legacy state label:
        # TP3/TP2 full targets and TP1/TP2 stop-outs can all be positive partials,
        # while a marked-to-market timeout can land on either side.
        stmt = stmt.where(
            Signal.filled.is_(True),
            Signal.state.in_(grading.RESULT_STATES),
        )
        stmt = (
            stmt.where(Signal.r_multiple > 0)
            if result == "wins"
            else stmt.where(Signal.r_multiple <= 0)
        )
    elif result == "unfilled":
        # ``timed_out`` is a filled-and-closed result, not an unfilled order.
        stmt = stmt.where(Signal.state.in_(("not_filled", "pending")))
    # How many match the filter, independent of the page size: the page used to show
    # the number it was handed (100) as "Published · all time".
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    live_stmt = stmt.where(or_(Signal.source.is_(None), Signal.source != "seed"))
    live_total = db.scalar(select(func.count()).select_from(live_stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Signal.opened_at.desc()).limit(max(1, min(limit, 500)))).all()
    return {
        "ok": True,
        "data": {
            "signals": [_serialize_signal(s) for s in rows],
            "count": len(rows),
            "total": total,
            "live_total": live_total,
        },
    }


@router.post("/signals/sweep")
def sweep(user: CurrentUser, db: DB):
    changed = grading.sweep_signals(db, user.id)
    return {"ok": True, "data": {"regraded": changed}}


# ── trades ─────────────────────────────────────────────────────────────────


@router.get("/trades")
def list_trades(user: CurrentUser, db: DB, state: str | None = None):
    stmt = select(Trade).where(Trade.user_id == user.id)
    if state:
        stmt = stmt.where(Trade.state == state)
    rows = db.scalars(stmt.order_by(Trade.opened_at.desc())).all()
    return {"ok": True, "data": {"trades": [_serialize_trade(t) for t in rows], "count": len(rows)}}


@router.post("/trades", status_code=201)
def open_trade(body: TradeIn, user: CurrentUser, db: DB):
    card: Card | None = None
    if body.card_id:
        card = db.get(Card, body.card_id)
        if card is None or card.user_id != user.id:
            raise ApiError("not_found", "Card not found.")
        if card.state != "LIVE":
            raise ApiError("conflict", "Only a LIVE card can be taken as a trade.", {"state": card.state})

    # A stop must sit on the losing side of the entry, always.
    if body.side == "BUY" and body.stop >= body.entry:
        raise ApiError("bad_request", "A BUY stop must be below the entry.")
    if body.side == "SELL" and body.stop <= body.entry:
        raise ApiError("bad_request", "A SELL stop must be above the entry.")

    trade = Trade(
        id=new_id("trd"),
        user_id=user.id,
        card_id=body.card_id,
        symbol=market.symbol_info(body.symbol).id,
        side=body.side,
        size=body.size,
        entry=body.entry,
        stop=body.stop,
        tp1=body.tp1,
        tp2=body.tp2,
        tp3=body.tp3,
        exit=None,
        r_multiple=None,
        state="open",
        origin=body.origin,
        note=body.note,
        opened_at=now_ms(),
        closed_at=None,
    )
    db.add(trade)
    db.flush()
    return {"ok": True, "data": {"trade": _serialize_trade(trade)}}


@router.patch("/trades/{trade_id}")
def close_trade(trade_id: str, body: TradeCloseIn, user: CurrentUser, db: DB):
    trade = db.get(Trade, trade_id)
    if trade is None or trade.user_id != user.id:
        raise ApiError("not_found", "Trade not found.")
    if trade.state in ("closed", "stopped"):
        raise ApiError("conflict", "That trade is already closed.")

    risk = abs(trade.entry - trade.stop)
    direction = 1 if trade.side == "BUY" else -1
    trade.exit = body.exit
    trade.r_multiple = round(((body.exit - trade.entry) * direction) / risk, 2) if risk else 0.0
    trade.state = body.state
    trade.closed_at = now_ms()
    db.flush()
    return {"ok": True, "data": {"trade": _serialize_trade(trade)}}


@router.delete("/trades/{trade_id}")
def delete_trade(trade_id: str, user: CurrentUser, db: DB):
    """Remove one of the caller's own trades from their book.

    This deletes a **personal** record, never a graded signal: the published
    track record is made of signals, so removing a trade cannot flatter it. The
    card the trade came from stays untouched, which is what keeps the public
    record honest while still letting a trader clear a fat-fingered ticket.
    """
    trade = db.get(Trade, trade_id)
    if trade is None or trade.user_id != user.id:
        raise ApiError("not_found", "Trade not found.")
    # Keep journal links consistent even when the database does not enforce
    # ON DELETE SET NULL (SQLite without foreign keys enabled).
    db.execute(update(JournalEntry).where(JournalEntry.trade_id == trade_id).values(trade_id=None))
    db.delete(trade)
    db.flush()
    return {"ok": True, "data": {"deleted": trade_id}}


@router.delete("/trades")
def clear_trades(user: CurrentUser, db: DB):
    """Delete every trade on the caller's book. Signals are not part of this."""
    rows = db.scalars(select(Trade).where(Trade.user_id == user.id)).all()
    for row in rows:
        db.delete(row)
    db.flush()
    return {"ok": True, "data": {"deleted": len(rows)}}


@router.get("/performance")
def performance(user: CurrentUser, db: DB):
    require_feature(user, "signals")
    rows = db.scalars(select(Trade).where(Trade.user_id == user.id)).all()
    trade_result_states = ("closed", "stopped", "tp1", "tp2", "tp3", "tp1_sl", "tp2_sl", "timed_out")
    closed = [t for t in rows if t.state in trade_result_states and t.r_multiple is not None]
    wins = [t for t in closed if (t.r_multiple or 0) > 0]
    losses = [t for t in closed if (t.r_multiple or 0) <= 0]
    total_r = round(sum(t.r_multiple or 0 for t in closed), 2)
    by_symbol: dict[str, dict] = {}
    for t in closed:
        bucket = by_symbol.setdefault(t.symbol, {"symbol": t.symbol, "trades": 0, "wins": 0, "total_r": 0.0})
        bucket["trades"] += 1
        bucket["wins"] += 1 if (t.r_multiple or 0) > 0 else 0
        bucket["total_r"] = round(bucket["total_r"] + (t.r_multiple or 0), 2)

    equity, running, peak, max_dd = [], 0.0, 0.0, 0.0
    for t in sorted(closed, key=lambda x: x.closed_at or x.opened_at):
        running += t.r_multiple or 0
        peak = max(peak, running)
        max_dd = max(max_dd, peak - running)
        equity.append(round(running, 2))

    return {
        "ok": True,
        "data": {
            "trades": len(rows),
            "closed": len(closed),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": round(len(wins) / len(closed) * 100, 1) if closed else None,
            "total_r": total_r,
            "expectancy_r": round(total_r / len(closed), 2) if closed else None,
            "max_drawdown_r": round(max_dd, 2),
            # A trade is open only while its state is not one of the settled
            # outcomes above: a tp1 close is a result, not an open position.
            "open": [_serialize_trade(t) for t in rows if t.state not in trade_result_states],
            "equity": equity,
            "by_symbol": [{**v, "win_rate": round(v["wins"] / v["trades"] * 100, 1)} for v in by_symbol.values()],
            "rule": "only closed trades count; a trade taken without a stop is rejected at the API",
        },
    }


# ── journal ────────────────────────────────────────────────────────────────


def _serialize_journal(e: JournalEntry, trade: Trade | None = None) -> dict:
    try:
        tags = json.loads(getattr(e, "tags_json", None) or "[]")
        if not isinstance(tags, list):
            tags = []
    except (TypeError, ValueError):
        tags = []
    return {
        "id": e.id,
        "trade_id": trade.id if trade is not None else None,
        "symbol": e.symbol,
        "side": e.side,
        "setup": e.setup,
        "body": e.body,
        "timeframe": getattr(e, "timeframe", None),
        "rating": getattr(e, "rating", None),
        "tags": [str(tag) for tag in tags],
        "thesis": getattr(e, "thesis", None),
        "review": getattr(e, "review", None),
        "lesson": getattr(e, "lesson", None),
        "created_at": e.created_at,
        "updated_at": getattr(e, "updated_at", None),
        "trade": None
        if trade is None
        else {
            "id": trade.id,
            "side": trade.side,
            "state": trade.state,
            "entry": trade.entry,
            "exit": trade.exit,
            "stop": trade.stop,
            "tp1": trade.tp1,
            "r_multiple": trade.r_multiple,
            "size": trade.size,
            "origin": trade.origin,
            "opened_at": trade.opened_at,
            "closed_at": trade.closed_at,
        },
    }


def _journal_trade(db: DB, user: CurrentUser, trade_id: str | None) -> Trade | None:
    if not trade_id:
        return None
    trade = db.get(Trade, trade_id)
    if trade is None or trade.user_id != user.id:
        raise ApiError("not_found", "Trade not found.")
    return trade


def _journal_text_present(values: tuple[str | None, ...]) -> bool:
    return any(isinstance(value, str) and value.strip() for value in values)


@router.get("/journal")
def list_journal(user: CurrentUser, db: DB):
    rows = db.scalars(
        select(JournalEntry).where(JournalEntry.user_id == user.id).order_by(JournalEntry.created_at.desc())
    ).all()
    trade_ids = {e.trade_id for e in rows if e.trade_id}
    trades: dict[str, Trade] = {}
    if trade_ids:
        for trade in db.scalars(select(Trade).where(Trade.user_id == user.id, Trade.id.in_(trade_ids))).all():
            trades[trade.id] = trade
    return {
        "ok": True,
        "data": {
            "entries": [_serialize_journal(e, trades.get(e.trade_id or "")) for e in rows]
        },
    }


@router.post("/journal", status_code=201)
def add_journal(body: JournalIn, user: CurrentUser, db: DB):
    if not _journal_text_present((body.body, body.thesis, body.review, body.lesson)):
        raise ApiError("bad_request", "Write a note or fill at least one of thesis, execution review or lesson.")
    trade = _journal_trade(db, user, body.trade_id)
    setup = body.setup.strip()
    if not setup:
        raise ApiError("bad_request", "Setup cannot be empty.")

    def _clean(value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        return text or None

    now = now_ms()
    entry = JournalEntry(
        id=new_id("jrn"),
        user_id=user.id,
        trade_id=trade.id if trade is not None else None,
        symbol=body.symbol,
        side=body.side,
        setup=setup,
        body=(body.body or "").strip(),
        timeframe=body.timeframe,
        rating=body.rating,
        tags_json=json.dumps(body.tags),
        thesis=_clean(body.thesis),
        review=_clean(body.review),
        lesson=_clean(body.lesson),
        created_at=now,
        updated_at=now,
    )
    db.add(entry)
    db.flush()
    return {"ok": True, "data": {"entry": _serialize_journal(entry, trade)}}


@router.patch("/journal/{entry_id}")
def update_journal(entry_id: str, body: JournalUpdateIn, user: CurrentUser, db: DB):
    entry = db.get(JournalEntry, entry_id)
    if entry is None or entry.user_id != user.id:
        raise ApiError("not_found", "Journal entry not found.")
    data = body.model_dump(exclude_unset=True)
    trade: Trade | None = None
    if "trade_id" in data:
        trade = _journal_trade(db, user, data.pop("trade_id"))
        entry.trade_id = trade.id if trade is not None else None
    if "tags" in data:
        entry.tags_json = json.dumps(data.pop("tags") or [])
    allowed = {"symbol", "side", "setup", "body", "timeframe", "rating", "thesis", "review", "lesson"}
    for key, value in data.items():
        if key not in allowed:
            continue
        if key in {"symbol", "side", "setup"} and (value is None or not str(value).strip()):
            raise ApiError("bad_request", f"{key} cannot be empty.")
        if key == "body":
            # body is NOT NULL in the database; an explicit null clears it to "".
            entry.body = (value or "").strip()
        elif isinstance(value, str):
            setattr(entry, key, value.strip())
        else:
            setattr(entry, key, value)
    if not _journal_text_present((entry.body, entry.thesis, entry.review, entry.lesson)):
        raise ApiError("bad_request", "An entry needs a note, thesis, execution review or lesson.")
    entry.updated_at = now_ms()
    db.flush()
    if trade is None and entry.trade_id:
        trade = db.get(Trade, entry.trade_id)
        if trade is not None and trade.user_id != user.id:
            trade = None
    return {"ok": True, "data": {"entry": _serialize_journal(entry, trade)}}


@router.delete("/journal/{entry_id}")
def delete_journal(entry_id: str, user: CurrentUser, db: DB):
    entry = db.get(JournalEntry, entry_id)
    if entry is None or entry.user_id != user.id:
        raise ApiError("not_found", "Journal entry not found.")
    db.delete(entry)
    db.flush()
    return {"ok": True, "data": {"deleted": entry_id}}


# ── alerts ─────────────────────────────────────────────────────────────────


@router.get("/alerts")
def list_alerts(user: CurrentUser, db: DB):
    # Opening the page evaluates this account's armed levels first, so a level the
    # market already reached shows as fired immediately instead of at the next sweep.
    alerts_service.evaluate_once(db, user_id=user.id)
    rows = db.scalars(select(Alert).where(Alert.user_id == user.id).order_by(Alert.created_at.desc())).all()
    limit = limits_for(user).alerts
    return {
        "ok": True,
        "data": {
            "alerts": [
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
            ],
            "used": len(rows),
            "limit": limit,
        },
    }


@router.post("/alerts", status_code=201)
def create_alert(body: AlertIn, user: CurrentUser, db: DB):
    limit = limits_for(user).alerts
    used = db.scalar(select(func.count()).select_from(Alert).where(Alert.user_id == user.id)) or 0
    if used >= limit:
        raise ApiError("quota_exceeded", "Alert limit reached for your plan.", {"limit": limit, "used": used})
    alert = Alert(
        id=new_id("alr"),
        user_id=user.id,
        symbol=market.symbol_info(body.symbol).id,
        kind=body.kind,
        level=body.level,
        state="armed",
        created_at=now_ms(),
    )
    db.add(alert)
    db.flush()
    return {"ok": True, "data": {"alert": {"id": alert.id, "symbol": alert.symbol, "level": alert.level}}}


@router.delete("/alerts/{alert_id}")
def delete_alert(alert_id: str, user: CurrentUser, db: DB):
    alert = db.get(Alert, alert_id)
    if alert is None or alert.user_id != user.id:
        raise ApiError("not_found", "Alert not found.")
    db.delete(alert)
    return {"ok": True, "data": {"deleted": alert_id}}


# ── track record (public) ──────────────────────────────────────────────────


#: The public record is desk-wide (one result for every viewer) and changes only
#: when the grader settles a trade. Computing it loads every signal row, so a
#: short shared cache turns a burst of dashboard loads into one query without
#: showing a stale record (the grader runs on a 60 s clock anyway).
_TRACK_TTL_MS = 10_000
_track_cache: dict[str, tuple[int, dict]] = {}
_track_lock = threading.Lock()


@router.get("/track-record")
def track_record(db: DB, window: str = "all", symbol: str | None = None):
    # Read-only: the background grader owns writes; a GET must not grade.
    if window not in ("7d", "30d", "all"):
        raise ApiError("bad_request", "window must be one of 7d, 30d, all")
    scope = (symbol or "").strip().upper() or None
    if settings.env == "test":
        return {"ok": True, "data": grading.track_record(db, window, scope)}
    now = now_ms()
    cache_key = f"{window}:{scope or 'all'}"
    cached = _track_cache.get(cache_key)
    if cached is not None and now - cached[0] < _TRACK_TTL_MS:
        return {"ok": True, "data": cached[1]}
    with _track_lock:
        cached = _track_cache.get(cache_key)
        if cached is not None and now - cached[0] < _TRACK_TTL_MS:
            return {"ok": True, "data": cached[1]}
        data = grading.track_record(db, window, scope)
        _track_cache[cache_key] = (now, data)
    return {"ok": True, "data": data}
