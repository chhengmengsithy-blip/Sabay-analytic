"""Chart annotation API: drawable ICT/SMC geometry for the terminal.

Geometry is deterministic (engines). ``explain=true`` adds optional LLM narration
and reports any citation the model invented instead of showing it as fact.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from app.core.deps import DB, CurrentUser
from app.schemas import AnnotationExplainIn
from app.services import annotations as annotation_service
from app.services import usage

router = APIRouter(prefix="/charts", tags=["charts"])


@router.get("/annotations")
async def chart_annotations(
    user: CurrentUser,
    db: DB,
    symbol: str = Query(min_length=2, max_length=16),
    timeframe: str = Query(default="15m", max_length=4),
    limit: int = Query(default=60, ge=1, le=200),
    invalidated: bool = Query(default=False),
) -> dict[str, Any]:
    """Order blocks, fair value gaps, breakers, sweeps and the dealing range.

    Free and read-only (F-11): the chart polls this, so it never spends credits
    or calls a model. The narration lives on ``POST /charts/annotations/explain``.
    """
    payload = annotation_service.build(
        symbol,
        timeframe,
        limit=limit,
        include_invalidated=invalidated,
    )
    return {"ok": True, "data": payload}


@router.post("/annotations/explain")
async def chart_annotations_explain(body: AnnotationExplainIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    """Metered model narration of the same geometry (F-11: a POST, never a GET)."""
    payload = annotation_service.build(
        body.symbol,
        body.timeframe,
        limit=body.limit,
        include_invalidated=body.invalidated,
    )
    if payload.get("available"):
        async with usage.charged(db, user, "zone_explain") as note:
            payload["explanation"] = await annotation_service.explain(
                payload, symbol=body.symbol.upper(), timeframe=body.timeframe
            )
            if note is not None:
                payload["quota"] = note.as_dict()
    return {"ok": True, "data": payload}
