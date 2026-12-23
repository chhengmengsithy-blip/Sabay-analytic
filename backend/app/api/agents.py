"""The six-agent market analysis endpoint.

``POST /agents/analyze`` runs the five analysts and the final decision and returns
all six reports. It is deliberately separate from ``/markets/analysis`` (the
deterministic reasoning panel) and ``/engines/analysis`` (the raw engine call), so
each contract stays readable.

The decision is always one of BUY, SELL, BUY_LIMIT, SELL_LIMIT, NO_SETUP and it is
always re-validated in Python before it is returned.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.core.db import SessionLocal
from app.core.deps import DB, OptionalUser
from app.engines.llm import memory as desk_memory
from app.services import agent_history, desk_ai, market, six_agents, usage

router = APIRouter(tags=["agents"])
logger = logging.getLogger(__name__)


#: One cycle per closed bar, like the panel's own per-bar cache. Recomputing a
#: full detector sweep on every request would be pure waste: the bars did not change.
_CYCLE_CACHE: dict[tuple[str, str, int, str, str], tuple[float, dict[str, Any]]] = {}
_CYCLE_CACHE_SECONDS = 180.0


def _strategy_context(
    symbol: str,
    timeframe: str,
    profile: str | None = None,
    style: str | None = None,
) -> dict[str, Any] | None:
    """Run the one unified cycle and return the panel handoff.

    Never raises: a strategy-side failure must degrade the panel to exactly its
    previous behaviour, not break the request. Uses cached bars only, so a cold
    market cache leaves the panel untouched and no provider is called here.
    """
    try:
        import time

        from app.api.strategies import _cached_snapshot_context
        from app.engines.strategies.integration import panel_options
        from app.engines.strategies.orchestrator import run_cycle

        ctx = _cached_snapshot_context(symbol, timeframe, 300)
        if ctx is None or not ctx.get("bars"):
            return None

        bar_key = int(ctx["bars"][-1]["t"])
        key = (symbol.upper(), timeframe, bar_key, profile or "", style or "")
        cached = _CYCLE_CACHE.get(key)
        if cached is not None and (time.time() - cached[0]) < _CYCLE_CACHE_SECONDS:
            return cached[1]

        payload = panel_options(run_cycle(ctx, profile=profile, style=style))
        _CYCLE_CACHE[key] = (time.time(), payload)
        return payload
    except Exception:  # pragma: no cover - defensive boundary
        return None


class AgentsRequest(BaseModel):
    symbol: str = "XAUUSD"
    timeframe: str = "15m"
    risk: Literal["Low", "Medium", "High"] = "Medium"
    account: dict[str, Any] | None = Field(default=None, description="balance, currency, risk_percent")
    contract: dict[str, Any] | None = Field(default=None, description="tick size/value, contract size")
    spread: float | None = Field(default=None, ge=0)
    #: Opt-in: hand the unified strategy cycle to the panel as evidence.
    #: Default off, so existing callers and behaviour are unchanged.
    include_strategy_cycle: bool = True
    #: Low / medium / high risk and scalper / intraday / swing. Omitted, the desk
    #: defaults (medium / intraday) apply.
    profile: str | None = Field(default=None, max_length=12)
    style: str | None = Field(default=None, max_length=12)


@router.post("/agents/analyze")
async def analyze_agents(
    db: DB,
    user: OptionalUser,
    payload: AgentsRequest | None = None,
) -> dict:
    """Run all six agents for one symbol/timeframe."""
    body = payload or AgentsRequest()
    info = market.symbol_info(body.symbol)
    if body.timeframe not in market.TIMEFRAMES:
        return {
            "ok": False,
            "error": {"code": "bad_timeframe", "message": f"unsupported timeframe {body.timeframe!r}"},
        }
    bucket_key = f"agents:{info.id}:{body.timeframe}" if user is not None else f"anon:agents:{info.id}:{body.timeframe}"
    if not desk_ai._allow(bucket_key):
        return {"ok": False, "error": {"code": "rate_limited", "message": "Too many analyses; wait a moment."}}
    # Six model calls, charged to the plan's daily credits before they run.
    async with usage.charged(db, user, "agent_scan") as note:
        strategy_context = None
        if body.include_strategy_cycle:
            strategy_context = await asyncio.to_thread(
                _strategy_context, info.id, body.timeframe, body.profile, body.style
            )

        outcome = await six_agents.analyze_six(
            info.id,
            body.timeframe,
            risk_label=body.risk,
            account=body.account,
            contract=body.contract,
            spread=body.spread,
            strategy_context=strategy_context,
            # Self-learning: the panel is told what this desk has measured about its
            # own closed reads on this pair (None when there is no history at all).
            memory=desk_memory.prompt_block(db, info.id, body.timeframe),
        )
        # Every analysis is recorded, including NO_SETUP: the refusals are the part
        # of the history a trader actually checks, and a stored refusal costs one row.
        agent_history.from_outcome(
            db,
            outcome,
            symbol=info.id,
            timeframe=body.timeframe,
            source="api",
            user_id=user.id if user else None,
        )
    response_payload = outcome.model_dump()
    # The cycle the panel reasoned over, so the UI can show which risk profile and
    # style produced it — and why a style refuses this timeframe.
    if strategy_context is not None:
        response_payload["strategy"] = strategy_context
    if note is not None:
        response_payload["quota"] = note.as_dict()
    return {"ok": True, "data": response_payload}


@router.get("/agents/history")
def agent_read_history(
    db: DB,
    user: OptionalUser,
    symbol: str | None = None,
    limit: int = 30,
) -> dict:
    """Past six-agent decisions, newest first, with a summary of the decisions."""
    rows = agent_history.recent(db, user_id=user.id if user else None, symbol=symbol, limit=limit)
    return {
        "ok": True,
        "data": {
            "reads": [agent_history.serialize(row) for row in rows],
            "summary": agent_history.summary(rows),
        },
    }


@router.get("/agents/decisions")
def decision_types() -> dict:
    """The five official decision types, so no client invents a sixth."""
    return {
        "ok": True,
        "data": {
            "decisions": list(six_agents.DECISIONS),
            "priced": sorted(six_agents.PRICED_DECISIONS),
            "legacy": {"NO_TRADE": six_agents.normalize_decision("NO_TRADE")},
        },
    }


# ------------------------------------------------------------- streamed scans
#
# The six-agent scan can run for a minute: four analysts in parallel, then the
# risk check, then the final decision. A client that only sees the finished
# payload cannot tell an agent that answered from one still in flight, and a
# single long request can die at the web proxy's ceiling. So the scan is also
# available as a job that reports every agent the moment it lands; the
# synchronous endpoint above stays for callers that just want the outcome.

_AGENT_JOBS: dict[str, dict[str, Any]] = {}
_AGENT_TASKS: set[asyncio.Task[Any]] = set()
_AGENT_JOB_TTL_MS = 5 * 60_000


def _prune_agent_jobs() -> None:
    cutoff = int(time.time() * 1000) - _AGENT_JOB_TTL_MS
    for key in [k for k, job in _AGENT_JOBS.items() if job["started"] < cutoff]:
        _AGENT_JOBS.pop(key, None)


async def _run_agents_job(
    job_id: str,
    *,
    symbol: str,
    timeframe: str,
    risk: str,
    profile: str | None,
    style: str | None,
    include_strategy_cycle: bool,
    memory: str | None,
    user_id: str | None,
    account: dict[str, Any] | None = None,
    contract: dict[str, Any] | None = None,
    spread: float | None = None,
) -> None:
    job = _AGENT_JOBS.get(job_id)
    if job is None:
        return

    def on_event(kind: str, payload: dict[str, Any]) -> None:
        job["events"].append({"type": kind, **payload})

    try:
        strategy_context = None
        if include_strategy_cycle:
            strategy_context = await asyncio.to_thread(_strategy_context, symbol, timeframe, profile, style)
        outcome = await six_agents.analyze_six(
            symbol,
            timeframe,
            risk_label=risk,
            account=account,
            contract=contract,
            spread=spread,
            strategy_context=strategy_context,
            memory=memory,
            on_event=on_event,
        )
        try:
            with SessionLocal() as db:
                agent_history.from_outcome(
                    db, outcome, symbol=symbol, timeframe=timeframe, source="api", user_id=user_id
                )
                db.commit()
        except Exception:  # history is bookkeeping; the read already happened
            logger.warning("agent job history write failed", exc_info=True)
        payload = outcome.model_dump()
        if strategy_context is not None:
            payload["strategy"] = strategy_context
        job.update(status="done", data=payload)
    except Exception:
        logger.warning("agent job failed: %s", job_id, exc_info=True)
        job.update(status="failed", error="The six-agent analysis could not finish. Please try again.")


@router.post("/agents/analyze/jobs")
async def start_agents_job(
    db: DB,
    user: OptionalUser,
    payload: AgentsRequest | None = None,
) -> dict:
    """Start a six-agent scan and answer at once; poll the job for live agents."""
    body = payload or AgentsRequest()
    info = market.symbol_info(body.symbol)
    if body.timeframe not in market.TIMEFRAMES:
        return {
            "ok": False,
            "error": {"code": "bad_timeframe", "message": f"unsupported timeframe {body.timeframe!r}"},
        }
    bucket_key = f"agents:{info.id}:{body.timeframe}" if user is not None else f"anon:agents:{info.id}:{body.timeframe}"
    if not desk_ai._allow(bucket_key):
        return {"ok": False, "error": {"code": "rate_limited", "message": "Too many analyses; wait a moment."}}
    async with usage.charged(db, user, "agent_scan") as note:
        _prune_agent_jobs()
        job_id = uuid.uuid4().hex[:12]
        _AGENT_JOBS[job_id] = {
            "status": "running",
            "started": int(time.time() * 1000),
            "user_id": user.id if user is not None else None,
            "symbol": info.id,
            "timeframe": body.timeframe,
            "events": [],
            "data": None,
            "error": None,
        }
        memory = desk_memory.prompt_block(db, info.id, body.timeframe)
        task = asyncio.create_task(
            _run_agents_job(
                job_id,
                symbol=info.id,
                timeframe=body.timeframe,
                risk=body.risk,
                profile=body.profile,
                style=body.style,
                include_strategy_cycle=body.include_strategy_cycle,
                memory=memory,
                user_id=user.id if user is not None else None,
                account=body.account,
                contract=body.contract,
                spread=body.spread,
            )
        )
        _AGENT_TASKS.add(task)
        task.add_done_callback(_AGENT_TASKS.discard)
        return {
            "ok": True,
            "data": {
                "job_id": job_id,
                "status": "running",
                "symbol": info.id,
                "timeframe": body.timeframe,
                "quota": note.as_dict() if note else None,
            },
        }


@router.get("/agents/analyze/jobs/{job_id}")
def agents_job_status(job_id: str, user: OptionalUser = None) -> dict:
    """Poll one job: running, done (with the outcome), failed, plus each agent."""
    job = _AGENT_JOBS.get(job_id)
    owner = job.get("user_id") if job is not None else None
    if job is None or (owner is not None and owner != (user.id if user is not None else None)):
        return {"ok": False, "error": {"code": "unknown_job", "message": "that agent job is gone; start a new one"}}
    return {
        "ok": True,
        "data": {
            "job_id": job_id,
            "status": job["status"],
            "symbol": job["symbol"],
            "timeframe": job["timeframe"],
            "events": job["events"],
            "data": job["data"],
            "error": job["error"],
        },
    }
