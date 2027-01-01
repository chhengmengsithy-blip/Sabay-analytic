"""Self-learning and post-trade investigation infrastructure.

Scope discipline:
* snapshots preserve exactly what was known when the signal was published;
* outcomes are recorded explicitly (TP1, TP2, TP3, SL, CANCELLED, EXPIRED, INVALIDATED);
* investigations are deterministic and evidence-based;
* lessons are curated, never applied automatically to live rules;
* nothing here updates model weights or triggers fine-tuning.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DBSession

from app.engines.learning_models import EngineLesson, EngineReview, EngineSignal
from app.engines.llm.validation import SignalProposal

OUTCOMES = ("TP1", "TP2", "TP3", "SL", "CANCELLED", "EXPIRED", "INVALIDATED")
CATEGORIES = ("trade_memory", "market_memory", "strategy_memory", "mistake_memory", "knowledge_memory")
CATEGORY_LABELS = {
    "trade_memory": "Trade Memory",
    "market_memory": "Market Memory",
    "strategy_memory": "Strategy Memory",
    "mistake_memory": "Mistake Memory",
    "knowledge_memory": "Knowledge Memory",
}
MIN_SAMPLE_FOR_CHANGE = 30


def _now_ms() -> int:
    return int(datetime.now(tz=UTC).timestamp() * 1000)


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)


def snapshot_from_evidence(
    evidence: Mapping[str, Any], *, atr: float | None = None, reason: str | None = None
) -> dict[str, Any]:
    """The exact context available at publication time, reduced to what a review needs."""
    structure = evidence.get("structure.market_structure", {}).get("results", {})
    ict = evidence.get("ict.liquidity", {}).get("results", {})
    regime = evidence.get("regime.market_regime", {}).get("results", {})
    volatility = evidence.get("technical.volatility", {}).get("results", {})
    momentum = evidence.get("technical.momentum", {}).get("results", {})
    return {
        "created_at": datetime.now(tz=UTC).isoformat(),
        "reason": reason,
        "atr": atr if atr is not None else volatility.get("atr", {}).get("value"),
        "structure": {
            "external_trend": structure.get("external", {}).get("trend"),
            "internal_trend": structure.get("internal", {}).get("trend"),
        },
        "ict": {
            "dealing_range": ict.get("dealing_range", {}),
            "active_fvgs": len(ict.get("fvg", {}).get("active", []) or []),
        },
        "regime": {
            "trend": regime.get("trend", {}).get("regime"),
            "direction": regime.get("trend", {}).get("direction"),
            "volatility": regime.get("volatility", {}).get("state"),
        },
        "momentum": {"rsi": momentum.get("rsi", {}).get("value")},
        "engine_keys": sorted(evidence),
    }


def record_signal(
    db: DBSession,
    proposal: SignalProposal,
    snapshot: Mapping[str, Any],
    *,
    user_id: str | None = None,
    published_at: int | None = None,
) -> EngineSignal:
    if proposal.side in {"NO_SETUP", "NO_TRADE"}:
        raise ValueError("only actionable proposals can be recorded as signals")
    entry, stop, tp1, tp2 = proposal.entry, proposal.stop_loss, proposal.tp1, proposal.tp2
    if entry is None or stop is None or tp1 is None or tp2 is None:
        raise ValueError("an actionable proposal needs entry, stop loss, TP1 and TP2")
    signal = EngineSignal(
        user_id=user_id,
        symbol=proposal.symbol,
        asset_class=proposal.asset_class,
        timeframe=proposal.timeframe,
        side=proposal.side,
        entry=float(entry),
        stop_loss=float(stop),
        tp1=float(tp1),
        tp2=float(tp2),
        confidence=proposal.confidence,
        published_at=published_at or _now_ms(),
        snapshot_json=_dump(snapshot),
    )
    db.add(signal)
    db.flush()
    return signal


def record_outcome(
    db: DBSession,
    signal_id: int,
    outcome: str,
    *,
    exit_price: float | None = None,
    at: int | None = None,
    r_multiple: float | None = None,
) -> dict[str, Any]:
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome must be one of {OUTCOMES}")
    signal = db.get(EngineSignal, signal_id)
    if signal is None:
        raise LookupError(f"signal {signal_id} not found")
    risk = abs(signal.entry - signal.stop_loss)
    if r_multiple is not None:
        r_multiple = float(r_multiple) if math.isfinite(float(r_multiple)) else None
    elif risk > 0:
        if outcome == "TP1":
            r_multiple = abs(signal.tp1 - signal.entry) / risk
        elif outcome == "TP2":
            r_multiple = abs(signal.tp2 - signal.entry) / risk
        elif outcome == "SL":
            r_multiple = -1.0
        elif exit_price is not None:
            direction = 1.0 if signal.side == "BUY" else -1.0
            r_multiple = direction * (exit_price - signal.entry) / risk
    signal.outcome = outcome
    signal.exit_price = exit_price
    signal.r_multiple = r_multiple
    signal.outcome_at = at or _now_ms()
    db.flush()
    return {"id": signal.id, "outcome": outcome, "r_multiple": r_multiple}


def investigate(db: DBSession, signal_id: int) -> dict[str, Any]:
    """Post-trade investigation from the stored snapshot only (no hindsight)."""
    signal = db.get(EngineSignal, signal_id)
    if signal is None:
        raise LookupError(f"signal {signal_id} not found")
    snapshot = json.loads(signal.snapshot_json or "{}")
    risk = abs(signal.entry - signal.stop_loss)
    findings: list[dict[str, Any]] = []
    direction = 1.0 if signal.side == "BUY" else -1.0

    atr = snapshot.get("atr")
    if atr and risk > 0:
        stop_atr = risk / float(atr)
        findings.append(
            {
                "area": "risk",
                "statement": f"Stop distance was {stop_atr:.2f} ATR.",
                "verdict": "tight" if stop_atr < 0.5 else "wide" if stop_atr > 3 else "normal",
            }
        )

    structure = snapshot.get("structure", {})
    trend = structure.get("external_trend")
    if trend:
        aligned = (trend.startswith("bullish") and direction > 0) or (trend.startswith("bearish") and direction < 0)
        findings.append(
            {
                "area": "market_structure",
                "statement": f"External structure at publication was {trend}.",
                "verdict": "aligned" if aligned else "counter_trend",
            }
        )

    dealing = snapshot.get("ict", {}).get("dealing_range", {})
    state = dealing.get("state") if isinstance(dealing, dict) else None
    if state:
        favourable = (state == "discount" and direction > 0) or (state == "premium" and direction < 0)
        findings.append(
            {
                "area": "ict",
                "statement": f"Entry was in {state} relative to the dealing range.",
                "verdict": "favourable" if favourable else "unfavourable",
            }
        )

    regime = snapshot.get("regime", {})
    if regime:
        findings.append(
            {
                "area": "regime",
                "statement": f"Regime was {regime.get('trend')} with {regime.get('volatility')} volatility.",
                "verdict": "recorded",
            }
        )

    if signal.outcome is None:
        verdict = "pending"
    else:
        verdict = "worked" if (signal.r_multiple or 0) > 0 else "failed" if (signal.r_multiple or 0) < 0 else "flat"

    review = EngineReview(signal_id=signal.id, created_at=_now_ms(), verdict=verdict, findings_json=_dump(findings))
    db.add(review)
    db.flush()

    candidate_lessons = []
    for finding in findings:
        if finding["verdict"] == "counter_trend":
            candidate_lessons.append(
                {
                    "category": "mistake_memory",
                    "statement": "Entering against confirmed external structure was reviewed as counter-trend.",
                    "tags": ["structure", "counter_trend"],
                }
            )
        if finding["verdict"] == "tight":
            candidate_lessons.append(
                {
                    "category": "trade_memory",
                    "statement": "A stop tighter than 0.5 ATR was flagged as noise-prone.",
                    "tags": ["stop", "atr"],
                }
            )
    return {
        "signal_id": signal.id,
        "outcome": signal.outcome,
        "r_multiple": signal.r_multiple,
        "verdict": verdict,
        "findings": findings,
        "candidate_lessons": candidate_lessons,
        "note": "Investigation uses only the stored publication snapshot; no hindsight data is applied.",
    }


def add_lesson(
    db: DBSession,
    category: str,
    statement: str,
    *,
    validated: bool = False,
    sample_size: int = 1,
    tags: Iterable[str] = (),
    source_signal_id: int | None = None,
) -> EngineLesson:
    if category not in CATEGORIES:
        raise ValueError(f"category must be one of {CATEGORIES}")
    lesson = EngineLesson(
        category=category,
        statement=statement,
        validated=validated,
        sample_size=int(sample_size),
        tags=",".join(sorted(set(tags))),
        source_signal_id=source_signal_id,
        created_at=_now_ms(),
    )
    db.add(lesson)
    db.flush()
    return lesson


def retrieve_lessons(
    db: DBSession,
    *,
    category: str | None = None,
    tags: Iterable[str] | None = None,
    only_validated: bool = True,
    limit: int = 10,
) -> list[dict[str, Any]]:
    statement = select(EngineLesson).order_by(EngineLesson.created_at.desc()).limit(max(1, min(limit, 100)))
    if category:
        statement = statement.where(EngineLesson.category == category)
    if only_validated:
        statement = statement.where(EngineLesson.validated.is_(True))
    rows = db.execute(statement).scalars().all()
    wanted = {tag.strip().lower() for tag in (tags or []) if tag.strip()}
    output: list[dict[str, Any]] = []
    for row in rows:
        row_tags = {tag.strip().lower() for tag in (row.tags or "").split(",") if tag.strip()}
        if wanted and not (wanted & row_tags):
            continue
        output.append(
            {
                "id": row.id,
                "category": row.category,
                "category_label": CATEGORY_LABELS.get(row.category, row.category),
                "statement": row.statement,
                "validated": row.validated,
                "sample_size": row.sample_size,
                "tags": sorted(row_tags),
                "created_at": datetime.fromtimestamp(row.created_at / 1000, tz=UTC).isoformat(),
            }
        )
    return output


def performance(db: DBSession) -> dict[str, Any]:
    """Expectancy, profit factor, drawdown and regime breakdown — not just win rate."""
    rows = db.execute(select(EngineSignal).where(EngineSignal.outcome.is_not(None))).scalars().all()
    closed = [row for row in rows if row.r_multiple is not None]
    if not closed:
        return {
            "closed_signals": 0,
            "note": "No closed signals yet; performance requires recorded outcomes.",
        }
    wins = [float(row.r_multiple) for row in closed if row.r_multiple is not None and row.r_multiple > 0]
    losses = [float(row.r_multiple) for row in closed if row.r_multiple is not None and row.r_multiple < 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    equity = 0.0
    peak = 0.0
    max_drawdown = 0.0
    for row in sorted(closed, key=lambda item: item.outcome_at or item.published_at):
        equity += row.r_multiple or 0.0
        peak = max(peak, equity)
        max_drawdown = min(max_drawdown, equity - peak)

    by_regime: dict[str, dict[str, Any]] = {}
    for row in closed:
        snapshot = json.loads(row.snapshot_json or "{}")
        key = (snapshot.get("regime") or {}).get("trend") or "unknown"
        bucket = by_regime.setdefault(key, {"count": 0, "sum_r": 0.0, "wins": 0})
        bucket["count"] += 1
        bucket["sum_r"] += row.r_multiple or 0.0
        bucket["wins"] += 1 if (row.r_multiple or 0) > 0 else 0

    return {
        "closed_signals": len(closed),
        "win_rate": round(len(wins) / len(closed), 4),
        "expectancy_r": round(sum(row.r_multiple or 0.0 for row in closed) / len(closed), 4),
        "profit_factor": round(gross_win / gross_loss, 3) if gross_loss else None,
        "total_r": round(sum(row.r_multiple or 0.0 for row in closed), 3),
        "max_drawdown_r": round(max_drawdown, 3),
        "by_regime": {
            key: {
                "count": value["count"],
                "expectancy_r": round(value["sum_r"] / value["count"], 4),
                "win_rate": round(value["wins"] / value["count"], 4),
            }
            for key, value in by_regime.items()
        },
        "note": "Metrics describe recorded outcomes only; they are not a forecast.",
    }


def evaluate_strategy_change(
    *, sample_size: int, out_of_sample: bool, improvement_r: float, previous_expectancy_r: float = 0.0
) -> dict[str, Any]:
    """Guardrail: never change live rules from a small or in-sample sample."""
    blockers: list[str] = []
    if sample_size < MIN_SAMPLE_FOR_CHANGE:
        blockers.append(f"sample_size {sample_size} < required {MIN_SAMPLE_FOR_CHANGE}")
    if not out_of_sample:
        blockers.append("out-of-sample validation is required")
    if improvement_r <= 0:
        blockers.append("no positive expectancy improvement")
    if previous_expectancy_r and improvement_r <= previous_expectancy_r:
        blockers.append("improvement does not beat the current expectancy")
    return {
        "accepted": not blockers,
        "blockers": blockers,
        "applied": False,
        "note": "Acceptance is a research decision only; live rules and model weights are never changed automatically.",
    }


def record_from_desk_signal(db: DBSession, signal: Any) -> dict[str, Any] | None:
    """Wire a finalized desk Signal into the investigation subsystem, once.

    Idempotent: an EngineSignal with the same symbol/timeframe/side/published_at
    already recorded is reused. Investigation reads only the stored publication
    context (``why_json``), never hindsight. Any failure returns None and must not
    break grading.
    """
    try:
        from app.engines.llm.validation import SignalProposal
        from app.services import engine, market

        state = str(getattr(signal, "state", "") or "").lower()
        state_map = {
            "tp3": "TP3",
            "tp2": "TP2",
            # tp2_hit is an open milestone and should not reach this mapper from
            # grading, but keep an explicit coarse mapping for direct callers.
            "tp2_hit": "TP2",
            "tp2_sl": "TP2",
            "tp1": "TP1",
            "tp1_sl": "TP1",
            "sl": "SL",
            "timed_out": "EXPIRED",
        }
        mapped = state_map.get(state)
        if mapped is None:
            return None
        published = int(getattr(signal, "opened_at", 0) or 0)
        existing = db.scalar(
            select(EngineSignal).where(
                EngineSignal.symbol == signal.symbol,
                EngineSignal.timeframe == signal.timeframe,
                EngineSignal.side == signal.direction,
                EngineSignal.published_at == published,
            )
        )
        snapshot: dict[str, Any] = {}
        try:
            why = json.loads(getattr(signal, "why_json", None) or "{}")
            if isinstance(why, dict):
                snapshot = {
                    key: why[key]
                    for key in ("engine", "tier", "tp2", "tp3", "family", "family_reliability", "promoted_from_plan")
                    if key in why
                }
        except Exception:
            snapshot = {}
        if existing is None:
            info = market.symbol_info(signal.symbol)
            confidence = float(getattr(signal, "confidence", 0.0) or 0.0)
            confidence = max(0.0, min(1.0, confidence))
            reasoning = str(getattr(signal, "reasoning", "") or "").strip()
            cancel_if = str(getattr(signal, "cancel_if", "") or "").strip()
            proposal = SignalProposal(
                symbol=info.id,
                asset_class=engine._asset_class(info.id),
                timeframe=signal.timeframe,
                side=signal.direction,
                entry=float(signal.entry),
                stop_loss=float(signal.stop),
                tp1=float(signal.target),
                tp2=float(snapshot.get("tp2") or signal.target),
                confidence=confidence,
                rationale=[reasoning[:240] or "Published by the shared structural gate ladder."],
                invalidation=[cancel_if[:240] or "Price reaches the published stop loss."],
                evidence_refs=["desk_signal"],
            )
            existing = record_signal(db, proposal, snapshot, published_at=published)
        if existing.outcome is None:
            realized = getattr(signal, "r_multiple", None)
            record_outcome(
                db,
                existing.id,
                mapped,
                exit_price=getattr(signal, "exit_price", None) or getattr(signal, "target", None),
                r_multiple=float(realized) if realized is not None else None,
                at=getattr(signal, "closed_at", None),
            )
        review = investigate(db, existing.id)
        return {
            "engine_signal_id": existing.id,
            "outcome": existing.outcome,
            "r_multiple": existing.r_multiple,
            "verdict": review.get("verdict"),
            "findings": review.get("findings"),
            "candidate_lessons": review.get("candidate_lessons"),
        }
    except Exception:
        return None


def outcome_counts(db: DBSession) -> dict[str, int]:
    rows = db.execute(select(EngineSignal.outcome, func.count()).group_by(EngineSignal.outcome)).all()
    return {str(outcome or "pending"): int(count) for outcome, count in rows}
