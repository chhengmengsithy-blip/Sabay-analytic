"""Engine Library API: discovery, execution, validation, research and learning.

Discovery is public; execution and every write require an authenticated account.
"""

from __future__ import annotations

import json
from datetime import UTC
from typing import Any, Literal, cast

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.api.admin import AdminUser
from app.core.deps import DB, CurrentUser
from app.core.errors import ApiError
from app.engines.bootstrap import ENGINE_REGISTRY
from app.engines.config import CONFIG_VERSION
from app.engines.config import catalog as parameter_catalog
from app.engines.data import quality_report
from app.engines.fundamentals import research_registry
from app.engines.learning import (
    add_lesson,
    evaluate_strategy_change,
    investigate,
    outcome_counts,
    performance,
    record_outcome,
    record_signal,
    retrieve_lessons,
)
from app.engines.llm.agents import AnalysisRequest, Orchestrator
from app.engines.llm.providers import router_from_env
from app.engines.llm.tools import EngineToolCatalog, ToolPolicy
from app.engines.llm.validation import PublishGate, SignalProposal
from app.engines.portfolio import PortfolioConfig, validate_portfolio_exposure
from app.engines.risk import RiskConfig, validate_trading_plan
from app.engines.schemas import EngineInput, MarketData, TradingPlan

router = APIRouter(prefix="/engines", tags=["engines"])

MAX_BARS = 5000
catalog_tools = EngineToolCatalog(ENGINE_REGISTRY, ToolPolicy(max_bars=MAX_BARS))
llm_router = router_from_env()
orchestrator = Orchestrator(catalog_tools, router=llm_router)
gate = PublishGate()


class PlanValidationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan: TradingPlan
    atr: float | None = Field(default=None, gt=0)
    spread: float | None = Field(default=None, ge=0)
    contract: dict[str, Any] | None = None
    account: dict[str, Any] | None = None
    min_reward_risk: float | None = Field(default=None, gt=0)


class PortfolioCheckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str
    side: Literal["BUY", "SELL"]
    risk_percent: float = Field(gt=0)
    open_positions: list[dict[str, Any]] = Field(default_factory=list)
    limits: dict[str, float] | None = None


class SignalRecordingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal: SignalProposal
    snapshot: dict[str, Any] = Field(default_factory=dict)


class OutcomeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: str
    exit_price: float | None = None


class LessonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str
    statement: str = Field(min_length=8, max_length=2000)
    validated: bool = False
    sample_size: int = Field(default=1, ge=1)
    tags: list[str] = Field(default_factory=list)
    source_signal_id: int | None = None


class ChangeProposalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sample_size: int = Field(ge=0)
    out_of_sample: bool
    improvement_r: float
    previous_expectancy_r: float = 0.0


class ResearchQueryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbols: list[str] = Field(default_factory=list)
    since_hours: int = Field(default=24, ge=1, le=24 * 30)
    limit: int = Field(default=20, ge=1, le=100)


# ---------------------------------------------------------------- discovery


@router.get("/catalog")
def catalog() -> dict[str, Any]:
    return {
        "ok": True,
        "data": {
            "config_version": CONFIG_VERSION,
            "engines": [metadata.model_dump() for metadata in ENGINE_REGISTRY.catalog()],
            "count": len(ENGINE_REGISTRY.ids()),
            "categories": ENGINE_REGISTRY.by_category(),
        },
    }


@router.get("/parameters")
def parameters() -> dict[str, Any]:
    return {"ok": True, "data": {"version": CONFIG_VERSION, "parameters": parameter_catalog()}}


@router.get("/llm/tools")
def llm_tools(user: CurrentUser) -> dict[str, Any]:
    return {"ok": True, "data": {"tools": catalog_tools.list_tools(), "allowlisted": catalog_tools.allowed()}}


@router.get("/llm/skills")
def llm_skills() -> dict[str, Any]:
    """Every skill the analyst panel runs, grouped by role."""
    from app.engines.llm.skills import registry_snapshot

    return {"ok": True, "data": registry_snapshot()}


