"""Strategy intelligence API.

Mounted at ``/api/v1/strategies/*``. These routes are **read/analysis only**: they
run the unified orchestrator and report what it found. They never publish a signal
or create a card — that stays on ``/desk/*`` through the existing Trade Card
Engine, which is the single publication authority.

``GET /api/v1/strategies`` (the engine-backed playbook list in ``meta.py``) is left
untouched; this router adds the family/cycle views beside it.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.deps import DB, CurrentUser, OptionalUser
from app.engines.strategies.catalog import all_strategies, get_strategy
from app.engines.strategies.evidence import MarketSnapshot
from app.engines.strategies.families import (
    all_families,
    coverage,
    family_for_strategy,
    family_index,
    trade_families,
)
from app.engines.strategies.integration import (
    NotPublishable,
    candidate_summary,
    card_request,
    publication_gate,
)
from app.engines.strategies.orchestrator import DEFAULT_BUDGET_SECONDS, VERSION, run_cycle
from app.engines.strategies.regime import classify
from app.engines.strategies.reliability import from_signals, reliability_report
from app.models import Signal
from app.services import feed, market

router = APIRouter(prefix="/strategies", tags=["strategies"])


class CycleIn(BaseModel):
    symbol: str = Field(min_length=2, max_length=16)
    timeframe: str = Field(default="15m", max_length=4)
    families: list[str] | None = None
    bars: int = Field(default=300, ge=60, le=1000)
    #: Optional sizing inputs. Without them a proposal carries no lot size at all
    #: (``sizing: null``) rather than a size invented from a default balance.
    account: dict[str, Any] | None = None
    contract: dict[str, Any] | None = None
    #: Density dial. Omitted, the desk's balanced default (0.55) applies; raise it
    #: to 0.62 for fewer, stronger signals, or 0.68 for only the best of a scan.
    min_score: float | None = Field(default=None, ge=0.4, le=0.95)
    #: Low / medium / high risk, and scalper / intraday / swing.
    profile: str = Field(default="medium", max_length=12)
    style: str = Field(default="intraday", max_length=12)


def _asset_class(symbol: str) -> str:
    from app.services.engine import _asset_class as engine_asset_class

    return str(engine_asset_class(symbol))


def _snapshot_context(symbol: str, timeframe: str, count: int) -> dict[str, Any] | None:
    """Build the analysis context from the ONE market source (closed bars only)."""
    chart = feed.chart_bars(symbol.upper(), timeframe, count)
    if chart is None or not chart.get("candles"):
        return None
    spread = None
    try:
        quote = feed.quote(symbol.upper())
        if quote and quote.get("bid") is not None and quote.get("ask") is not None:
            spread = float(quote["ask"]) - float(quote["bid"])
    except Exception:  # a missing quote must not break the analysis
        spread = None
    return {
        "symbol": symbol.upper(),
        "timeframe": timeframe,
        "asset_class": _asset_class(symbol.upper()),
        "bars": chart["candles"],
        "spread": spread,
        "data_status": chart.get("data_status", "UNKNOWN"),
        "as_of_ms": chart.get("provider_ts"),
    }


@router.get("/families")
def families(include_context: bool = True) -> dict[str, Any]:
    """The 16 canonical strategy families (plus the macro context group)."""
    return {
        "ok": True,
        "data": {
            "count": len(trade_families()),
            "families": family_index() if include_context else [f.to_dict() for f in trade_families()],
        },
    }


@router.get("/coverage")
def catalog_coverage() -> dict[str, Any]:
    """Proof that the catalogue and the engine library have not drifted apart.

    Two independent facts are reported:

    * ``complete`` — every catalogued strategy belongs to exactly one family;
    * ``engine_contract`` — every strategy that claims to run names a **registered**
      engine, every detector engine has a directional adapter, and no adapter points
      at an engine that no longer exists.
    """
    from app.engines.strategies import contract as engine_contract

    return {"ok": True, "data": {**coverage(), "engine_contract": engine_contract.summary()}}


@router.get("/catalog")
def strategy_catalog(
    family: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> dict[str, Any]:
    """All catalogued strategies with their family, status and detector."""
    rows: list[dict[str, Any]] = []
    for definition in all_strategies():
        definition_family = family_for_strategy(definition.id)
        if family and (definition_family is None or definition_family.id != family):
            continue
        if status and definition.status != status:
            continue
        row = definition.to_dict()
        row["family_id"] = definition_family.id if definition_family else None
        row["family_name"] = definition_family.name if definition_family else None
        rows.append(row)
    return {"ok": True, "data": {"count": len(rows), "strategies": rows}}


@router.get("/reliability")
def reliability(
    db: DB,
    user: OptionalUser,
    scope: str = Query(default="mine", pattern="^(mine|all)$"),
) -> dict[str, Any]:
    """Observed performance per strategy and family, from graded signals.

    ``scope=mine`` uses the signed-in user's record; ``scope=all`` uses the
    anonymous public record (the desk keeps already-graded trades there). Only
    **closed** results are counted, and a group below the minimum sample states
    that plainly instead of advertising a win rate.
    """
    stmt = select(Signal)
    if scope == "mine":
        if user is None:
            return {
                "ok": False,
                "error": {"code": "unauthorized", "message": "Sign in to read your record."},
            }
        stmt = stmt.where(Signal.user_id == user.id)
    stmt = stmt.order_by(Signal.opened_at.desc()).limit(5000)

    records = from_signals(db.execute(stmt).scalars().all())
    report = reliability_report(records)
    report["scope"] = scope
    report["signals_loaded"] = len(records)
    return {"ok": True, "data": report}


@router.get("/profiles")
def profiles() -> dict[str, Any]:
    """The risk profiles and trading styles the cycle accepts."""
    from app.engines.strategies.profiles import catalogue

    return {"ok": True, "data": catalogue()}


class ScanIn(BaseModel):
    #: Pairs to sweep. Omitted, the desk's own instrument list and the four
    #: timeframes the chart offers are used (7 × 4 = 28 cycles, cached per bar).
    symbols: list[str] | None = None
    timeframes: list[str] | None = None
    min_score: float | None = Field(default=None, ge=0.4, le=0.95)
    profile: str = Field(default="medium", max_length=12)
    style: str = Field(default="intraday", max_length=12)
    #: How long this call may spend on pairs that are not warm yet. The rest are
    #: reported as pending and picked up first next time.
    budget_seconds: float = Field(default=6.0, ge=0.5, le=20.0)


@router.post("/scan")
def strategy_scan(body: ScanIn, db: DB, user: CurrentUser) -> dict[str, Any]:
    """Every symbol × timeframe, reduced to the trade the chart draws.

    Read-only and cache-first: a pair is re-analysed once per **closed bar**, so a
    page polling this every 20 s costs one feed read per pair per 45 s and a cycle
    only when a new bar appears. Never publishes a signal.
    """
    from app.engines.strategies.scan import scan

    known = list(market.SYMBOLS)
    symbols = [str(s).upper() for s in (body.symbols or known) if str(s).upper() in known]
    allowed = [str(t) for t in (body.timeframes or ("5m", "15m", "1h", "4h")) if str(t) in market.TIMEFRAMES]
    if not symbols or not allowed:
        return {
            "ok": False,
            "error": {"code": "bad_scan", "message": "no known symbol/timeframe in the request"},
        }
    return {
        "ok": True,
        "data": scan(
            symbols,
            allowed,
            min_score=body.min_score,
            profile=body.profile,
            style=body.style,
            budget_seconds=body.budget_seconds,
        ),
    }


@router.post("/cycle")
def strategy_cycle(body: CycleIn, db: DB, user: CurrentUser) -> dict[str, Any]:
    """Run the ONE unified cycle and report its findings (no publication)."""
    ctx = _snapshot_context(body.symbol, body.timeframe, body.bars)
    if ctx is None:
        return {
            "ok": True,
            "data": {
                "decision": "BLOCKED",
                "status": "FAILED",
                "reason": "no market data for this symbol/timeframe",
                "candidates": [],
                # Same shape as a real cycle: the client must not have to special-case
                # a feed outage to know that nothing may be published.
                "publication": {"publishable": False, "reasons": ["no market data"]},
            },
        }

    outcome = run_cycle(
        ctx,
        family_ids=body.families,
        budget_seconds=DEFAULT_BUDGET_SECONDS,
        account=body.account,
        contract=body.contract,
        family_reliability=_family_reliability(db, user),
        min_score=body.min_score,
        profile=body.profile,
        style=body.style,
    )
    payload = outcome.to_dict()
    payload["candidates"] = candidate_summary(outcome)
    payload["publication"] = {
        "publishable": not publication_gate(outcome),
        "reasons": publication_gate(outcome),
    }
    return {"ok": True, "data": payload}


@router.get("/cycle/{symbol}/{timeframe}")
def strategy_cycle_read(
    symbol: str,
    timeframe: str,
    db: DB,
    user: CurrentUser,
    bars: int = Query(default=300, ge=60, le=1000),
) -> dict[str, Any]:
    """Convenience GET for the same cycle (handy for the terminal and scripts)."""
    return strategy_cycle(CycleIn(symbol=symbol, timeframe=timeframe, bars=bars), db, user)


@router.post("/publish")
def strategy_publish(body: CycleIn, db: DB, user: CurrentUser) -> dict[str, Any]:
    """Turn a validated cycle into a card through the **existing** card engine.

    This is the only route from the strategy layer to a published signal, and it does
    not publish anything itself: it delegates to ``plans.create_card``, which owns the
    quotas, the news blackout, the one-card-per-candle rule and the signal lifecycle.
    If the cycle is not publishable, nothing is created.
    """
    from app.services import plans

    ctx = _snapshot_context(body.symbol, body.timeframe, body.bars)
    if ctx is None:
        return {
            "ok": False,
            "error": {
                "code": "no_market_data",
                "message": "no market data for this symbol/timeframe",
            },
        }

    # Exactly the same inputs as /cycle. Publishing used to run the cycle with
    # defaults, so the two routes could disagree about the same bar: /cycle would
    # report a setup whose score had cleared the caller's floor, and /publish would
    # refuse it because it had analysed under a different profile.
    outcome = run_cycle(
        ctx,
        family_ids=body.families,
        budget_seconds=DEFAULT_BUDGET_SECONDS,
        account=body.account,
        contract=body.contract,
        family_reliability=_family_reliability(db, user),
        min_score=body.min_score,
        profile=body.profile,
        style=body.style,
    )
    reasons = publication_gate(outcome)
    if reasons:
        return {
            "ok": False,
            "error": {
                "code": "not_publishable",
                "message": "the strategy cycle did not produce a publishable setup",
                "details": {"reasons": reasons, "decision": outcome.decision},
            },
        }

    try:
        request = card_request(outcome)
    except NotPublishable as exc:  # pragma: no cover - guarded by the gate above
        return {
            "ok": False,
            "error": {"code": "not_publishable", "message": str(exc), "details": {"reasons": exc.reasons}},
        }

    card, cached, usage = plans.create_card(
        db,
        user,
        symbol=request["symbol"],
        timeframe=request["timeframe"],
        source=request["source"],
        playbook=request["playbook"],
    )
    payload = plans.serialize_card(card, cached=cached)
    return {
        "ok": True,
        "data": {
            "card": payload,
            "usage": usage,
            "execution_id": outcome.execution_id,
            "strategy": candidate_summary(outcome, limit=1),
        },
    }


@router.get("/regime/{symbol}/{timeframe}")
def regime_read(symbol: str, timeframe: str, user: CurrentUser) -> dict[str, Any]:
    """Regime + volatility for one instrument, with family compatibility."""
    from app.engines.strategies.regime import compatibility_map

    ctx = _snapshot_context(symbol, timeframe, 300)
    if ctx is None:
        return {"ok": False, "error": {"code": "not_found", "message": "no market data"}}
    snapshot = MarketSnapshot.from_context(ctx)
    read = classify(snapshot)
    compat = compatibility_map(read)
    return {
        "ok": True,
        "data": {
            "snapshot": snapshot.to_dict(),
            "regime": read.to_evidence(snapshot.timeframe).to_dict(),
            "compatible_families": [k for k, v in compat.items() if v.compatible],
            "incompatible_families": {
                k: v.reason for k, v in compat.items() if not v.compatible
            },
        },
    }


@router.get("/{strategy_id}")
def strategy_detail(strategy_id: str, user: CurrentUser) -> dict[str, Any]:
    """One catalogued strategy with its family and live evaluation."""
    definition = get_strategy(strategy_id)
    if definition is None:
        return {
            "ok": False,
            "error": {"code": "not_found", "message": f"unknown strategy {strategy_id!r}"},
        }
    family = family_for_strategy(strategy_id)
    row = definition.to_dict()
    row["family_id"] = family.id if family else None
    row["family_name"] = family.name if family else None
    row["orchestrator_version"] = VERSION
    return {"ok": True, "data": row}


__all__ = ["CycleIn", "all_families", "router"]


def _family_reliability(db: Any, user: Any | None = None) -> dict[str, Any]:
    """Measured weight per family, from graded signals. Never raises.

    Families with fewer than the minimum sample come back at the neutral 0.5, so a
    two-trade "100% win rate" cannot outrank a long record.
    """
    try:
        from app.engines.strategies.reliability import conditional_weights, from_signals

        stmt = select(Signal)
        if user is not None:
            stmt = stmt.where(Signal.user_id == user.id)
        rows = db.execute(stmt.order_by(Signal.opened_at.desc()).limit(5000)).scalars().all()
        # Nested by family then regime, so a family's record in THIS regime ranks
        # it here without flattening everything into one number.
        return conditional_weights(from_signals(rows))
    except Exception:
        return {}


def _cached_snapshot_context(symbol: str, timeframe: str, count: int = 300) -> dict[str, Any] | None:
    """Build the analysis context **only from already-cached closed bars**.

    This never calls a provider. It exists so the 11-agent panel can be handed the
    unified strategy cycle by default without turning every panel request into a
    network fetch (and without making the test suite depend on a live feed). A cold
    cache simply returns ``None`` and the panel behaves exactly as before.
    """
    info = feed.FEED.get(symbol.upper())
    if info is None:
        return None
    entry = feed._candles.get((info.id, timeframe))
    if not entry or not entry.get("closed"):
        return None
    now_ms = int(feed.time.time() * 1000)
    try:
        data_status = feed._candle_status(info, entry, now_ms)
    except Exception:  # pragma: no cover - defensive
        data_status = entry.get("data_status") or "DELAYED"
    spread = None
    cached_quote = feed._quotes.get(info.id)
    if cached_quote and cached_quote.get("bid") is not None and cached_quote.get("ask") is not None:
        spread = float(cached_quote["ask"]) - float(cached_quote["bid"])
    return {
        "symbol": info.id,
        "timeframe": timeframe if timeframe in feed.INTERVALS else "15m",
        "asset_class": _asset_class(info.id),
        "bars": entry["closed"][-count:],
        "spread": spread,
        "data_status": data_status,
    }
