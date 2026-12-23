"""Decision history for the six-agent read.

A six-agent run ends in one of five decisions. Four of them carry prices; the
fifth, ``NO_SETUP``, does not, and that is the one a trader most often wants to
look back at ("did the desk tell me to stay out before that move?").

``signals`` is a *graded plan*: it needs a direction, an entry, a target and a
stop, so it cannot hold a refusal. This module keeps those refusals — and the
priced decisions too — in ``agent_reads``, one row per analysis, so history,
grading and the accuracy review read the same record the panel showed.
"""

from __future__ import annotations

import json
import secrets
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AgentRead

#: A refusal is a decision, not a failure: it is stored so it can be reviewed.
PRICED = {"BUY", "SELL", "BUY_LIMIT", "SELL_LIMIT"}


def _now_ms() -> int:
    return int(time.time() * 1000)


#: Rows written inside the same millisecond must still sort in the order they were
#: written, so the newest decision is always the newest decision.
_last_at = 0


def _next_stamp() -> int:
    global _last_at
    stamp = max(_now_ms(), _last_at + 1)
    _last_at = stamp
    return stamp


def record(
    db: Session,
    *,
    symbol: str,
    timeframe: str,
    decision: str,
    entry: float | None = None,
    stop: float | None = None,
    tp1: float | None = None,
    tp2: float | None = None,
    tp3: float | None = None,
    tp4: float | None = None,
    tp5: float | None = None,
    confidence: float | None = None,
    reasons: list[str] | None = None,
    missing_agents: list[str] | None = None,
    data_status: str | None = None,
    source: str = "api",
    user_id: str | None = None,
    card_id: str | None = None,
) -> AgentRead:
    """Store one analysis. Never rewrites an earlier row."""
    row = AgentRead(
        id=f"ar_{secrets.token_hex(8)}",
        user_id=user_id,
        card_id=card_id,
        symbol=symbol.upper(),
        timeframe=timeframe,
        decision=decision,
        entry=entry if decision in PRICED else None,
        stop=stop if decision in PRICED else None,
        tp1=tp1 if decision in PRICED else None,
        tp2=tp2 if decision in PRICED else None,
        tp3=tp3 if decision in PRICED else None,
        tp4=tp4 if decision in PRICED else None,
        tp5=tp5 if decision in PRICED else None,
        confidence=confidence,
        reasons=json.dumps(reasons or []),
        missing_agents=json.dumps(missing_agents or []),
        data_status=data_status,
        source=source,
        created_at=_next_stamp(),
    )
    db.add(row)
    db.commit()
    return row


def serialize(row: AgentRead) -> dict[str, Any]:
    """One history row as the frontend reads it."""
    return {
        "id": row.id,
        "symbol": row.symbol,
        "timeframe": row.timeframe,
        "decision": row.decision,
        "priced": row.decision in PRICED,
        "entry": row.entry,
        "stop": row.stop,
        "tp1": row.tp1,
        "tp2": row.tp2,
        "tp3": getattr(row, "tp3", None),
        "tp4": getattr(row, "tp4", None),
        "tp5": getattr(row, "tp5", None),
        "confidence": row.confidence,
        "reasons": _load(row.reasons),
        "missing_agents": _load(row.missing_agents),
        "data_status": row.data_status,
        "source": row.source,
        "card_id": row.card_id,
        "created_at": row.created_at,
    }


def _load(raw: str) -> list[str]:
    try:
        value = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    return [str(item) for item in value] if isinstance(value, list) else []


def recent(
    db: Session,
    *,
    user_id: str | None = None,
    symbol: str | None = None,
    limit: int = 30,
) -> list[AgentRead]:
    """Newest first, scoped to the caller.

    F-05: `user_id=None` used to mean "no filter" and returned every account's
    reads. An anonymous caller now sees only desk-wide rows (user_id IS NULL),
    never another user's history; a signed-in caller sees only their own.
    """
    query = (
        select(AgentRead)
        .order_by(AgentRead.created_at.desc(), AgentRead.id.desc())
        .limit(max(1, min(limit, 200)))
    )
    if user_id is not None:
        query = query.where(AgentRead.user_id == user_id)
    else:
        query = query.where(AgentRead.user_id.is_(None))
    if symbol:
        query = query.where(AgentRead.symbol == symbol.upper())
    return list(db.scalars(query))


def summary(rows: list[AgentRead]) -> dict[str, Any]:
    """How the desk has decided recently, without grading anything it cannot."""
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.decision] = counts.get(row.decision, 0) + 1
    priced = [row for row in rows if row.decision in PRICED]
    return {
        "total": len(rows),
        "by_decision": counts,
        "priced": len(priced),
        "no_setup": counts.get("NO_SETUP", 0),
        "share_no_setup": round(counts.get("NO_SETUP", 0) / len(rows), 3) if rows else None,
    }


def from_outcome(
    db: Session,
    outcome: Any,
    *,
    symbol: str,
    timeframe: str,
    source: str = "api",
    user_id: str | None = None,
    card_id: str | None = None,
) -> AgentRead:
    """Persist the final agent of a six-agent outcome."""
    final = outcome.final
    return record(
        db,
        symbol=symbol,
        timeframe=timeframe,
        decision=final.decision,
        entry=final.entry,
        stop=final.stop,
        tp1=final.tp1,
        tp2=final.tp2,
        tp3=getattr(final, "tp3", None),
        tp4=getattr(final, "tp4", None),
        tp5=getattr(final, "tp5", None),
        confidence=final.confidence,
        reasons=[final.no_setup_reason] if final.no_setup_reason else [final.technical_summary][:1],
        missing_agents=list(getattr(outcome, "missing_agents", []) or []),
        data_status=getattr(outcome, "data_status", None),
        source=source,
        user_id=user_id,
        card_id=card_id,
    )