@router.get("/llm/knowledge")
def llm_knowledge(category: str | None = Query(default=None)) -> dict[str, Any]:
    """Curated trading knowledge library (read-only, no market data)."""
    from app.engines.llm import knowledge as trading_knowledge

    entries = trading_knowledge.all_entries()
    if category:
        entries = [entry for entry in entries if entry.category == category]
    return {
        "ok": True,
        "data": {
            **trading_knowledge.stats(),
            "entries": [entry.to_dict() for entry in entries],
        },
    }


@router.get("/llm/knowledge/retrieve")
def llm_knowledge_retrieve(
    symbol: str | None = Query(default=None),
    timeframe: str | None = Query(default=None),
    regime: str | None = Query(default=None),
    asset_class: str | None = Query(default=None),
    limit: int = Query(default=5, ge=1, le=12),
) -> dict[str, Any]:
    """Deterministic just-in-time retrieval for one market context."""
    from app.engines.llm import knowledge as trading_knowledge

    picked = trading_knowledge.retrieve(
        symbol=symbol,
        timeframe=timeframe,
        regime=regime,
        asset_class=asset_class,
        limit=limit,
    )
    return {
        "ok": True,
        "data": {
            "entries": [entry.to_dict() for entry in picked],
            "prompt": trading_knowledge.prompt_block(
                symbol=symbol, timeframe=timeframe, regime=regime, asset_class=asset_class, limit=limit
            ),
        },
    }


@router.get("/llm/knowledge/{entry_id}")
def llm_knowledge_entry(entry_id: str) -> dict[str, Any]:
    from app.engines.llm import knowledge as trading_knowledge

    entry = trading_knowledge.get_entry(entry_id)
    if entry is None:
        return {
            "ok": False,
            "error": {"code": "not_found", "message": f"no knowledge entry {entry_id!r}"},
        }
    return {"ok": True, "data": entry.to_dict()}


@router.get("/llm/providers")
def llm_providers(user: CurrentUser) -> dict[str, Any]:
    """Configured providers, order and models. Never returns key material."""
    if llm_router is None:
        return {"ok": True, "data": {"enabled": False, "order": [], "providers": []}}
    return {"ok": True, "data": llm_router.describe()}


@router.get("/llm/health")
async def llm_health(user: CurrentUser, probe: bool = False) -> dict[str, Any]:
    """Provider configuration, and live reachability only when explicitly asked."""
    if llm_router is None:
        return {"ok": True, "data": {"enabled": False, "providers": [], "probed": False}}
    data: dict[str, Any] = {**llm_router.describe(), "probed": False}
    if probe:
        data["health"] = await llm_router.health()
        data["probed"] = True
    return {"ok": True, "data": data}


@router.get("/research/status")
def research_status(user: CurrentUser) -> dict[str, Any]:
    return {"ok": True, "data": research_registry.status()}


@router.post("/research/news")
def research_news(body: ResearchQueryIn, user: CurrentUser) -> dict[str, Any]:
    from datetime import datetime, timedelta

    since = datetime.now(tz=UTC) - timedelta(hours=body.since_hours)
    result = research_registry.news(symbols=body.symbols, since=since, limit=body.limit)
    return {"ok": True, "data": result.model_dump(mode="json")}


@router.get("/research/calendar")
def research_calendar(
    user: CurrentUser,
    days: int = Query(default=7, ge=1, le=60),
) -> dict[str, Any]:
    from datetime import datetime, timedelta

    start = datetime.now(tz=UTC)
    result = research_registry.calendar(start=start, end=start + timedelta(days=days))
    return {"ok": True, "data": result.model_dump(mode="json")}


@router.get("/research/macro")
def research_macro(
    user: CurrentUser, indicator: str = Query(min_length=2), country: str = Query(min_length=2)
) -> dict[str, Any]:
    result = research_registry.macro(indicator=indicator, country=country)
    return {"ok": True, "data": result.model_dump(mode="json")}


