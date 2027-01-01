"""Card lifecycle — the state machine that makes a PLAN a plan.

States
------
ARMED    a plan exists, the level has not been reached yet, an alert is armed
LIVE     a re-check confirmed it; this is the only state that may become a trade
STILL    price reached the level but the desk re-checked and did not confirm
EXPIRED  the "valid until" passed with price never reaching the level
CANCELLED the cancel condition triggered, or the user dismissed it
REFUSED  the desk declined to publish (R:R floor, cooldown, or news blackout)

Only LIVE transitions cost a daily signal. Plans that die are free by design.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, cast

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session as DBSession

from app.core.config import limits_for
from app.core.config import settings as cfg
from app.core.errors import ApiError
from app.core.security import new_id
from app.core.timeutil import day_key, floor_candle, hhmm, now_ms
from app.models import Alert, Card, CardEvent, NewsEvent, Signal, Trade, User
from app.services import decision, engine, market, pipeline, structural, usage


def _unit(*parts: object) -> float:
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def _event(db: DBSession, card: Card, kind: str, detail: str = "") -> None:
    db.add(CardEvent(card_id=card.id, kind=kind, detail=detail, created_at=now_ms()))


def recent_stop_outs(db: DBSession, user: User, symbol: str) -> int:
    since = now_ms() - cfg.signal_cooldown_minutes * 60_000
    return int(
        db.scalar(
            select(func.count(Trade.id)).where(
                and_(
                    Trade.user_id == user.id,
                    Trade.symbol == symbol,
                    Trade.state.in_(("stopped", "closed")),
                    Trade.r_multiple.is_not(None),
                    Trade.r_multiple < 0,
                    Trade.closed_at.is_not(None),
                    Trade.closed_at >= since,
                )
            )
        )
        or 0
    )


def active_news_event(db: DBSession, at_ms: int | None = None) -> NewsEvent | None:
    """Return the release we are inside the blackout window of, if any."""
    at = at_ms if at_ms is not None else now_ms()
    before = cfg.news_blackout_before_minutes * 60_000
    after = cfg.news_blackout_after_minutes * 60_000
    return db.scalar(
        select(NewsEvent)
        .where(NewsEvent.release_at >= at - after, NewsEvent.release_at <= at + before)
        .order_by(NewsEvent.release_at)
        .limit(1)
    )


def strategy_summary(engine_id: str | None) -> dict[str, Any] | None:
    """The strategy behind a card, even when it comes back from the database."""
    resolved = engine.resolve_strategy(engine_id or "")
    if resolved is None:
        return None
    from app.engines.bootstrap import ENGINE_REGISTRY

    metadata = ENGINE_REGISTRY.metadata(resolved)
    return {"id": resolved, "name": metadata.name, "category": metadata.category}


def _loads(raw: str | None) -> list[str]:
    import json

    try:
        value = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return [str(item) for item in value] if isinstance(value, list) else []


def _card_targets(card: Card) -> tuple[float, float, float]:
    """Full TP1-TP3 ladder, deriving legacy rows from entry/stop on read."""
    tp3 = getattr(card, "tp3", None)
    if tp3 is not None:
        return (float(card.tp1), float(card.tp2), float(tp3))
    risk = abs(float(card.entry) - float(card.stop))
    sign = 1.0 if card.direction == "BUY" else -1.0
    info = market.symbol_info(card.symbol)
    multiples = (structural.TP1_R, structural.TP2_R, structural.TP3_R)
    levels = [round(float(card.entry) + sign * risk * mult, info.digits) for mult in multiples]
    return (levels[0], levels[1], levels[2])


def serialize_card(card: Card, *, cached: bool = False, snapshot: dict | None = None) -> dict[str, Any]:
    import json

    tp1, tp2, tp3 = _card_targets(card)
    return {
        "id": card.id,
        "symbol": card.symbol,
        "timeframe": card.timeframe,
        "kind": card.kind,
        "direction": card.direction,
        "entry": card.entry,
        "entry_zone": [card.entry_low, card.entry_high] if card.entry_low is not None else None,
        "stop": card.stop,
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "rr": card.rr,
        "factors": {"met": card.factors_met, "total": card.factors_total},
        "conviction": card.conviction,
        "cautions": json.loads(card.cautions_json or "[]"),
        "valid_until": card.valid_until,
        "valid_until_label": hhmm(card.valid_until),
        "cancel_if": card.cancel_if,
        "alert_at": card.alert_at,
        "session": card.session,
        "playbook": card.playbook,
        "structure": card.structure,
        "smart_money": card.smart_money,
        "reasoning": card.reasoning,
        "tier": getattr(card, "tier", None),
        "tier_label": getattr(card, "tier_label", None),
        "engine": structural.GATE_ENGINE,
        "engine_version": structural.ENGINE_VERSION,
        "engine_label": structural.ENGINE_LABEL,
        "strength": getattr(card, "strength", None),
        "grade": getattr(card, "grade", None),
        "trade_ready": getattr(card, "trade_ready", None),
        "warnings": _loads(getattr(card, "warnings_json", None)),
        "exit_policy": "scale out TP1, runner to TP2, final target TP3",
        "state": card.state,
        "rechecks_used": card.rechecks_used,
        "rechecks_left": max(0, cfg.rechecks_per_card_per_day - card.rechecks_used),
        "source": card.source,
        "candle_ts": card.candle_ts,
        "created_at": card.created_at,
        "refused": card.kind == "REFUSED",
        "refusal_reason": card.refusal_reason,
        "strategy": getattr(card, "fresh_strategy", None) or strategy_summary(card.playbook),
        "cached": cached,
        # Present only when a lane was benched for this card.
        "lane_bench": getattr(card, "lane_bench", None),
        "strategy_check": getattr(card, "strategy_check", None),
        "usage": snapshot,
    }


def _strategy_verdict(symbol: str, timeframe: str) -> dict[str, Any] | None:
    """The unified cycle's verdict from cached bars only (never a provider call).

    Used to refuse a "TRADE NOW" that the strategy layer contradicts. A cold cache
    returns ``None`` and the card keeps its behaviour exactly as before.
    """
    try:
        from app.engines.strategies.analysis import strategy_context
        from app.services import feed

        bars = feed.cached_candles(symbol, timeframe, 300)
        if not bars:
            return None
        return strategy_context(symbol, timeframe, bars=bars)
    except Exception:  # never let the strategy layer block a card
        return None


#: States that mean a trade signal is still live on the desk. ``tp2_hit`` is the
#: open runner stage after the second partial, not a terminal result.
ACTIVE_TRADE_STATES = ("pending", "open", "tp1", "tp2_hit")
TRADE_KINDS = ("TRADE_NOW", "signal")
#: Every state where a signal (trade OR plan) is still waiting/open and must not
#: be duplicated by a near-identical read.
ACTIVE_SIGNAL_STATES = ("not_filled", "pending", "open", "tp1", "tp2_hit")
PUBLISHED_KINDS = ("TRADE_NOW", "signal", "PLAN", "RESTING")


def open_portfolio_positions(db: DBSession, user_id: str | None) -> list[dict[str, object]]:
    """Open published trades this scope holds, as portfolio exposure rows."""
    stmt = select(Signal).where(
        Signal.kind.in_(TRADE_KINDS),
        Signal.state.in_(ACTIVE_TRADE_STATES),
        or_(Signal.source.is_(None), Signal.source != "seed"),
    )
    if user_id is None:
        stmt = stmt.where(Signal.user_id.is_(None))
    else:
        stmt = stmt.where(or_(Signal.user_id == user_id, Signal.user_id.is_(None)))
    rows = db.scalars(stmt).all()
    return [{"symbol": row.symbol, "side": row.direction, "risk_percent": 1.0} for row in rows]


def active_trade_signal(
    db: DBSession,
    symbol: str,
    *,
    timeframe: str | None = None,
    user_id: str | None = None,
    exclude_card_id: str | None = None,
    exclude_signal_id: str | None = None,
) -> Signal | None:
    """The one active trade signal for a symbol/timeframe (per scope), if any.

    v16 keeps one open trade per instrument **and timeframe**: a new TRADE_NOW on
    15m is not published while an earlier 15m trade is pending/open/at TP1, but an
    independent 1h or 4h setup on the same instrument may publish its own signal.
    Opposite directions are still stopped by the symbol-wide flip cooldown, and
    duplicate suppression stays per symbol/timeframe/direction.
    """
    stmt = select(Signal).where(
        Signal.symbol == symbol.upper(),
        Signal.kind.in_(TRADE_KINDS),
        Signal.state.in_(ACTIVE_TRADE_STATES),
        # Demo history never blocks a real publication.
        or_(Signal.source.is_(None), Signal.source != "seed"),
    )
    if timeframe:
        stmt = stmt.where(Signal.timeframe == timeframe)
    if user_id is None:
        stmt = stmt.where(Signal.user_id.is_(None))
    else:
        stmt = stmt.where(or_(Signal.user_id == user_id, Signal.user_id.is_(None)))
    if exclude_card_id is not None:
        stmt = stmt.where(or_(Signal.card_id.is_(None), Signal.card_id != exclude_card_id))
    if exclude_signal_id is not None:
        stmt = stmt.where(Signal.id != exclude_signal_id)
    return db.scalar(stmt.order_by(Signal.opened_at.desc()).limit(1))




def active_signal_for(
    db: DBSession,
    symbol: str,
    timeframe: str,
    direction: str,
    *,
    user_id: str | None = None,
) -> Signal | None:
    """The active signal for one pair, timeframe and direction in this scope.

    Plans and trades share the same anti-spam rule: while one is still waiting or
    open, another read of the same side is a refresh/suppression, never a second
    feed row. Global desk signals are visible to users but never mutated by a
    user's read; callers check ``signal.user_id`` before refreshing.
    """
    stmt = select(Signal).where(
        Signal.symbol == symbol.upper(),
        Signal.timeframe == timeframe,
        Signal.direction == direction.upper(),
        Signal.kind.in_(PUBLISHED_KINDS),
        Signal.state.in_(ACTIVE_SIGNAL_STATES),
        or_(Signal.source.is_(None), Signal.source != "seed"),
    )
    if user_id is None:
        stmt = stmt.where(Signal.user_id.is_(None))
    else:
        stmt = stmt.where(or_(Signal.user_id == user_id, Signal.user_id.is_(None)))
    return db.scalar(stmt.order_by(Signal.opened_at.desc()).limit(1))


def signal_for_card(db: DBSession, user: User, card: Card) -> Signal | None:
    """The feed row a card owns, including a row refreshed by this newer card."""
    existing = db.scalar(select(Signal).where(Signal.card_id == card.id))
    if existing is not None:
        return existing
    candidate = active_signal_for(db, card.symbol, card.timeframe, card.direction, user_id=user.id)
    if (
        candidate is not None
        and candidate.user_id == user.id
        and candidate.kind in ("PLAN", "RESTING")
        and not candidate.filled
    ):
        return candidate
    return None


def signal_meta(card: Card, *, extra: dict | None = None) -> dict:
    """The provenance block stored in ``why_json`` for a card signal."""
    tp1, tp2, tp3 = _card_targets(card)
    risk = abs(float(card.entry) - float(card.stop))

    def _rr(level: float) -> float | None:
        return round(abs(float(level) - float(card.entry)) / risk, 2) if risk > 0 else None

    meta = {
        "engine": structural.GATE_ENGINE,
        "engine_version": structural.ENGINE_VERSION,
        "engine_label": structural.ENGINE_LABEL,
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "rr_tp1": _rr(tp1),
        "rr_tp2": _rr(tp2),
        "rr_tp3": _rr(tp3),
        "exit_policy": "scale out TP1, runner to TP2, final target TP3",
        "tier": getattr(card, "tier", None),
        "tier_label": getattr(card, "tier_label", None),
        "strength": getattr(card, "strength", None),
        "grade": getattr(card, "grade", None),
        "trade_ready": getattr(card, "trade_ready", None),
        "warnings": _loads(getattr(card, "warnings_json", None)),
    }
    if extra:
        meta.update(extra)
    return meta


def recent_opposite_signal(
    db: DBSession,
    symbol: str,
    direction: str,
    *,
    user_id: str | None = None,
) -> Signal | None:
    """The most recent published signal in the opposite direction, if inside the flip cooldown.

    BUY then SELL minutes apart on the same symbol is the whipsaw pattern that made
    the feed unreadable (and chopped the record). Opposite-direction publication on
    a symbol waits ``signal_flip_cooldown_minutes`` after the previous signal.
    """
    window_ms = int(cfg.signal_flip_cooldown_minutes) * 60_000
    cutoff = now_ms() - window_ms
    stmt = select(Signal).where(
        Signal.symbol == symbol.upper(),
        Signal.direction != direction,
        Signal.opened_at >= cutoff,
        Signal.kind.in_(("TRADE_NOW", "signal", "PLAN", "RESTING")),
        or_(Signal.source.is_(None), Signal.source != "seed"),
    )
    if user_id is None:
        stmt = stmt.where(Signal.user_id.is_(None))
    else:
        stmt = stmt.where(or_(Signal.user_id == user_id, Signal.user_id.is_(None)))
    return db.scalar(stmt.order_by(Signal.opened_at.desc()).limit(1))


def create_card(
    db: DBSession,
    user: User,
    *,
    symbol: str,
    timeframe: str,
    source: str = "terminal",
    playbook: str | None = None,
    risk: str | None = None,
    mode: str | None = None,
    at_ms: int | None = None,
    structure_stop: float | None = None,
    structure_note: str | None = None,
) -> tuple[Card, bool, dict]:
    """Analyze one chart. Returns (card, cached, usage snapshot)."""
    import json

    info = market.symbol_info(symbol)
    symbol = info.id
    at = at_ms if at_ms is not None else now_ms()
    candle_ts = floor_candle(at, timeframe)

    requested = (playbook or "Auto (AI picks best)").strip() or "Auto (AI picks best)"
    # One card per candle (the schema enforces it). Switching the strategy inside
    # that candle replaces the read instead of returning another strategy's card.
    existing = db.scalar(
        select(Card).where(
            Card.user_id == user.id,
            Card.symbol == symbol,
            Card.timeframe == timeframe,
            Card.candle_ts == candle_ts,
            Card.source == source,
        )
    )
    if existing is not None:
        # A second press inside the same candle is a cached read — but the levels
        # are recomputed first. If the engine revision changed the geometry (a
        # new stop band, a fixed ATR basis), the stored card is refreshed in place
        # instead of serving numbers the engine no longer stands behind.
        fresh = engine.analyze(
            symbol=symbol,
            timeframe=timeframe,
            playbook=playbook or "Auto (AI picks best)",
            risk=risk or "Medium",
            mode=mode or "Intraday",
            candle_ts=candle_ts,
            structure_stop=structure_stop,
            structure_note=structure_note,
        )
        # Engine revisions move levels by whole ATR bands, not by a tick. A live
        # feed can wobble a freshly-formed bar by a few points between two reads
        # inside the same candle (FX 5 decimals, indices 1 decimal); tolerating
        # that noise keeps an unchanged read cached instead of re-pricing it.
        anchor = max(abs(existing.entry or 0.0), abs(existing.stop or 0.0), 1.0)
        tolerance = max(10 ** -market.symbol_info(symbol).digits, anchor * 5e-5)
        switched = existing.playbook != requested
        stale = switched or any(
            abs((getattr(existing, field) or 0.0) - getattr(fresh, field)) > tolerance
            for field in ("entry", "stop", "tp1", "tp2", "tp3")
        )
        if stale:
            for field in (
                "entry",
                "stop",
                "tp1",
                "tp2",
                "tp3",
                "rr",
                "kind",
                "direction",
                "conviction",
                # The entry zone belongs to a resting order; leaving it behind made a
                # market card advertise a stale limit price.
                "entry_low",
                "entry_high",
            ):
                setattr(existing, field, getattr(fresh, field))
            existing.playbook = requested
            existing.factors_met = fresh.factors_met
            existing.factors_total = fresh.factors_total
            # The cautions explain the levels, so they are rebuilt with them.
            existing.cautions_json = json.dumps(fresh.cautions)
            existing.cancel_if = fresh.cancel_if
            existing.structure = fresh.structure
            existing.smart_money = fresh.smart_money
            existing.reasoning = fresh.reasoning
            existing.alert_at = fresh.alert_at
            # request-scoped result block: not a column, so it is attached dynamically
            cast(Any, existing).fresh_strategy = fresh.strategy
            _event(
                db,
                existing,
                "strategy_changed" if switched else "geometry_refreshed",
                (
                    f"read recomputed for {requested}"
                    if switched
                    else "engine revision — levels recomputed for this candle"
                ),
            )
        else:
            _event(db, existing, "cached_read", "same candle — no new read issued")
        return existing, not stale, usage.snapshot(db, user).as_dict()

    blackout = active_news_event(db, at)
    limits = limits_for(user)
    pre_news_ok = bool(limits.analyzer_per_day)  # VIP/Premium carry the pre-news read

    result = engine.analyze(
        symbol=symbol,
        timeframe=timeframe,
        playbook=playbook or "Auto (AI picks best)",
        risk=risk or "Medium",
        mode=mode or "Intraday",
        candle_ts=candle_ts,
        structure_stop=structure_stop,
        structure_note=structure_note,
    )

    cautions = list(result.cautions)
    stopped = recent_stop_outs(db, user, symbol)
    if stopped >= cfg.signal_cooldown_stops:
        result.refused = True
        result.kind = "REFUSED"
        result.refusal_reason = (
            f"cooldown:{stopped} stop-outs on {symbol} in the last {cfg.signal_cooldown_minutes // 60}h"
        )
        cautions.append(
            f"{stopped} trades on this symbol were stopped out in the last "
            f"{cfg.signal_cooldown_minutes // 60}h, so none is added now"
        )
    if blackout is not None and not pre_news_ok:
        result.refused = True
        result.kind = "REFUSED"
        result.refusal_reason = f"news_blackout:{blackout.name}"
        cautions.append(
            f"Entries paused around {blackout.name}. Reopens at "
            f"{hhmm(blackout.release_at + cfg.news_blackout_after_minutes * 60_000)}."
        )
    elif blackout is not None and pre_news_ok:
        cautions.append(f"Pre-news window around {blackout.name}: reference levels only, size down.")

    now = now_ms()
    # The single decision pipeline runs over the priced card before anything is
    # persisted or published: data quality, technical/ICT/SMC validation, risk
    # (strict inputs), final geometry. A risk rejection refuses the read; warnings
    # (missing spread/sizing inputs) travel as cautions and the read stays a plan.
    try:
        pipeline_trace = pipeline.evaluate_card(
            symbol,
            timeframe,
            result,
            open_positions=open_portfolio_positions(db, user.id),
        )
    except Exception as exc:  # defensive: a trace failure must not publish blind
        pipeline_trace = {
            "publishable": False,
            "risk_status": "NOT_EVALUATED",
            "risk_warnings": [str(exc)[:120]],
            "risk_errors": [],
        }
    if result.kind == "TRADE_NOW" and not bool(getattr(result, "trade_ready", True)):
        result.kind = "PLAN"
        cautions.append(
            "Gated setup withheld from publication: price is extended from the mean or momentum is "
            "exhausted — this card stays a plan until a pullback forms."
        )
    if pipeline_trace.get("risk_status") == "REJECTED" and not result.refused:
        result.refused = True
        result.kind = "REFUSED"
        result.refusal_reason = "risk_validation: " + "; ".join(pipeline_trace.get("risk_errors") or [])[:160]
        cautions.append(
            "Risk validation rejected this plan: "
            + "; ".join(pipeline_trace.get("risk_errors") or [])[:160]
        )
    elif pipeline_trace.get("risk_warnings"):
        cautions.append("Risk validation: " + "; ".join(pipeline_trace["risk_warnings"][:2])[:200])
    card = Card(
        id=new_id("crd"),
        user_id=user.id,
        symbol=symbol,
        timeframe=timeframe,
        kind=result.kind,
        direction=result.direction,
        entry=result.entry,
        entry_low=result.entry_low,
        entry_high=result.entry_high,
        stop=result.stop,
        tp1=result.tp1,
        tp2=result.tp2,
        tp3=result.tp3,
        rr=result.rr,
        factors_met=result.factors_met,
        factors_total=result.factors_total,
        conviction=result.conviction,
        cautions_json=json.dumps(cautions),
        refusal_reason=result.refusal_reason,
        valid_until=result.valid_until,
        cancel_if=result.cancel_if,
        alert_at=result.alert_at,
        session=result.session,
        playbook=result.playbook,
        structure=result.structure,
        smart_money=result.smart_money,
        reasoning=result.reasoning,
        tier=getattr(result, "tier", None) or None,
        tier_label=getattr(result, "tier_label", None) or None,
        strength=float(getattr(result, "strength", 0.0) or 0.0) or None,
        grade=getattr(result, "grade", None) or None,
        trade_ready=bool(getattr(result, "trade_ready", True)),
        warnings_json=json.dumps(list(getattr(result, "warnings", []) or [])),
        state="CANCELLED" if result.kind == "REFUSED" else ("LIVE" if result.kind == "TRADE_NOW" else "ARMED"),
        rechecks_used=0,
        recheck_day=day_key(now),
        source=source,
        candle_ts=candle_ts,
        created_at=now,
        updated_at=now,
    )
    # The strategy block is a result of this run, not stored state: attach it so
    # the response can show exactly which engine ran and what it said.
    cast(Any, card).fresh_strategy = result.strategy
    db.add(card)
    db.flush()
    _event(db, card, "created", f"{card.kind} {card.direction} {card.entry} rr=1:{card.rr}")

    snap = usage.snapshot(db, user)

    if card.kind == "REFUSED":
        snap = usage.snapshot(db, user)
        db.flush()
        return card, False, snap.as_dict()

    # Two systems price this desk: the card engine (structure and levels) and the
    # unified strategy cycle (families and evidence). A TRADE NOW is only published
    # when both agree; a contradiction degrades to a PLAN, which still shows the
    # whole trade but spends no signal credit and stores no record.
    verdict = _strategy_verdict(card.symbol, card.timeframe)
    # An armed limit is an order too: disagreement demotes it to a plan just like a
    # market entry, otherwise the desk would show a resting order it does not stand by.
    if card.kind in {"TRADE_NOW", "RESTING"} and verdict and verdict.get("available"):
        decision = str(verdict.get("decision") or "")
        against = decision in {"BUY", "SELL"} and decision != card.direction
        quiet = decision in {"NO_SETUP", "CONFLICT", "BLOCKED"}
        if against or quiet:
            card.kind = "PLAN"
            cast(Any, card).strategy_check = verdict.get("decision")
            note = (
                f"{card.kind.replace('_', ' ')} withheld — the strategy cycle reads {decision}"
                + (" against this direction" if against else " (no qualifying setup)")
            )
            caution_lines = list(json.loads(card.cautions_json or "[]"))
            caution_lines.append(note)
            card.cautions_json = json.dumps(caution_lines)
            _event(db, card, "strategy_disagrees", note)

    # A lane that measurably loses is not published. The card is still returned
    # (the trader sees the plan and the record), but no signal is stored and no
    # signal credit is spent.
    lane: dict[str, Any] | None = None
    if card.kind == "TRADE_NOW":
        from app.services.lanes import verdict_for

        lane = verdict_for(db, card.timeframe, card.playbook)
        if lane.get("benched"):
            import json as _json

            cast(Any, card).lane_bench = lane
            # The caution has to land in the persisted column: a dynamic attribute
            # would not survive serialization or the next read.
            caution_lines = list(_json.loads(card.cautions_json or "[]"))
            caution_lines.append(
                f"Lane benched — {card.timeframe} {card.playbook}: {lane.get('reason')}"
            )
            card.cautions_json = _json.dumps(caution_lines)
            _event(db, card, "lane_benched", lane.get("reason") or "lane benched")

    # One active trade signal per symbol: a second setup waits as a plan until the
    # open trade resolves (TP1/stp/close).
    if card.kind == "TRADE_NOW":
        active = active_trade_signal(
            db, card.symbol, timeframe=card.timeframe, user_id=user.id, exclude_card_id=card.id
        )
        if active is not None:
            card.kind = "PLAN"
            caution_lines = list(json.loads(card.cautions_json or "[]"))
            caution_lines.append(
                f"An active signal on {card.symbol} {card.timeframe} is still open — "
                "this read stays a plan until it resolves."
            )
            card.cautions_json = json.dumps(caution_lines[:3])
            _event(db, card, "active_signal_open", f"active signal {active.id} on {card.symbol}")

    # Flip-flop guard: an opposite-direction signal published moments ago blocks a
    # new publication (and a new trade credit) on this symbol until the cooldown ends.
    opposite = recent_opposite_signal(db, card.symbol, card.direction, user_id=user.id)
    flip_blocked = opposite is not None
    if flip_blocked and opposite is not None:
        if card.kind == "TRADE_NOW":
            card.kind = "PLAN"
        caution_lines = list(json.loads(card.cautions_json or "[]"))
        age_minutes = max(0, round((now_ms() - int(opposite.opened_at or 0)) / 60_000))
        caution_lines.append(
            f"Opposite {opposite.direction} signal on {card.symbol} was published "
            f"{age_minutes} min ago — this read stays a plan and is not added to the feed "
            f"during the {int(cfg.signal_flip_cooldown_minutes)} min flip cooldown."
        )
        card.cautions_json = json.dumps(caution_lines[:4])
        _event(db, card, "flip_cooldown", f"opposite {opposite.direction} signal {opposite.id}")

    # Anti-spam / one-active-setup rule. A repeated read of the same pair, timeframe
    # and side either refreshes the single active plan row (same setup, newer levels)
    # or is suppressed while an active trade/plan is already live. It never appends
    # another near-identical row to the feed.
    refresh_signal: Signal | None = None
    duplicate_suppressed = False
    if not flip_blocked:
        active_same = active_signal_for(db, card.symbol, card.timeframe, card.direction, user_id=user.id)
        if active_same is not None:
            mine = active_same.user_id == user.id
            refreshable = mine and not active_same.filled and active_same.kind in ("PLAN", "RESTING")
            if refreshable:
                refresh_signal = active_same
            else:
                duplicate_suppressed = True
                if card.kind == "TRADE_NOW":
                    card.kind = "PLAN"
                caution_lines = list(json.loads(card.cautions_json or "[]"))
                caution_lines.insert(
                    0,
                    f"An active {active_same.kind} {active_same.direction} signal on "
                    f"{card.symbol} {card.timeframe} is still {active_same.state} — this read "
                    "updates the plan on screen and is not added as another signal.",
                )
                card.cautions_json = json.dumps(caution_lines[:4])
                _event(
                    db,
                    card,
                    "duplicate_suppressed",
                    f"active {active_same.kind} {active_same.direction} signal {active_same.id}",
                )

    if card.kind == "TRADE_NOW" and not (lane or {}).get("benched") and not flip_blocked and not duplicate_suppressed:
        snap = usage.consume_signal(db, user)
        if refresh_signal is not None:
            # A newly gated trade upgrades the waiting plan row in place: one signal,
            # no duplicate feed entry, credit spent once.
            _refresh_signal(db, user, card, refresh_signal, now, promoted=True)
        else:
            _publish_signal(db, user, card)
    else:
        if card.kind == "TRADE_NOW":
            # A benched lane is a plan, not a trade: it is recorded as a plan so the
            # track record cannot count it as a published signal.
            card.kind = "PLAN"
        # Every priced plan the desk produces is recorded in the Signals feed, with
        # its own kind and its tier in the cautions. It spends no signal credit and
        # the track record counts only TRADE_NOW rows, but the trader sees the
        # terminal's plan in Signals — which is where it used to never appear.
        # A repeated setup refreshes that row instead of appending a duplicate, and
        # during the flip cooldown the row is withheld so the feed never shows BUY
        # and SELL side by side; the card itself is still returned above.
        if not flip_blocked and not duplicate_suppressed:
            if refresh_signal is not None:
                _refresh_signal(db, user, card, refresh_signal, now, promoted=False)
            else:
                _publish_signal(db, user, card)
        # Arm the plan-level alert unless the user turned it off. A refreshed plan
        # reuses its armed alert instead of stacking one per read.
        from app.core.deps import settings_for

        prefs = settings_for(db, user)
        if not flip_blocked and not duplicate_suppressed and prefs.notify_plan_level:
            existing_alert = db.scalar(
                select(Alert)
                .where(
                    Alert.user_id == user.id,
                    Alert.symbol == card.symbol,
                    Alert.kind == "Plan level",
                    Alert.state == "armed",
                )
                .order_by(Alert.created_at.desc())
                .limit(1)
            )
            if existing_alert is not None:
                existing_alert.level = card.alert_at
                existing_alert.card_id = card.id
                _event(db, card, "alert_updated", f"alert already armed at {card.alert_at}")
            else:
                db.add(
                    Alert(
                        id=new_id("alr"),
                        user_id=user.id,
                        symbol=card.symbol,
                        kind="Plan level",
                        level=card.alert_at,
                        state="armed",
                        card_id=card.id,
                        created_at=now,
                    )
                )
                _event(db, card, "alert_armed", f"alert armed at {card.alert_at}")

    db.flush()
    return card, False, snap.as_dict()


def _regime_for(symbol: str, timeframe: str) -> str | None:
    """Regime at publication time, from cached closed bars only.

    Deliberately non-fetching: publishing a signal must not depend on a provider
    round trip. When the cache is cold the regime stays unknown rather than being
    guessed, and ``reliability`` reports those rows under ``unknown``.
    """
    try:
        from app.engines.strategies.evidence import MarketSnapshot
        from app.engines.strategies.regime import classify
        from app.services import feed

        bars = feed.cached_candles(symbol, timeframe, 300)
        if not bars:
            return None
        snapshot = MarketSnapshot.from_context(
            {"symbol": symbol, "timeframe": timeframe, "bars": bars}
        )
        read = classify(snapshot)
        return read.regime if read.status == "OK" else None
    except Exception:  # never let analytics break publication
        return None


def _publish_signal(db: DBSession, user: User, card: Card) -> Signal:
    # One row per card: publishing again (a recheck that finds price at the level,
    # a second Analyze on the same candle) returns the row that already exists.
    existing = db.scalar(select(Signal).where(Signal.card_id == card.id))
    if existing is not None:
        return existing

    published_at = now_ms()
    order_type = "MARKET" if card.kind == "TRADE_NOW" else "LIMIT"
    signal = Signal(
        id=new_id("sig"),
        card_id=card.id,
        user_id=user.id,
        symbol=card.symbol,
        timeframe=card.timeframe,
        kind=card.kind,
        direction=card.direction,
        entry=card.entry,
        # The graded target is the *first* target: TP1 (0.5-1R). Grading covers the
        # desk's scale-out: partial at TP1, stop to entry, runner TP2 (1-1.5R), final TP3 at 2R.
        target=card.tp1,
        stop=card.stop,
        conviction=card.conviction,
        cautions_json=card.cautions_json,
        playbook=card.playbook,
        regime=_regime_for(card.symbol, card.timeframe),
        # A market order waits for its first post-publication bar; a resting/plan
        # limit waits for a touch. PLAN is not a market fill just because its card
        # was produced by the same engine.
        state="pending" if order_type == "MARKET" else "not_filled",
        order_type=order_type,
        opened_at=published_at,
        closed_at=None,
        r_multiple=None,
        filled=False,
        why_json=json.dumps(signal_meta(card, extra={"first_published_at": published_at})),
        # Only a published TRADE_NOW is announced. A plan lives in the Signals feed
        # for the trader to see; it must not wake a phone or sit in the broadcast
        # queue ahead of a real signal.
        notified_at=None if card.kind == "TRADE_NOW" else published_at,
    )
    db.add(signal)
    _event(db, card, "signal_published", signal.id)
    return signal


def _refresh_tolerance(symbol: str, *values: float | None) -> float:
    """Tiny live-feed wobble that must not count as an intentional reprice."""
    try:
        digits = market.symbol_info(symbol).digits
        tick = 10 ** -int(digits)
    except Exception:
        tick = 1e-8
    anchor = max((abs(float(value)) for value in values if value is not None), default=1.0)
    return max(tick, anchor * 5e-5)


def _refresh_is_material(
    signal: Signal,
    old_meta: dict[str, Any],
    card: Card,
    *,
    new_kind: str,
    new_order_type: str,
) -> bool:
    """Whether a refresh changes the order contract, not just the live wobble."""
    if signal.kind != new_kind or signal.order_type != new_order_type or signal.direction != card.direction:
        return True

    tp1, tp2, tp3 = _card_targets(card)
    new_levels = {
        "entry": float(card.entry),
        "stop": float(card.stop),
        "tp1": float(tp1),
        "tp2": float(tp2),
        "tp3": float(tp3),
    }
    old_levels = {
        "entry": float(signal.entry),
        "stop": float(signal.stop),
        "tp1": float(signal.target),
        "tp2": old_meta.get("tp2"),
        "tp3": old_meta.get("tp3"),
    }
    tolerance = _refresh_tolerance(card.symbol, *new_levels.values(), *[
        value for value in old_levels.values() if isinstance(value, (int, float))
    ])
    for key, new_value in new_levels.items():
        old_value = old_levels.get(key)
        if old_value is None:
            return True
        try:
            if abs(float(old_value) - float(new_value)) > tolerance:
                return True
        except (TypeError, ValueError):
            return True
    return False


def _refresh_signal(
    db: DBSession,
    user: User,
    card: Card,
    signal: Signal,
    now: int,
    *,
    promoted: bool,
) -> Signal:
    """Merge a repeated setup into its one active feed row instead of spamming.

    An unfilled plan keeps its identity and first publication time. A refresh only
    resets grading state when the order contract materially changes; an unchanged
    read merely records ``refreshed_at``/``refresh_count``. A newly gated setup may
    promote the same row to TRADE_NOW, and that intentional promotion gets a fresh
    market-order publication time. The row is never duplicated.
    """
    try:
        old_meta = json.loads(signal.why_json or "{}")
        if not isinstance(old_meta, dict):
            old_meta = {}
    except (TypeError, ValueError):
        old_meta = {}

    first_published_at = int(old_meta.get("first_published_at") or signal.opened_at or now)
    refresh_count = int(old_meta.get("refresh_count") or 0) + 1
    new_kind = "TRADE_NOW" if promoted else str(card.kind)
    new_order_type = "MARKET" if promoted or card.kind == "TRADE_NOW" else "LIMIT"
    material = promoted or _refresh_is_material(
        signal, old_meta, card, new_kind=new_kind, new_order_type=new_order_type
    )

    if not material:
        # Same order, same levels within feed noise: preserve every grading and
        # notification field. Only refresh provenance/audit metadata.
        meta = dict(old_meta)
        meta.update(
            {
                "first_published_at": first_published_at,
                "refresh_count": refresh_count,
                "refreshed_at": now,
            }
        )
        signal.why_json = json.dumps(meta)
        if signal.opened_at is None:
            signal.opened_at = first_published_at
        _event(db, card, "signal_refreshed", signal.id)
        return signal

    meta = signal_meta(
        card,
        extra={
            "first_published_at": first_published_at,
            "refresh_count": refresh_count,
            "refreshed_at": now,
            **({"promoted_from_plan": True, "promoted_at": now} if promoted else {}),
        },
    )
    signal.kind = new_kind
    signal.direction = card.direction
    signal.entry = card.entry
    signal.target = card.tp1
    signal.stop = card.stop
    signal.conviction = card.conviction
    signal.cautions_json = card.cautions_json
    signal.playbook = card.playbook
    signal.regime = _regime_for(card.symbol, card.timeframe)
    signal.order_type = new_order_type
    if promoted:
        # A market promotion is a new executable event; the original plan timestamp
        # remains in why_json.first_published_at for identity/history.
        signal.opened_at = now
    elif signal.opened_at is None:
        signal.opened_at = first_published_at
    signal.state = "pending" if new_order_type == "MARKET" else "not_filled"
    signal.filled = False
    signal.closed_at = None
    signal.r_multiple = None
    signal.notified_at = None if new_order_type == "MARKET" else now
    signal.result_notified_at = None
    signal.result_state = None
    for column in ("mfe_r", "mae_r"):
        if hasattr(signal, column):
            setattr(signal, column, None)
    signal.why_json = json.dumps(meta)
    _event(db, card, "signal_promoted" if promoted else "signal_refreshed", signal.id)
    return signal


def recheck(db: DBSession, user: User, card: Card) -> dict[str, Any]:
    """Run the automatic re-check when price reaches the level."""
    now = now_ms()
    today = day_key(now)

    if card.recheck_day != today:
        card.rechecks_used = 0
        card.recheck_day = today

    if card.state in ("EXPIRED", "CANCELLED"):
        raise ApiError("conflict", "This plan already ended. Run Analyze for a fresh read.", {"state": card.state})
    if card.state == "LIVE":
        return {"outcome": "live", "message": "This plan is already live.", "card": serialize_card(card)}

    if now > card.valid_until:
        card.state = "EXPIRED"
        card.updated_at = now
        _event(db, card, "expired", "valid until passed")
        raise ApiError("conflict", "This plan expired before price reached the level.", {"state": "EXPIRED"})

    usage.check_recheck_allowance(card.rechecks_used, cfg.rechecks_per_card_per_day)
    card.rechecks_used += 1
    card.updated_at = now

    price = market.quote(card.symbol, now)
    at_level = abs(price - card.entry) <= max(
        abs(card.entry - card.stop) * 0.25, market.symbol_info(card.symbol).base * 0.0006
    )
    confirmed = False
    reject_reason: str | None = None
    if at_level:
        # Structural revalidation replaces the old hash roll: the setup must still
        # exist on the current closed series, in the same direction, and the market
        # data must pass the publication gate.
        gate = decision.publication_gate(card.symbol, card.timeframe, now_ms=now)
        if not gate["allowed"]:
            reject_reason = f"data quality: {gate.get('block_reason')}"
        else:
            bars = market.candles(card.symbol, card.timeframe, 260)
            htf = (
                decision.fetch_htf_bars(card.symbol, card.timeframe)
                if decision.higher_timeframe(card.timeframe)
                else None
            )
            setup = structural.evaluate_any(
                symbol=card.symbol,
                timeframe=card.timeframe,
                bars=bars,
                digits=market.symbol_info(card.symbol).digits,
                price=price,
                htf_bars=htf,
            )
            valid_tiers = {
                structural.TIER_GATED,
                structural.TIER_ALIGNED_TRIGGER,
                structural.TIER_PULLBACK,
                structural.TIER_ENGINE,
            }
            if not setup.found or setup.card is None:
                reject_reason = f"structural re-validation: {setup.reason or 'no setup'}"
            elif setup.card["direction"] != card.direction:
                reject_reason = (
                    f"structural re-validation reads {setup.card['direction']} against the {card.direction} plan"
                )
            elif setup.tier not in valid_tiers:
                reject_reason = f"structural re-validation is only {setup.tier}"
            elif setup.tier == structural.TIER_GATED and not setup.card.get("trade_ready", True):
                reject_reason = "structural re-validation is extended or momentum-exhausted"
            else:
                confirmed = True

    if at_level and confirmed and card.kind in ("PLAN", "RESTING", "TRADE_NOW"):
        opposite = recent_opposite_signal(db, card.symbol, card.direction, user_id=user.id)
        if opposite is not None:
            card.state = "STILL"
            note = f"opposite {opposite.direction} signal is still in its flip cooldown on {card.symbol}"
            _event(db, card, "recheck_still", note)
            db.flush()
            return {
                "outcome": "still",
                "message": f"still a plan — {note}; wait for the cooldown before a new trade.",
                "card": serialize_card(card, snapshot=usage.snapshot(db, user).as_dict()),
                "rechecks_left": max(0, cfg.rechecks_per_card_per_day - card.rechecks_used),
            }
        existing_signal = signal_for_card(db, user, card)
        active = active_trade_signal(
            db,
            card.symbol,
            timeframe=card.timeframe,
            user_id=user.id,
            exclude_card_id=card.id,
            exclude_signal_id=existing_signal.id if existing_signal is not None else None,
        )
        if active is not None:
            card.state = "STILL"
            note = f"active signal {active.id} is still open on {card.symbol} {card.timeframe}"
            _event(db, card, "recheck_still", note)
            db.flush()
            return {
                "outcome": "still",
                "message": f"still a plan — {note}; wait for it to resolve before a new trade.",
                "card": serialize_card(card, snapshot=usage.snapshot(db, user).as_dict()),
                "rechecks_left": max(0, cfg.rechecks_per_card_per_day - card.rechecks_used),
            }
        card.state = "LIVE"
        card.kind = "TRADE_NOW"
        _event(db, card, "recheck_live", f"price {price} confirmed at {card.entry} by structural re-validation")
        signal = _promote_signal(db, user, card, existing_signal)
        # Credits are consumed only after the promotion actually succeeded.
        snap = usage.consume_signal(db, user)
        db.flush()
        return {
            "outcome": "live",
            "message": "is now live — open the TRADE NOW card and verify your broker.",
            "card": serialize_card(card, snapshot=snap.as_dict()),
            "signal_id": signal.id,
        }

    card.state = "STILL"
    note = f"price {price} did not confirm"
    if reject_reason:
        note = f"{note}: {reject_reason}"
    _event(db, card, "recheck_still", note)
    db.flush()
    return {
        "outcome": "still",
        "message": "still a plan, not a trade — do not enter.",
        "card": serialize_card(card, snapshot=usage.snapshot(db, user).as_dict()),
        "rechecks_left": max(0, cfg.rechecks_per_card_per_day - card.rechecks_used),
    }


def _promote_signal(db: DBSession, user: User, card: Card, existing: Signal | None) -> Signal:
    """Turn the card's plan row into a real TRADE_NOW signal, exactly once.

    The card's Signal row was created when the plan was born (kind=PLAN). On
    promotion it is upgraded in place — kind TRADE_NOW, MARKET, fresh pending
    state, notifications cleared so the broadcaster announces it — while the
    TP1/TP2/TP3 ladder is preserved in ``target`` and ``why_json``.
    """
    now = now_ms()
    if existing is None:
        existing = signal_for_card(db, user, card)
    if existing is None:
        signal = _publish_signal(db, user, card)
        published_meta = json.loads(signal.why_json or "{}")
        published_meta.update({"promoted_from_plan": True, "promoted_at": now})
        signal.why_json = json.dumps(published_meta)
        return signal
    try:
        old_meta = json.loads(existing.why_json or "{}")
        if not isinstance(old_meta, dict):
            old_meta = {}
    except (TypeError, ValueError):
        old_meta = {}
    first_published_at = int(old_meta.get("first_published_at") or existing.opened_at or now)
    meta = signal_meta(
        card,
        extra={
            "first_published_at": first_published_at,
            "refresh_count": int(old_meta.get("refresh_count") or 0) + 1,
            "refreshed_at": now,
            "promoted_from_plan": True,
            "promoted_at": now,
        },
    )
    existing.kind = "TRADE_NOW"
    existing.order_type = "MARKET"
    existing.state = "pending"
    existing.filled = False
    existing.opened_at = now
    existing.closed_at = None
    existing.r_multiple = None
    existing.direction = card.direction
    existing.entry = card.entry
    existing.target = card.tp1
    existing.stop = card.stop
    existing.conviction = card.conviction
    existing.cautions_json = card.cautions_json
    existing.playbook = card.playbook
    existing.user_id = user.id
    existing.notified_at = None
    existing.result_notified_at = None
    existing.result_state = None
    for column in ("mfe_r", "mae_r"):
        if hasattr(existing, column):
            setattr(existing, column, None)
    existing.why_json = json.dumps(meta)
    _event(db, card, "signal_promoted", existing.id)
    return existing


def publish_chart_signal(
    db: DBSession | None,
    user: Any,
    signal: dict[str, Any] | None,
    *,
    symbol: str,
    timeframe: str,
    analyzer_source: str,
) -> Signal | None:
    """Persist a priced Chart Analyzer read as a normal gradable Signal.

    The analyzer has its own rich payload, but the Signals feed and track record
    read the ``signals`` table. This is the narrow adapter between the two. It is
    deliberately defensive: chart reads also run with ``db=None`` in unit tests
    and against stubbed plan services, so persistence must never break the read.
    """
    if db is None or not isinstance(signal, dict):
        return None
    direction = str(signal.get("direction") or "").upper()
    order_type = str(signal.get("order_type") or "").upper()
    if direction not in {"BUY", "SELL"} or order_type not in {"MARKET", "LIMIT"}:
        return None
    try:
        entry = float(signal["entry"])
        stop = float(signal["stop"])
        tp1 = float(signal["tp1"])
        tp2 = float(signal["tp2"])
        tp3 = float(signal["tp3"])
    except (KeyError, TypeError, ValueError):
        return None
    if not all(value > 0 for value in (entry, stop, tp1, tp2, tp3)):
        return None

    user_id = getattr(user, "id", None)
    symbol = str(symbol or signal.get("symbol") or "").upper()
    timeframe = str(timeframe or signal.get("timeframe") or "")
    if not symbol or not timeframe:
        return None

    try:
        existing = active_signal_for(db, symbol, timeframe, direction, user_id=user_id)
        if existing is not None:
            # One active setup per pair/timeframe/direction. A repeated chart read
            # must not append a second row; the live row already owns this setup.
            return existing

        now = now_ms()
        risk = abs(entry - stop)

        def _rr(level: float) -> float | None:
            return round(abs(level - entry) / risk, 2) if risk > 0 else None

        meta = {
            "source": analyzer_source,
            "analyzer_source": analyzer_source,
            "chart_kind": signal.get("kind"),
            "order_type": order_type,
            "tp1": tp1,
            "tp2": tp2,
            "tp3": tp3,
            "rr_tp1": signal.get("rr_tp1") if signal.get("rr_tp1") is not None else _rr(tp1),
            "rr_tp2": signal.get("rr_tp2") if signal.get("rr_tp2") is not None else _rr(tp2),
            "rr_tp3": signal.get("rr_tp3") if signal.get("rr_tp3") is not None else _rr(tp3),
            "exit_policy": "scale out TP1, runner to TP2, final target TP3",
            "tier": signal.get("tier"),
            "tier_label": signal.get("tier_label"),
            "strength": signal.get("strength"),
            "grade": signal.get("grade"),
            "trade_ready": signal.get("trade_ready"),
            "engine": signal.get("engine") or structural.GATE_ENGINE,
            "engine_version": signal.get("engine_version") or structural.ENGINE_VERSION,
            "engine_label": signal.get("engine_label") or structural.ENGINE_LABEL,
            "warnings": [str(item) for item in (signal.get("warnings") or [])],
            "first_published_at": now,
            "refreshed_at": now,
            "refresh_count": 0,
        }
        row = Signal(
            id=new_id("sig"),
            card_id=None,
            user_id=user_id,
            symbol=symbol,
            timeframe=timeframe,
            # "signal" is the legacy published-trade kind and is counted by the
            # track record; PLAN/RESTING are deliberately reported apart.
            kind="signal",
            direction=direction,
            entry=entry,
            target=tp1,
            stop=stop,
            conviction="Standard",
            cautions_json=json.dumps(meta["warnings"]),
            playbook="chart_analyzer",
            regime=_regime_for(symbol, timeframe),
            source=analyzer_source,
            order_type=order_type,
            state="pending" if order_type == "MARKET" else "not_filled",
            opened_at=now,
            closed_at=None,
            r_multiple=None,
            filled=False,
            notified_at=now,
            why_json=json.dumps(meta),
        )
        db.add(row)
        db.flush()
        return row
    except Exception:
        # The analyzer response is still valid even if the optional feed write is not.
        log = logging.getLogger("spt.plans")
        log.exception("chart signal persistence failed for %s %s", symbol, timeframe)
        return None


def expire_due(db: DBSession, user: User) -> int:
    now = now_ms()
    rows = db.scalars(select(Card).where(Card.user_id == user.id, Card.state.in_(("ARMED", "STILL")))).all()
    expired = 0
    for card in rows:
        if now > card.valid_until:
            card.state = "EXPIRED"
            card.updated_at = now
            _event(db, card, "expired", "swept by expiry")
            expired += 1
    db.flush()
    return expired


def dismiss(db: DBSession, user: User, card: Card, reason: str = "dismissed by user") -> Card:
    if card.user_id != user.id:
        raise ApiError("forbidden", "That card belongs to another account.")
    card.state = "CANCELLED"
    card.updated_at = now_ms()
    _event(db, card, "cancelled", reason)
    for alert in db.scalars(select(Alert).where(Alert.card_id == card.id, Alert.state == "armed")).all():
        alert.state = "cancelled"
    db.flush()
    return card