@router.get("/learning/performance")
def learning_performance(user: CurrentUser, db: DB) -> dict[str, Any]:
    return {
        "ok": True,
        "data": {
            "performance": performance(db),
            "outcomes": outcome_counts(db),
        },
    }


@router.get("/learning/memory")
def learning_memory(
    user: CurrentUser,
    db: DB,
    symbol: str | None = None,
    timeframe: str | None = None,
) -> dict[str, Any]:
    """What the desk has learned about itself, and the exact block the model is given.

    Read-only (F-11): recomputing the lessons is a write and lives on
    ``POST /engines/learning/memory/refresh``.
    """
    from app.engines.llm import memory as desk_memory

    data = desk_memory.snapshot(db, symbol, timeframe)
    return {"ok": True, "data": data}


@router.post("/learning/memory/refresh")
def learning_memory_refresh(
    user: CurrentUser,
    db: DB,
    symbol: str | None = None,
    timeframe: str | None = None,
) -> dict[str, Any]:
    """Re-derive the lessons from the graded record, then return the snapshot."""
    from app.engines.llm import memory as desk_memory

    desk_memory.derive(db)
    data = desk_memory.snapshot(db, symbol, timeframe)
    return {"ok": True, "data": data}


@router.get("/learning/lessons")
def learning_lessons(
    user: CurrentUser,
    db: DB,
    category: str | None = None,
    tags: str | None = None,
    limit: int = Query(default=10, ge=1, le=100),
) -> dict[str, Any]:
    tag_list = [tag.strip() for tag in (tags or "").split(",") if tag.strip()]
    return {"ok": True, "data": {"lessons": retrieve_lessons(db, category=category, tags=tag_list, limit=limit)}}


@router.post("/learning/lessons")
def learning_add_lesson(body: LessonIn, admin: AdminUser, db: DB) -> dict[str, Any]:
    try:
        lesson = add_lesson(
            db,
            body.category,
            body.statement,
            validated=body.validated,
            sample_size=body.sample_size,
            tags=body.tags,
            source_signal_id=body.source_signal_id,
        )
    except ValueError as exc:
        raise ApiError("bad_request", str(exc)) from exc
    return {"ok": True, "data": {"id": lesson.id, "category": lesson.category, "validated": lesson.validated}}


@router.post("/learning/change-proposal")
def learning_change_proposal(body: ChangeProposalIn, user: CurrentUser) -> dict[str, Any]:
    decision = evaluate_strategy_change(
        sample_size=body.sample_size,
        out_of_sample=body.out_of_sample,
        improvement_r=body.improvement_r,
        previous_expectancy_r=body.previous_expectancy_r,
    )
    return {"ok": True, "data": decision}


@router.post("/learning/signals")
def learning_record_signal(body: SignalRecordingIn, admin: AdminUser, db: DB) -> dict[str, Any]:
    try:
        signal = record_signal(db, body.proposal, body.snapshot, user_id=admin.id)
    except ValueError as exc:
        raise ApiError("bad_request", str(exc)) from exc
    db.commit()
    return {"ok": True, "data": {"id": signal.id, "published_at": signal.published_at}}


@router.post("/learning/signals/{signal_id}/outcome")
def learning_record_outcome(signal_id: int, body: OutcomeIn, admin: AdminUser, db: DB) -> dict[str, Any]:
    try:
        result = record_outcome(db, signal_id, body.outcome, exit_price=body.exit_price)
    except LookupError as exc:
        raise ApiError("not_found", str(exc)) from exc
    except ValueError as exc:
        raise ApiError("bad_request", str(exc)) from exc
    db.commit()
    return {"ok": True, "data": result}


@router.post("/learning/signals/{signal_id}/investigate")
def learning_investigate(signal_id: int, admin: AdminUser, db: DB) -> dict[str, Any]:
    try:
        report = investigate(db, signal_id)
    except LookupError as exc:
        raise ApiError("not_found", str(exc)) from exc
    db.commit()
    return {"ok": True, "data": report}


@router.post("/validate/plan")
def validate_plan_endpoint(body: PlanValidationIn, user: CurrentUser) -> dict[str, Any]:
    risk = RiskConfig(min_reward_risk=body.min_reward_risk) if body.min_reward_risk else RiskConfig()
    validation = validate_trading_plan(
        body.plan,
        risk=risk,
        atr_value=body.atr,
        spread=body.spread,
        contract=body.contract,
        account=body.account,
    )
    return {"ok": True, "data": validation.model_dump()}


@router.post("/validate/portfolio")
def validate_portfolio(body: PortfolioCheckIn, user: CurrentUser) -> dict[str, Any]:
    """Check one candidate trade against correlated-cluster and total risk caps."""
    try:
        config = PortfolioConfig(**cast(Any, body.limits)) if body.limits else PortfolioConfig()
        config.validate()
    except (TypeError, ValueError) as exc:
        raise ApiError("bad_request", f"invalid portfolio limits: {exc}") from exc
    result = validate_portfolio_exposure(
        new_position={"symbol": body.symbol, "side": body.side, "risk_percent": body.risk_percent},
        open_positions=cast(Any, body.open_positions),
        config=config,
    )
    return {"ok": True, "data": result}


@router.post("/validate/market-data")
def validate_market_data(data: MarketData, user: CurrentUser) -> dict[str, Any]:
    if len(data.candles) > MAX_BARS:
        raise ApiError("bad_request", f"At most {MAX_BARS} candles may be validated in one call.")
    report = quality_report(data)
    return {"ok": True, "data": report.model_dump(mode="json")}


@router.post("/analysis")
async def analysis(request: AnalysisRequest, user: CurrentUser) -> dict[str, Any]:
    if len(request.candles) > MAX_BARS:
        raise ApiError("bad_request", f"At most {MAX_BARS} candles may be analysed in one call.")
    try:
        outcome = await orchestrator.analyze(request)
    except ValidationError as exc:
        # A caller-supplied candle, contract or account block that does not fit
        # the canonical models is the caller's mistake, not a server fault.
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first.get("loc", ()))
        raise ApiError(
            "bad_request",
            f"{where}: {first.get('msg', 'invalid value')}" if where else str(first.get("msg")),
            {"errors": exc.errors(include_url=False)[:5]},
        ) from exc
    return {"ok": True, "data": outcome.model_dump(mode="json")}


@router.post("/llm/tools/{engine_id}/execute")
def execute_tool(engine_id: str, arguments: dict[str, Any], user: CurrentUser) -> dict[str, Any]:
    result = catalog_tools.execute(engine_id, arguments)
    if not result.get("ok"):
        error = result.get("error", {})
        code = "not_found" if error.get("code") == "unknown_engine" else "bad_request"
        if error.get("code") in ("tool_not_allowed", "upstream_blocked"):
            code = "forbidden"
        raise ApiError(code, error.get("message", "Tool call failed."), error.get("details"))
    return {"ok": True, "data": result}


@router.get("/{engine_id}")
def describe(engine_id: str) -> dict[str, Any]:
    if engine_id not in ENGINE_REGISTRY:
        raise ApiError("not_found", f"Unknown engine: {engine_id}")
    metadata = ENGINE_REGISTRY.metadata(engine_id)
    return {"ok": True, "data": {"metadata": metadata.model_dump(), "tool": catalog_tools.describe(engine_id)}}


@router.post("/{engine_id}/run")
def run_engine(engine_id: str, body: EngineInput, user: CurrentUser) -> dict[str, Any]:
    if engine_id not in ENGINE_REGISTRY:
        raise ApiError("not_found", f"Unknown engine: {engine_id}")
    if len(body.data.candles) > MAX_BARS:
        raise ApiError("bad_request", f"At most {MAX_BARS} candles may be analysed in one call.")
    output = ENGINE_REGISTRY.run(
        engine_id,
        body.data,
        overrides=body.overrides,
        options=body.options,
        completed_only=body.completed_only,
    )
    return {"ok": True, "data": json.loads(output.model_dump_json())}
