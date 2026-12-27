"""The six-agent market analysis panel.

Exactly six agents, in this order:

1. Technical   — every existing strategy engine, indicators, price action,
                 structure, ICT/SMC, multi-timeframe, agreement and conflict.
2. Fundamental — real economic calendar records and macro readings, asset-aware.
3. Sentiment   — real fear & greed plus volume/order-flow *proxies*, labelled.
4. News        — real RSS headlines and scheduled events, sourced and timed.
5. Risk        — deterministic validation of the plan (entry, SL, TP1, TP2, R:R,
                 spread, staleness, sizing). No LLM arithmetic.
6. Final       — one LLM call over the five reports, then a deterministic gate.

Nothing here fabricates data. An agent that cannot answer says so, and the final
decision reports which report was missing. The five decision types are fixed:

    BUY | SELL | BUY_LIMIT | SELL_LIMIT | NO_SETUP

``NO_TRADE`` from older records is read as ``NO_SETUP`` (see :func:`normalize_decision`),
so historical signals stay readable without a second decision system.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.config import settings as cfg
from app.services import calendar, desk_llm, engine, llm_consensus, market, sentiment
from app.services import positioning as positioning_feed

# --------------------------------------------------------------------------- types

StrategyStatus = Literal[
    "DETECTED",
    "CONFIRMED",
    "DEVELOPING",
    "INVALIDATED",
    "NO_SETUP",
    "NOT_APPLICABLE",
    "INSUFFICIENT_DATA",
]

StrategyDirection = Literal["BULLISH", "BEARISH", "NEUTRAL"]

Decision = Literal["BUY", "SELL", "BUY_LIMIT", "SELL_LIMIT", "NO_SETUP"]

DECISIONS: tuple[Decision, ...] = ("BUY", "SELL", "BUY_LIMIT", "SELL_LIMIT", "NO_SETUP")

#: Decisions that carry prices. A ``NO_SETUP`` never does.
PRICED_DECISIONS: frozenset[str] = frozenset({"BUY", "SELL", "BUY_LIMIT", "SELL_LIMIT"})


def normalize_decision(value: str | None) -> Decision:
    """Map a stored/legacy decision onto the five official ones.

    ``NO_TRADE`` was the old name for ``NO_SETUP``; historical rows still contain
    it, so it is translated on read instead of being migrated destructively.
    """
    text = (value or "").strip().upper().replace(" ", "_").replace("-", "_")
    if text in {"NO_TRADE", "NO_SETUP", "NOTRADE", "NONE", ""}:
        return "NO_SETUP"
    if text in DECISIONS:
        return text  # type: ignore[return-value]
    return "NO_SETUP"


class AgentStatus(BaseModel):
    agent: str
    name: str
    status: Literal["ok", "unavailable", "error"]
    direction: Literal["BULLISH", "BEARISH", "NEUTRAL"] = "NEUTRAL"
    confidence: float = 0.0
    summary: str = ""
    missing: list[str] = Field(default_factory=list)
    error: str | None = None
    elapsed_ms: float = 0.0


class StrategyReport(BaseModel):
    """One existing strategy, evaluated in its own terms."""

    id: str
    name: str
    category: str
    status: StrategyStatus
    direction: StrategyDirection
    timeframe: str
    entry_conditions: str
    confirmation_conditions: str
    invalidation_conditions: str
    evidence: list[str] = Field(default_factory=list)
    confidence: float = 0.0
    data_quality: Literal["live", "delayed", "stale", "unknown", "not_applicable"] = "unknown"
    note: str | None = None


class TechnicalReport(BaseModel):
    agent: AgentStatus
    symbol: str
    timeframe: str
    bias: StrategyDirection
    higher_timeframe_bias: StrategyDirection
    lower_timeframe_bias: StrategyDirection
    trend: str = ""
    momentum: str = ""
    volatility: str = ""
    structure: list[str] = Field(default_factory=list)
    levels: list[str] = Field(default_factory=list)
    liquidity: list[str] = Field(default_factory=list)
    ict: list[str] = Field(default_factory=list)
    smc: list[str] = Field(default_factory=list)
    indicators: list[str] = Field(default_factory=list)
    price_action: list[str] = Field(default_factory=list)
    strategies: list[StrategyReport] = Field(default_factory=list)
    agreement: dict[str, list[str]] = Field(default_factory=dict)
    conflicts: list[str] = Field(default_factory=list)
    entry_areas: list[float] = Field(default_factory=list)
    invalidation_levels: list[float] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)


class FundamentalReport(BaseModel):
    agent: AgentStatus
    bias: StrategyDirection
    macro_regime: str = ""
    drivers: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    expectations: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    upcoming: list[dict[str, Any]] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    as_of: str | None = None


class SentimentReport(BaseModel):
    agent: AgentStatus
    bias: StrategyDirection
    overall: str = ""
    institutional: str = ""
    retail: str = ""
    positioning: list[str] = Field(default_factory=list)
    flows: list[str] = Field(default_factory=list)
    crowded: list[str] = Field(default_factory=list)
    contrarian: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    as_of: str | None = None


class NewsReport(BaseModel):
    agent: AgentStatus
    bias: StrategyDirection
    summary: str = ""
    events: list[dict[str, Any]] = Field(default_factory=list)
    bullish: list[str] = Field(default_factory=list)
    bearish: list[str] = Field(default_factory=list)
    impact: str = ""
    sources: list[str] = Field(default_factory=list)
    as_of: str | None = None


class RiskReport(BaseModel):
    agent: AgentStatus
    status: Literal["APPROVED", "REJECTED", "CONDITIONAL", "NOT_EVALUATED"] = "NOT_EVALUATED"
    side: Literal["BUY", "SELL"] | None = None
    entry: float | None = None
    # MARKET takes it here; LIMIT is a pending level the model proposed and the desk
    # then validated. ``entry_validation`` carries why a proposal was refused.
    entry_type: str = "NONE"
    entry_source: str = "none"
    entry_validation: list[str] = Field(default_factory=list)
    stop: float | None = None
    tp1: float | None = None
    tp2: float | None = None
    tp3: float | None = None
    tp4: float | None = None
    tp5: float | None = None
    rr_tp1: float | None = None
    rr_tp2: float | None = None
    rr_tp3: float | None = None
    rr_tp4: float | None = None
    rr_tp5: float | None = None
    entry_check: str = ""
    stop_check: str = ""
    tp1_check: str = ""
    tp2_check: str = ""
    tp3_check: str = ""
    tp4_check: str = ""
    tp5_check: str = ""
    spread: float | None = None
    spread_check: str = ""
    volatility_check: str = ""
    event_risk: str = ""
    sizing: dict[str, Any] | None = None
    rejection_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)


class FinalReport(BaseModel):
    agent: AgentStatus
    decision: Decision
    direction: StrategyDirection
    symbol: str
    asset: str = ""
    timeframe: str = ""
    entry: float | None = None
    # MARKET takes it here; LIMIT is a pending level the model proposed and the desk
    # then validated. ``entry_validation`` carries why a proposal was refused.
    entry_type: str = "NONE"
    entry_source: str = "none"
    entry_validation: list[str] = Field(default_factory=list)
    stop: float | None = None
    tp1: float | None = None
    tp2: float | None = None
    tp3: float | None = None
    tp4: float | None = None
    tp5: float | None = None
    rr_tp1: float | None = None
    rr_tp2: float | None = None
    rr_tp3: float | None = None
    rr_tp4: float | None = None
    rr_tp5: float | None = None
    confidence: float = 0.0
    setup_type: str = ""
    supporting_strategies: list[str] = Field(default_factory=list)
    conflicting_strategies: list[str] = Field(default_factory=list)
    technical_summary: str = ""
    fundamental_summary: str = ""
    sentiment_summary: str = ""
    news_summary: str = ""
    risk_summary: str = ""
    evidence: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    invalidation: list[str] = Field(default_factory=list)
    no_setup_reason: str | None = None
    awaiting: list[str] = Field(default_factory=list)
    missing_agents: list[str] = Field(default_factory=list)
    created_at: str = ""
    market_data_at: str | None = None
    expires_at: str | None = None
    validation: dict[str, Any] = Field(default_factory=dict)
    models_used: list[str] = Field(default_factory=list)


class SixAgentOutcome(BaseModel):
    symbol: str
    timeframe: str
    status: Literal["completed", "partial", "unavailable"]
    technical: TechnicalReport
    fundamental: FundamentalReport
    sentiment: SentimentReport
    news: NewsReport
    risk: RiskReport
    final: FinalReport
    notes: list[str] = Field(default_factory=list)


# --------------------------------------------------------------- strategy specs

#: Per-engine presentation. Entry/confirmation/invalidation text describes what
#: that engine actually computes (see app/engines/analyzers/*), not an invention.
STRATEGY_SPECS: dict[str, dict[str, Any]] = {
    "bbma.setups": {
        "category": "Trend Following",
        "entry": "Bollinger extreme, then a re-entry inside the bands with the MA stack aligned",
        "confirmation": "Re-entry/CSA event with momentum above the BBMA ATR filter",
        "invalidation": "Close back beyond the extreme that produced the setup",
        "bias_path": ("trend", "state"),
    },
    "ichimoku.cloud": {
        "category": "Trend Following",
        "entry": "Price on one side of the Kumo with Tenkan/Kijun cross in that direction",
        "confirmation": "Five-part agreement (cloud, cross, Chikou, twist, thickness)",
        "invalidation": "Close through the Kijun or back inside the cloud",
        "bias_path": ("cloud", "position"),
    },
    "structure.market_structure": {
        "category": "Price Action",
        "entry": "External structure makes HH/HL (bullish) or LH/LL (bearish)",
        "confirmation": "Close-validated BOS/CHoCH in the same direction",
        "invalidation": "Opposite structural break (CHoCH) on a closing basis",
        "bias_path": ("external", "trend"),
    },
    "smc.zones": {
        "category": "SMC",
        "entry": "Price returns to a displacement-validated order block / supply-demand zone",
        "confirmation": "Zone still valid and untapped, with reaction inside it",
        "invalidation": "Zone traded through, or invalidated by displacement beyond it",
        "bias_path": None,
    },
    "ict.liquidity": {
        "category": "ICT",
        "entry": "Liquidity sweep of BSL/SSL followed by displacement back into the range",
        "confirmation": "Sweep plus FVG left by the displacement candle",
        "invalidation": "Acceptance beyond the swept level (no rejection)",
        "bias_path": None,
    },
    "levels.support_resistance": {
        "category": "Support and Resistance",
        "entry": "Price reacting at a clustered pivot zone with multiple reactions",
        "confirmation": "Rejection candle at the zone edge, zone not yet broken",
        "invalidation": "Close beyond the zone with follow-through",
        "bias_path": None,
    },
    "levels.pivots": {
        "category": "Support and Resistance",
        "entry": "Price testing a classic/Camarilla pivot or a Fibonacci OTE band",
        "confirmation": "Reaction at the level in the direction of the higher timeframe",
        "invalidation": "Level traded through on a closing basis",
        "bias_path": None,
    },
    "snr.confluence": {
        "category": "Support and Resistance",
        "entry": "Several independent level sources cluster at one price",
        "confirmation": "Reaction at the confluence zone",
        "invalidation": "Zone fails and price accepts beyond it",
        "bias_path": None,
    },
    "mtf.multi_timeframe": {
        "category": "Trend Following",
        "entry": "Higher timeframe direction with a lower timeframe entry trigger",
        "confirmation": "Confluence across the requested timeframes",
        "invalidation": "Higher timeframe flips against the setup",
        "bias_path": ("confluence", "verdict"),
    },
    "price_action.patterns": {
        "category": "Price Action",
        "entry": "Candle pattern (engulfing, pin, inside/outside bar) or breakout/retest",
        "confirmation": "Pattern flagged confirmed by the next candle",
        "invalidation": "Pattern low/high taken out before confirmation",
        "bias_path": ("momentum_shift", "state"),
    },
    "patterns.harmonic": {
        "category": "Price Action",
        "entry": "Completed harmonic pattern with price inside the PRZ",
        "confirmation": "Reaction at the PRZ in the pattern direction",
        "invalidation": "Price beyond X (the pattern's own invalidation)",
        "bias_path": ("state",),
    },
    "wyckoff.phase": {
        "category": "Trend Reversal",
        "entry": "Spring (accumulation) or upthrust (distribution) inside a verified range",
        "confirmation": "Sign of strength/weakness after the event",
        "invalidation": "Range boundary broken against the event",
        "bias_path": ("bias",),
    },
    "regime.market_regime": {
        "category": "Indicator-Based",
        "entry": "Not a trade trigger: classifies trend/range and volatility",
        "confirmation": "ADX/DI plus ATR percentile agreement",
        "invalidation": "Regime change",
        "bias_path": ("trend", "direction"),
    },
    "technical.trend": {
        "category": "Indicator-Based",
        "entry": "ADX/DI direction with PSAR and Ichimoku agreement",
        "confirmation": "Indicators agreeing in the same direction",
        "invalidation": "DI cross or PSAR flip",
        "bias_path": None,
    },
    "technical.momentum": {
        "category": "Momentum",
        "entry": "RSI/MACD/Stochastic/CCI/W%R/ROC pointing the same way",
        "confirmation": "Momentum agreement without an exhausted extreme",
        "invalidation": "Momentum flip through the midpoint",
        "bias_path": None,
    },
    "technical.moving_averages": {
        "category": "Trend Following",
        "entry": "EMA/SMA stack aligned with price on the correct side",
        "confirmation": "Stack order (fast>slow>trend) plus VWMA agreement",
        "invalidation": "Stack order broken by a close",
        "bias_path": None,
    },
    "technical.volatility": {
        "category": "Indicator-Based",
        "entry": "Not a trade trigger: sizes stops and flags expansion/compression",
        "confirmation": "ATR percentile and Bollinger width",
        "invalidation": "Volatility regime change",
        "bias_path": None,
    },
    "technical.volume": {
        "category": "Indicator-Based",
        "entry": "Volume expansion in the direction of the move",
        "confirmation": "Relative volume above the expansion multiple",
        "invalidation": "Volume divergence against the move",
        "bias_path": None,
        "requires_volume": True,
    },
    "orderflow.pressure": {
        "category": "Indicator-Based",
        "entry": "Delta/CVD proxy imbalance in the trade direction",
        "confirmation": "Absorption or effort-vs-result agreement",
        "invalidation": "Delta divergence against the move",
        "bias_path": None,
        "requires_volume": True,
    },
    "volume.profile": {
        "category": "Indicator-Based",
        "entry": "Price at the value-area edge or a high-volume node",
        "confirmation": "Acceptance above/below the POC",
        "invalidation": "Rejection back through the POC",
        "bias_path": None,
        "requires_volume": True,
    },
    "correlation.cross_asset": {
        "category": "Indicator-Based",
        "entry": "Not a trade trigger: measures cross-asset correlation",
        "confirmation": "Rolling correlation strength and stability",
        "invalidation": "Correlation breakdown",
        "bias_path": None,
        "requires_reference": True,
    },
    "risk.plan_validation": {
        "category": "Risk",
        "entry": "Validates an existing plan (never generates one)",
        "confirmation": "Entry/SL/TP ordering plus R:R floors",
        "invalidation": "Any hard risk gate failing",
        "bias_path": None,
        "validator": True,
    },
}

_VOLUME_ENGINES = tuple(k for k, v in STRATEGY_SPECS.items() if v.get("requires_volume"))
_VALIDATOR_ENGINES = tuple(k for k, v in STRATEGY_SPECS.items() if v.get("validator"))
_BULLISH = {"bullish", "bullish_bias", "up", "long", "above_cloud", "markup", "accumulation", "bullish_confluence"}
_BEARISH = {"bearish", "bearish_bias", "down", "short", "below_cloud", "markdown", "distribution", "bearish_confluence"}


def _dig(obj: Any, path: tuple[str, ...] | None) -> Any:
    for key in path or ():
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def _direction_from(value: Any) -> StrategyDirection:
    if not isinstance(value, str):
        return "NEUTRAL"
    text = value.strip().lower()
    if text in _BULLISH or text.startswith("bullish"):
        return "BULLISH"
    if text in _BEARISH or text.startswith("bearish"):
        return "BEARISH"
    return "NEUTRAL"


def _confirmation(engine_id: str, results: dict[str, Any]) -> bool:
    """Whether the engine itself reports a confirmed (not merely detected) event."""
    if engine_id == "price_action.patterns":
        events = results.get("events") or []
        return any(bool(event.get("confirmed")) for event in events if isinstance(event, dict))
    if engine_id == "structure.market_structure":
        breaks = _dig(results, ("external", "breaks")) or _dig(results, ("external", "events")) or []
        return bool(breaks)
    if engine_id == "bbma.setups":
        return bool(results.get("re_entries")) or bool(_dig(results, ("msb", "levels")))
    if engine_id == "wyckoff.phase":
        return bool(results.get("last_event"))
    if engine_id == "smc.zones":
        zones = (results.get("demand_zones") or []) + (results.get("supply_zones") or [])
        return any(isinstance(z, dict) and z.get("status", "valid") == "valid" for z in zones)
    return False


def _invalidated(engine_id: str, results: dict[str, Any]) -> bool:
    if engine_id == "wyckoff.phase":
        invalidation = results.get("invalidation")
        if isinstance(invalidation, dict) and invalidation.get("hit") is True:
            return True
    if engine_id == "price_action.patterns":
        events = results.get("events") or []
        return any(
            isinstance(event, dict) and event.get("pattern") == "false_breakout" for event in events
        )
    if engine_id == "smc.zones":
        zones = (results.get("demand_zones") or []) + (results.get("supply_zones") or [])
        return bool(zones) and not any(
            isinstance(z, dict) and z.get("status", "valid") == "valid" for z in zones
        )
    return False


# ----------------------------------------------------------- technical analyst


def _strategy_reports(
    ctx: dict[str, Any], *, has_volume: bool, timeframe: str
) -> tuple[list[StrategyReport], dict[str, list[str]], list[str], dict[str, Any]]:
    """Run every registered strategy over the same bars and classify it."""
    from app.engines.bootstrap import ENGINE_REGISTRY

    catalog = {meta.id: meta for meta in ENGINE_REGISTRY.catalog()}
    reports: list[StrategyReport] = []
    outputs: dict[str, Any] = {}
    agreement: dict[str, list[str]] = {"BUY": [], "SELL": [], "NEUTRAL": [], "NOT_APPLICABLE": []}
    conflicts: list[str] = []

    for engine_id, spec in STRATEGY_SPECS.items():
        meta = catalog.get(engine_id)
        base = StrategyReport(
            id=engine_id,
            name=(meta.name if meta else engine_id),
            category=str(spec["category"]),
            status="NO_SETUP",
            direction="NEUTRAL",
            timeframe=timeframe,
            entry_conditions=str(spec["entry"]),
            confirmation_conditions=str(spec["confirmation"]),
            invalidation_conditions=str(spec["invalidation"]),
            data_quality="live" if ctx.get("bars") else "unknown",
        )
        if spec.get("requires_volume") and not has_volume:
            base.status = "NOT_APPLICABLE"
            base.data_quality = "not_applicable"
            base.note = "The feed carries no volume for this instrument, so this strategy cannot be judged."
            agreement["NOT_APPLICABLE"].append(base.name)
            reports.append(base)
            continue
        if spec.get("validator"):
            base.status = "NOT_APPLICABLE"
            base.note = "A validator: it judges a plan, it does not produce a setup."
            agreement["NOT_APPLICABLE"].append(base.name)
            reports.append(base)
            continue
        if len(ctx.get("bars") or []) < 60:
            base.status = "INSUFFICIENT_DATA"
            base.note = "Not enough closed bars on this timeframe."
            reports.append(base)
            continue
        try:
            output = engine.run_strategy_output(engine_id, ctx)
        except Exception as exc:  # reported, not hidden
            base.status = "INSUFFICIENT_DATA"
            base.note = f"{type(exc).__name__}: {exc}"[:160]
            reports.append(base)
            continue

        outputs[engine_id] = output
        base.evidence = [item.statement for item in output.evidence[:3]]
        bias_path = spec.get("bias_path")
        direction = _direction_from(_dig(output.results, bias_path) if bias_path else None)
        if direction == "NEUTRAL":
            direction = _direction_from(_dig(output.results, ("results", "bias")))
        if output.status != "success":
            base.status = "INSUFFICIENT_DATA"
            reason = output.error.message if output.error else "engine did not complete"
            base.note = reason or str(output.status)
            base.data_quality = "unknown"
        elif _invalidated(engine_id, output.results):
            base.status = "INVALIDATED"
            base.direction = direction
            base.confidence = 0.35
        elif direction == "NEUTRAL":
            base.status = "NO_SETUP"
        elif _confirmation(engine_id, output.results):
            base.status = "CONFIRMED"
            base.direction = direction
            base.confidence = 0.75
        else:
            base.status = "DETECTED"
            base.direction = direction
            base.confidence = 0.6
        if base.status in {"DETECTED", "CONFIRMED"}:
            agreement["BUY" if direction == "BULLISH" else "SELL"].append(base.name)
        else:
            agreement["NEUTRAL"].append(base.name)
        reports.append(base)

    buys = agreement["BUY"]
    sells = agreement["SELL"]
    if buys and sells:
        conflicts.append(
            f"{len(buys)} strategies read bullish ({', '.join(buys[:4])}) while {len(sells)} read bearish "
            f"({', '.join(sells[:4])})."
        )
    return reports, agreement, conflicts, outputs


# ------------------------------------------------------------ data plumbing


def _bars(symbol: str, timeframe: str, count: int = 300) -> list[dict[str, Any]]:
    return market.candles(symbol, timeframe, count)


def _ema(values: list[float], period: int) -> float | None:
    if len(values) < period:
        return None
    k = 2.0 / (period + 1.0)
    value = sum(values[:period]) / period
    for price in values[period:]:
        value = price * k + value * (1 - k)
    return value


def _timeframe_bias(symbol: str, timeframe: str) -> StrategyDirection:
    """Direction of one timeframe from its own EMAs — no borrowing from another."""
    bars = _bars(symbol, timeframe, 200)
    closes = [float(bar["c"]) for bar in bars]
    fast = _ema(closes, 20)
    slow = _ema(closes, 50)
    if fast is None or slow is None:
        return "NEUTRAL"
    return "BULLISH" if fast > slow else "BEARISH" if fast < slow else "NEUTRAL"


_HIGHER = {"1m": "15m", "5m": "30m", "15m": "1h", "30m": "4h", "1h": "4h", "4h": "1d", "1d": "1w", "1w": "1w"}
_LOWER = {"1m": "1m", "5m": "1m", "15m": "5m", "30m": "15m", "1h": "15m", "4h": "1h", "1d": "4h", "1w": "1d"}


def _bucket_outputs(outputs: dict[str, Any]) -> dict[str, list[str]]:
    """Split the engines' own evidence sentences into readable sections."""
    buckets: dict[str, list[str]] = {
        "indicators": [],
        "price_action": [],
        "structure": [],
        "ict": [],
        "smc": [],
        "levels": [],
        "liquidity": [],
    }
    for engine_id in sorted(outputs):
        output = outputs[engine_id]
        for item in list(getattr(output, "evidence", []))[:2]:
            statement = str(getattr(item, "statement", "")).strip()
            if not statement:
                continue
            if engine_id.startswith("technical.") or engine_id.startswith("regime"):
                buckets["indicators"].append(statement)
            elif engine_id.startswith(("price_action", "patterns")):
                buckets["price_action"].append(statement)
            elif engine_id.startswith("structure"):
                buckets["structure"].append(statement)
            elif engine_id.startswith("ict."):
                buckets["ict"].append(statement)
                if "liquidity" in statement.lower() or "sweep" in statement.lower():
                    buckets["liquidity"].append(statement)
            elif engine_id.startswith("smc"):
                buckets["smc"].append(statement)
            elif engine_id.startswith(("levels.", "snr.")):
                buckets["levels"].append(statement)
            else:
                buckets["indicators"].append(statement)
    return buckets


def technical_agent(
    symbol: str,
    timeframe: str,
    bars: list[dict[str, Any]] | None = None,
    chart_read: dict[str, Any] | None = None,
) -> tuple[TechnicalReport, Any]:
    """Run every existing strategy plus the indicator/structure/ICT/SMC reads.

    ``bars`` lets the Chart Analyzer feed a series transcribed from a screenshot
    instead of the live feed. The report then says so in ``missing`` so nobody
    mistakes a picture-read series for provider data.
    """
    started = time.perf_counter()
    from_image = bars is not None
    if bars is None:
        bars = _bars(symbol, timeframe, 300)
    ctx = {"symbol": symbol, "timeframe": timeframe, "bars": bars}
    has_volume = engine.bars_have_volume(ctx)
    reports, agreement, conflicts, outputs = _strategy_reports(ctx, has_volume=has_volume, timeframe=timeframe)
    # The engines already ran once; their own statements are reused rather than
    # re-running 18 of them just to build the readable sections.
    buckets = _bucket_outputs(outputs)

    def note(engine_id: str, path: tuple[str, ...]) -> str:
        output = outputs.get(engine_id)
        value = _dig(output.results, path) if output is not None else None
        return str(value) if value is not None else ""

    higher = _timeframe_bias(symbol, _HIGHER.get(timeframe, timeframe))
    lower = _timeframe_bias(symbol, _LOWER.get(timeframe, timeframe))
    buys = len(agreement["BUY"])
    sells = len(agreement["SELL"])
    bias: StrategyDirection = "BULLISH" if buys > sells else "BEARISH" if sells > buys else "NEUTRAL"

    supporting = [r.name for r in reports if r.status == "CONFIRMED" and r.direction == bias]
    contradictions = list(conflicts)
    if higher != "NEUTRAL" and bias != "NEUTRAL" and higher != bias:
        higher_tf = _HIGHER.get(timeframe, timeframe)
        contradictions.append(f"The {higher_tf} bias ({higher}) is against the {timeframe} read ({bias}).")

    # ── screenshot evidence (Chart Analyzer) ─────────────────────────────
    # What the vision model saw on the uploaded picture — structure notes,
    # visible patterns, zones, key levels and indicator states — joins the
    # measured read here so the technical report (and the final agent that
    # reads it) has both the series and the picture in front of it.
    picture_structure: list[str] = []
    picture_indicators: list[str] = []
    picture_levels: list[str] = []
    picture_zones: list[str] = []
    if isinstance(chart_read, dict):
        structure_text = str(chart_read.get("structure") or "").strip()
        if structure_text:
            picture_structure.append(f"picture: {structure_text[:160]}")
        for pattern in (chart_read.get("patterns") or [])[:4]:
            text = str(pattern).strip()
            if text and f"picture pattern: {text}" not in picture_structure:
                picture_structure.append(f"picture pattern: {text[:80]}")
        candle_notes = str(chart_read.get("candle_notes") or "").strip()
        if candle_notes:
            picture_structure.append(f"picture candles: {candle_notes[:120]}")
        reads = chart_read.get("indicator_reads") or {}
        if isinstance(reads, dict):
            for name, state in list(reads.items())[:6]:
                picture_indicators.append(f"picture {name}: {str(state)[:60]}")
        for name in (chart_read.get("indicators") or [])[:4]:
            text = str(name).strip()
            if text and not any(text.lower() in item.lower() for item in picture_indicators):
                picture_indicators.append(f"picture indicator: {text[:60]}")
        for level in (chart_read.get("key_levels") or [])[:5]:
            if isinstance(level, (int, float)):
                picture_levels.append(f"picture level: {level}")
        for zone in (chart_read.get("zones") or [])[:5]:
            if isinstance(zone, dict) and zone.get("low") is not None and zone.get("high") is not None:
                label = str(zone.get("type") or "zone").upper()
                side = str(zone.get("direction") or "").strip().lower()
                side_prefix = f"{side} " if side else ""
                picture_zones.append(
                    f"picture {label} {side_prefix}{zone.get('low')}-{zone.get('high')}"
                )
        picture_bias = str(chart_read.get("bias") or "").strip().lower()
        picture_side = (
            "BULLISH" if picture_bias == "bullish" else "BEARISH" if picture_bias == "bearish" else ""
        )
        if picture_side and bias != "NEUTRAL" and picture_side != bias:
            contradictions.append(
                f"The screenshot read is {picture_bias} while the transcribed series read {bias.lower()}."
            )

    card = engine.analyze(
        symbol=symbol,
        timeframe=timeframe,
        playbook="auto",
        risk="Medium",
        mode="Intraday",
        candle_ts=int(bars[-1]["t"]) if bars else market.now_ms(),
        bars=bars if from_image else None,
    )

    missing: list[str] = []
    if from_image:
        missing.append("The series was transcribed from the uploaded screenshot, not read from a provider.")
    failed = [report for report in reports if report.status == "INSUFFICIENT_DATA"]
    if failed:
        missing.append(f"{len(failed)} strategy engine(s) could not answer on this history: "
                       f"{', '.join(report.name for report in failed[:4])}")
    if not has_volume:
        missing.append("No volume in this feed: volume-based strategies are marked NOT_APPLICABLE.")

    agent = AgentStatus(
        agent="technical",
        name="Technical Analyst",
        status="ok" if outputs else "unavailable",
        direction=bias,
        confidence=round(min(0.95, 0.4 + 0.05 * (buys + sells) + (0.1 if supporting else 0.0)), 2),
        summary=(
            f"{buys} strategy read(s) bullish, {sells} bearish, {len(agreement['NOT_APPLICABLE'])} not applicable. "
            f"Higher timeframe {higher.lower() or 'unknown'}, lower timeframe {lower.lower() or 'unknown'}."
        ),
        missing=missing,
        elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    report = TechnicalReport(
        agent=agent,
        symbol=symbol,
        timeframe=timeframe,
        bias=bias,
        higher_timeframe_bias=higher,
        lower_timeframe_bias=lower,
        trend=note("technical.trend", ("adx", "strength")) or "unknown",
        momentum=note("technical.momentum", ("rsi", "state")) or note("technical.momentum", ("summary",)) or "unknown",
        volatility=note("regime.market_regime", ("volatility", "regime")) or "unknown",
        structure=[*picture_structure, *buckets["structure"]][:6],
        levels=[*picture_levels, *buckets["levels"]][:6],
        liquidity=buckets["liquidity"][:3],
        ict=[*picture_zones, *buckets["ict"]][:5],
        smc=buckets["smc"][:4],
        indicators=[*picture_indicators, *buckets["indicators"]][:7],
        price_action=buckets["price_action"][:4],
        strategies=reports,
        agreement=agreement,
        conflicts=conflicts,
        entry_areas=[card.entry] if card and not card.refused else [],
        invalidation_levels=[card.stop] if card and not card.refused else [],
        evidence=[
            f"- {output.engine_id}: {item.statement}"
            for engine_id, output in list(outputs.items())[:12]
            for item in list(getattr(output, "evidence", []))[:1]
        ],
        contradictions=contradictions,
    )
    return report, card


# ---------------------------------------------------------- fundamental agent

#: Which economies matter for a symbol, from its own currency legs.
ASSET_ECONOMIES: dict[str, tuple[str, ...]] = {
    "XAUUSD": ("US", "EU"),
    "XAGUSD": ("US", "EU"),
    "EURUSD": ("EU", "US"),
    "GBPUSD": ("GB", "US"),
    "USDJPY": ("US", "JP"),
    "NAS100": ("US",),
    "SPX500": ("US",),
    "US30": ("US",),
    "USO": ("US",),
    "BTCUSDT": ("US",),
    "ETHUSDT": ("US",),
}

#: Narrow, documented interpretation rules. Each one is a convention, not a
#: measurement, so the report labels the resulting bias as an interpretation.
_HAWKISH_KEYWORDS = (
    "cpi", "inflation", "nonfarm", "non-farm", "payroll", "employment", "gdp", "pmi", "retail sales", "ppi",
)
_DOVISH_KEYWORDS = ("unemployment rate", "jobless", "claims")


def _num(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(str(value).replace("%", "").replace(",", "").replace("K", "000").strip())
    except (TypeError, ValueError):
        return None


def _released_events(symbol: str, days: int = 5) -> list[dict[str, Any]]:
    economies = ASSET_ECONOMIES.get(symbol.upper(), ("US",))
    week = calendar.week()
    now = market.now_ms()
    horizon = now - days * 24 * 3600_000
    rows: list[dict[str, Any]] = []
    for event in week.get("events") or []:
        if event.get("country") not in economies:
            continue
        if event.get("impact") != "High":
            continue
        released = int(event.get("ts") or 0)
        if released > now or released < horizon:
            continue
        rows.append(event)
    rows.sort(key=lambda item: int(item.get("ts") or 0), reverse=True)
    return rows


def _usd_hawkish(event: dict[str, Any]) -> int:
    """+1 when a release came in stronger than forecast, -1 weaker, 0 unknown."""
    title = str(event.get("title") or "").lower()
    actual, forecast = _num(event.get("actual")), _num(event.get("forecast"))
    if actual is None or forecast is None or actual == forecast:
        return 0
    stronger = actual > forecast
    if any(word in title for word in _DOVISH_KEYWORDS):
        stronger = not stronger  # a higher unemployment rate is a weaker economy
    if any(word in title for word in _HAWKISH_KEYWORDS):
        return 1 if stronger else -1
    return 0


def fundamental_agent(symbol: str) -> FundamentalReport:
    """Macro read from real calendar records, with the interpretation labelled."""
    started = time.perf_counter()
    macro = desk_llm.macro_context(symbol)
    released = _released_events(symbol)
    sources = ["TradingView economic calendar (events, actual/forecast/previous)"]
    missing: list[str] = []

    evidence: list[str] = []
    score = 0
    for event in released[:8]:
        actual, forecast, previous = event.get("actual"), event.get("forecast"), event.get("previous")
        if actual is None:
            continue
        evidence.append(
            f"{event.get('country')} {event.get('title')}: actual {actual}"
            + (f" vs forecast {forecast}" if forecast is not None else "")
            + (f" (previous {previous})" if previous is not None else "")
        )
        score += _usd_hawkish(event)

    upcoming = [
        {
            "title": event.get("title"),
            "country": event.get("country"),
            "in_minutes": int((int(event["ts"]) - market.now_ms()) / 60_000),
            "forecast": event.get("forecast"),
            "previous": event.get("previous"),
        }
        for event in sorted(
            (
                e
                for e in (calendar.week().get("events") or [])
                if int(e.get("ts") or 0) > market.now_ms() and e.get("impact") == "High"
            ),
            key=lambda item: int(item["ts"]),
        )[:4]
    ]

    # USD strength interpretation, mapped onto the symbol's own legs.
    upper = symbol.upper()
    bias: StrategyDirection = "NEUTRAL"
    if score > 0:
        bias = "BEARISH" if upper in {"XAUUSD", "XAGUSD", "EURUSD", "GBPUSD"} else "BULLISH"
    elif score < 0:
        bias = "BULLISH" if upper in {"XAUUSD", "XAGUSD", "EURUSD", "GBPUSD"} else "BEARISH"

    if not released:
        missing.append("No released high-impact event for this asset's economies in the last 5 days.")
    missing.append("COT positioning, real yields and ETF flow feeds are not configured on this desk.")
    if upper in {"XAUUSD", "XAGUSD"}:
        missing.append("Central-bank gold demand and ETF holdings are not available from a configured source.")

    regime = (macro.get("regime") or {}).get("label") or "unknown"
    drivers = [
        f"Macro regime (EMA spread): {regime}",
        f"Volatility state: {(macro.get('volatility') or {}).get('state') or 'unknown'}",
        f"{len(upcoming)} high-impact release(s) scheduled inside the next week",
    ]
    agent = AgentStatus(
        agent="fundamental",
        name="Fundamental Analyst",
        status="ok" if calendar.week().get("events") else "unavailable",
        direction=bias,
        confidence=round(min(0.55, 0.2 + 0.1 * abs(score)), 2),
        summary=(
            f"{len(evidence)} released high-impact record(s) for {', '.join(ASSET_ECONOMIES.get(upper, ('US',)))}; "
            f"macro regime {regime}. Interpretation only — not a measurement."
        ),
        missing=missing,
        elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return FundamentalReport(
        agent=agent,
        bias=bias,
        macro_regime=regime,
        drivers=drivers,
        evidence=evidence[:8],
        contradictions=(
            ["A single release can reverse the interpretation; surprises are not trends."] if evidence else []
        ),
        expectations=[f"{item['title']} ({item['country']}) in {item['in_minutes']} min" for item in upcoming],
        risks=["Event risk: high-impact releases can invalidate a technical setup within minutes."] if upcoming else [],
        upcoming=upcoming,
        sources=sources,
        as_of=datetime.fromtimestamp(market.now_ms() / 1000, tz=UTC).isoformat(),
    )


# ------------------------------------------------------------ sentiment agent


def sentiment_agent(symbol: str) -> SentimentReport:
    """Fear & greed plus volume proxies. Every proxy is labelled as one."""
    started = time.perf_counter()
    feel = sentiment.snapshot(symbol)
    fng = feel.get("fear_greed") or {}
    vol = feel.get("volatility") or {}
    regime = feel.get("regime") or {}

    evidence: list[str] = []
    positioning: list[str] = []
    missing: list[str] = []
    if fng.get("available"):
        evidence.append(
            f"Crypto Fear & Greed {fng.get('value')} ({fng.get('label')}) — crypto-market wide, "
            "not evidence about gold, FX or indices."
        )
    else:
        missing.append("Fear & Greed feed unavailable.")
    if vol.get("atr_pct") is not None:
        atr_pct = float(vol.get("atr_pct") or 0.0)
        state = vol.get("state") or "state unknown"
        evidence.append(f"ATR {atr_pct:.3f}% of price ({state}): volatility, not positioning.")
    if regime.get("state"):
        evidence.append(f"Trend regime {regime['state']} — price behaviour, not investor sentiment.")

    # Derivatives positioning is measured where the venue publishes it. Everything
    # that is not measured is named as missing, never filled with a proxy.
    derivatives = positioning_feed.funding(symbol)
    if derivatives.get("available"):
        evidence.append(positioning_feed.describe(derivatives))
        positioning.append(positioning_feed.describe(derivatives))
        if isinstance(derivatives.get("funding_rate_pct"), (int, float)):
            rate = float(derivatives["funding_rate_pct"])
            if abs(rate) >= 0.05:
                evidence.append(
                    f"Funding at {rate:+.4f}% per 8h is stretched: crowded positioning carries "
                    "liquidation risk, and the direction it implies is not measured here."
                )
    missing.append("COT / futures positioning (commercials, asset managers, leveraged funds) is not configured.")
    missing.append("ETF flows and liquidation prints are not configured.")
    if not derivatives.get("available"):
        missing.append(str(derivatives.get("reason") or "derivatives positioning unavailable.").replace(
            " (spot FX, metals and indices do not publish funding)", ""
        ) + "." if derivatives.get("reason") else "Derivatives positioning unavailable.")

    bars = _bars(symbol, "1h", 200)
    has_volume = any(float(bar.get("v") or 0) for bar in bars)
    if has_volume:
        evidence.append("Volume proxies available; order-flow readings are OHLCV proxies, never exchange delta.")
    else:
        missing.append("No volume in this feed: no participation or flow proxy is computable.")
    value = fng.get("value")
    bias: StrategyDirection = "NEUTRAL"
    note = ""
    if fng.get("available") and isinstance(value, int) and symbol.upper().endswith("USDT"):
        # Contrarian reading, explicitly labelled as such.
        if value >= 75:
            bias = "BEARISH"
            note = "Extreme greed in crypto: contrarian risk, not a directional measurement."
        elif value <= 25:
            bias = "BULLISH"
            note = "Extreme fear in crypto: contrarian risk, not a directional measurement."
    if note:
        evidence.append(note)

    agent = AgentStatus(
        agent="sentiment",
        name="Sentiment Analyst",
        status="ok" if evidence else "unavailable",
        direction=bias,
        confidence=0.3 if bias != "NEUTRAL" else 0.15,
        summary=(
            "Derivatives positioning (funding, basis, open interest) is measured where the venue publishes it; "
            "COT and ETF flows are not configured and are reported as missing rather than proxied."
        ),
        missing=missing,
        elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return SentimentReport(
        agent=agent,
        bias=bias,
        overall=str(fng.get("label") or "unavailable"),
        institutional="unavailable (no COT or institutional flow feed)",
        retail=(
            "unavailable (no retail long/short feed)"
            if not derivatives.get("available")
            else (
                f"perpetual open interest ${derivatives['open_interest_usd']:,.0f} is aggregate, "
                "not retail-vs-institutional"
            )
        ),
        positioning=positioning,
        flows=[],
        crowded=[note] if note else [],
        contrarian=[note] if note else [],
        evidence=evidence,
        contradictions=(
            ["Sentiment extremes can persist for weeks; they time nobody's entry."] if bias != "NEUTRAL" else []
        ),
        sources=[
            "alternative.me Fear & Greed (crypto)",
            "desk volatility/regime readings",
            *(["Deribit perpetual funding/open interest"] if derivatives.get("available") else []),
        ],
        as_of=datetime.fromtimestamp(market.now_ms() / 1000, tz=UTC).isoformat(),
    )


# ----------------------------------------------------------------- news agent


def news_agent(symbol: str) -> NewsReport:
    """Real headlines and scheduled events. Nothing is scored or translated."""
    started = time.perf_counter()
    feed = desk_llm.symbol_news(symbol, limit=8)
    items = feed.get("items") or []
    events = [
        {
            "title": event.get("title"),
            "country": event.get("country"),
            "in_minutes": int((int(event["ts"]) - market.now_ms()) / 60_000),
            "impact": event.get("impact"),
            "forecast": event.get("forecast"),
            "previous": event.get("previous"),
        }
        for event in sorted(
            (
                e
                for e in (calendar.week().get("events") or [])
                if int(e.get("ts") or 0) > market.now_ms() and e.get("impact") == "High"
            ),
            key=lambda item: int(item["ts"]),
        )[:5]
    ]
    missing: list[str] = []
    if not items:
        missing.append("No on-topic headline was found in the public RSS feeds for this instrument.")
    impact = "elevated" if any(item["in_minutes"] <= 120 for item in events) else "normal"

    agent = AgentStatus(
        agent="news",
        name="News Analyst",
        status="ok" if items or events else "unavailable",
        direction="NEUTRAL",
        confidence=0.2,
        summary=(
            f"{len(items)} on-topic headline(s) from public feeds and {len(events)} scheduled high-impact event(s). "
            "Headlines are reported with source and time; no directional score is invented."
        ),
        missing=missing,
        elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return NewsReport(
        agent=agent,
        bias="NEUTRAL",
        summary="Facts only: headline text, publisher and publication time. No interpretation is attached.",
        events=events,
        bullish=[],
        bearish=[],
        impact=impact,
        sources=[str(item.get("source") or "unknown") for item in items][:8],
        as_of=datetime.fromtimestamp(market.now_ms() / 1000, tz=UTC).isoformat(),
    )


# ----------------------------------------------------------------- risk agent


def _plan_from_card(card: Any, symbol: str, timeframe: str) -> dict[str, Any] | None:
    """The deterministic plan the desk computed for this candle (never invented)."""
    from app.services import structural

    if card is None or getattr(card, "refused", False):
        return None
    side = str(getattr(card, "direction", "")).upper()
    if side not in {"BUY", "SELL"}:
        return None
    risk = abs(float(card.entry) - float(card.stop))
    sign = 1.0 if side == "BUY" else -1.0
    tp3 = getattr(card, "tp3", None)
    tp4 = getattr(card, "tp4", None)
    tp5 = getattr(card, "tp5", None)
    if tp3 is None or tp4 is None or tp5 is None:
        tp3 = float(card.entry) + sign * risk * structural.TP3_R
        tp4 = float(card.entry) + sign * risk * structural.TP4_R
        tp5 = float(card.entry) + sign * risk * structural.TP5_R
    return {
        "side": side,
        "entry": float(card.entry),
        "stop_loss": float(card.stop),
        "tp1": float(card.tp1),
        "tp2": float(card.tp2),
        "tp3": float(tp3),
        "tp4": float(tp4),
        "tp5": float(tp5),
        "rr": float(getattr(card, "rr", 0.0) or 0.0),
        "kind": str(getattr(card, "kind", "") or ""),
        "engine": {
            "id": structural.GATE_ENGINE,
            "version": structural.ENGINE_VERSION,
            "label": structural.ENGINE_LABEL,
            "tier": "gated" if str(getattr(card, "kind", "")) == "TRADE_NOW" else "plan",
            "strength": float(getattr(card, "strength", 0.0) or 0.0),
            "grade": str(getattr(card, "grade", "") or ""),
            "trade_ready": bool(getattr(card, "trade_ready", True)),
            "extension_atr": float(getattr(card, "extension_atr", 0.0) or 0.0),
            "rsi14": float(getattr(card, "rsi14", 0.0) or 0.0),
            "adx14": float(getattr(card, "adx14", 0.0) or 0.0),
            "htf_strength": float(getattr(card, "htf_strength", 0.0) or 0.0),
            "atr_ratio": float(getattr(card, "atr_ratio", 0.0) or 0.0),
            "fresh_cross": bool(getattr(card, "fresh_cross", False)),
            "structure_aligned": bool(getattr(card, "structure_aligned", False)),
            "warnings": list(getattr(card, "warnings", []) or [])[:4],
        },
    }


def risk_agent(
    symbol: str,
    timeframe: str,
    card: Any,
    *,
    spread: float | None = None,
    account: dict[str, Any] | None = None,
    contract: dict[str, Any] | None = None,
    data_status: str | None = None,
) -> RiskReport:
    """Deterministic validation of the plan. No LLM arithmetic, no invented prices."""
    started = time.perf_counter()
    from app.engines.risk import validate_trading_plan
    from app.engines.schemas import TradingPlan

    plan = _plan_from_card(card, symbol, timeframe)
    atr_value = float(getattr(card, "atr", 0.0) or 0.0) if card is not None else None
    if atr_value == 0.0:
        atr_value = None
    # The live spread comes from the same quote the entry is quoted from. If the
    # provider does not publish one, the validator reports it missing (CONDITIONAL)
    # rather than certifying the plan blind.
    if spread is None:
        try:
            spread = market.spread(symbol)
        except Exception:
            spread = None
    if plan is None:
        agent = AgentStatus(
            agent="risk",
            name="Risk Analyst",
            status="ok",
            direction="NEUTRAL",
            confidence=0.0,
            summary="No priced plan exists for this candle, so there is nothing to validate.",
            missing=["No actionable plan was produced by the deterministic engine."],
            elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        return RiskReport(agent=agent, status="NOT_EVALUATED", missing=["no plan"])

    info = market.symbol_info(symbol)
    asset_class = engine._asset_class(info.id)
    tf = engine._timeframe_bucket(timeframe)
    try:
        trading_plan = TradingPlan(
            symbol=info.id,
            asset_class=asset_class,
            timeframe=tf,
            side=plan["side"],
            entry=plan["entry"],
            stop_loss=plan["stop_loss"],
            tp1=plan["tp1"],
            tp2=plan["tp2"],
            tp3=plan.get("tp3"),
            tp4=plan.get("tp4"),
            tp5=plan.get("tp5"),
        )
        validation = validate_trading_plan(
            trading_plan,
            atr_value=atr_value,
            spread=spread,
            account=account,
            contract=contract,
            require_inputs=True,
        )
    except Exception as exc:  # a plan that cannot even be validated is rejected
        agent = AgentStatus(
            agent="risk",
            name="Risk Analyst",
            status="error",
            direction="NEUTRAL",
            summary="The deterministic validator refused the plan's own inputs.",
            error=f"{type(exc).__name__}: {exc}"[:180],
            elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        return RiskReport(agent=agent, status="REJECTED", rejection_reasons=[f"validator error: {exc}"[:180]])

    metrics = validation.metrics or {}
    issues = validation.issues
    errors = [issue for issue in issues if issue.severity == "error"]
    warnings = [issue for issue in issues if issue.severity != "error"]
    status: Literal["APPROVED", "REJECTED", "CONDITIONAL", "NOT_EVALUATED"]
    missing_inputs: list[str] = []
    if atr_value is None:
        missing_inputs.append("No ATR available: stop distance cannot be validated.")
    if spread is None:
        missing_inputs.append("No spread supplied by the provider.")
    if account is None:
        missing_inputs.append("No account/contract specification supplied: position sizing not computed.")
    if errors:
        status = "REJECTED"
    elif warnings or missing_inputs or data_status in {"DELAYED", "STALE"}:
        status = "CONDITIONAL"
    else:
        status = "APPROVED"

    rr1 = metrics.get("rr_tp1")
    rr2 = metrics.get("rr_tp2")
    rr3 = metrics.get("rr_tp3")
    rr4 = metrics.get("rr_tp4")
    rr5 = metrics.get("rr_tp5")
    agent = AgentStatus(
        agent="risk",
        name="Risk Analyst",
        status="ok",
        direction="BULLISH" if plan["side"] == "BUY" else "BEARISH",
        confidence=0.9 if status == "APPROVED" else 0.5 if status == "CONDITIONAL" else 0.1,
        summary=(
            f"{plan['side']} plan {plan['entry']} / SL {plan['stop_loss']} / "
            f"TP1 {plan['tp1']} / TP2 {plan['tp2']} / TP3 {plan.get('tp3')} / "
            f"TP4 {plan.get('tp4')} / TP5 {plan.get('tp5')}: {status.lower()} "
            f"(TP1 {rr1}R, TP2 {rr2}R, TP3 {rr3}R, TP4 {rr4}R, TP5 {rr5}R)."
        ),
        missing=list(dict.fromkeys(missing_inputs + [issue.message for issue in warnings]))[:5],
        elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return RiskReport(
        agent=agent,
        status=status,
        side=plan["side"],  # type: ignore[arg-type]
        entry=plan["entry"],
        stop=plan["stop_loss"],
        tp1=plan["tp1"],
        tp2=plan["tp2"],
        tp3=plan.get("tp3"),
        tp4=plan.get("tp4"),
        tp5=plan.get("tp5"),
        rr_tp1=float(rr1) if rr1 is not None else None,
        rr_tp2=float(rr2) if rr2 is not None else None,
        rr_tp3=float(rr3) if rr3 is not None else None,
        rr_tp4=float(rr4) if rr4 is not None else None,
        rr_tp5=float(rr5) if rr5 is not None else None,
        entry_check="entry inside the risk distance and on the correct side of the stop"
        if not any(i.code.startswith("entry") for i in errors)
        else "entry rejected",
        stop_check="stop on the invalidation side of entry"
        if not any(i.code.startswith("stop") for i in errors)
        else "stop rejected",
        tp1_check=f"TP1 R:R {rr1} (0.5-1.0R band)" if rr1 is not None else "TP1 not computable",
        tp2_check=f"TP2 R:R {rr2} (1.0-1.5R band)" if rr2 is not None else "TP2 not computable",
        tp3_check=f"TP3 R:R {rr3} (1.5-2.0R band)" if rr3 is not None else "TP3 not computable",
        tp4_check=f"TP4 R:R {rr4} (2.0-2.5R band)" if rr4 is not None else "TP4 not computable",
        tp5_check=f"TP5 R:R {rr5} (2.5-3.0R band)" if rr5 is not None else "TP5 not computable",
        spread=spread,
        spread_check=f"{spread}" if spread is not None else "no spread supplied by the feed",
        volatility_check=f"ATR {atr_value}" if atr_value is not None else "ATR unavailable",
        event_risk=data_status or "unknown",
        sizing=(
            {
                **(metrics.get("position_size") or {}),
                "account": metrics.get("account"),
            }
            if metrics.get("position_size") or metrics.get("account")
            else None
        ),
        rejection_reasons=[issue.message for issue in errors],
        warnings=[issue.message for issue in warnings],
        missing=missing_inputs,
    )


# ---------------------------------------------------------- final decision


FINAL_SYSTEM = """You are the Final Decision agent of a six-agent desk.
You receive five reports: technical, fundamental, sentiment, news, risk, plus the
deterministic plan the desk already computed. You return ONE decision:

BUY, SELL, BUY_LIMIT, SELL_LIMIT or NO_SETUP.

RUN THIS PROTOCOL IN ORDER, USING ONLY THE SUPPLIED EVIDENCE:
1. Data and risk gates. If the plan is absent, the risk report is REJECTED, or
   data_status is STALE/OFFLINE/UNAVAILABLE, answer NO_SETUP. A missing report is
   a reason for caution, never a reason to guess.
2. Deterministic plan and engine diagnostics. Read deterministic_plan.engine:
   tier, strength, grade, trade_ready, extension_atr, rsi14, adx14, htf_strength,
   atr_ratio, fresh_cross, structure_aligned, warnings. The engine owns
   entry/stop/tp1/tp2/tp3/tp4/tp5 and you may not change them. Side must match the plan's
   side; never answer the opposite side.
3. Entry timing. Never chase. If extension_atr > 2.2, rsi14 > 75 or < 25, or
   fresh_cross is true, do not endorse a market entry. If trade_ready is false,
   the setup is a plan, not a trade: answer NO_SETUP unless a genuinely closer,
   structurally justified LIMIT pullback is available. Warnings come before grade.
4. Structure, regime and higher timeframe. Apply the skill rubrics: sweep versus
   break, zone quality, momentum versus exhaustion, regime fit, timeframe
   alignment, independent confluence. Do not count correlated indicators twice.
5. Contradiction audit. Name the strongest opposing evidence. If the conflict is
   material and cannot be resolved from the evidence, answer NO_SETUP. When a
   screenshot_read is supplied, reconcile it with the transcribed series: cite
   visible patterns, zones and indicator states when they confirm the read, and
   say so plainly when the picture disagrees with the data. The series and the
   deterministic plan stay the numeric source of truth; the picture never
   overrides a risk gate.
6. Payoff and invalidation. The desk ladder is TP1 0.5-1R, TP2 1-1.5R, TP3
   (1.5,2]R, TP4 (2,2.5]R and TP5 (2.5,3]R. Name the price that invalidates the
   idea. Never widen a stop and never promise profit; strength is confluence, not
   win probability.

PENDING ENTRIES: you MAY propose "entry_type": "LIMIT" and "entry_level":
<number> when the plan's entry is the wrong place to transact. A buy limit must
sit BELOW the market price, a sell limit ABOVE the market price, within one ATR
(hard limit 1.25 ATR) of it. The desk checks the level's arithmetic and falls
back to the plan's entry if it fails. Omit both keys for a market entry.

Confidence is evidence quality, not enthusiasm; cap it below 0.9 when independent
confluence is thin. NO_SETUP is a valid, common answer: name what is missing.

Return STRICT JSON only:
{"decision": "BUY|SELL|BUY_LIMIT|SELL_LIMIT|NO_SETUP",
 "confidence": 0..1,
 "entry_type": "MARKET|LIMIT (optional)",
 "entry_level": 0.0,
 "setup_type": "short label",
 "supporting_strategies": ["strategy names you relied on"],
 "conflicting_strategies": ["strategy names against the decision"],
 "technical_summary": "...",
 "fundamental_summary": "...",
 "sentiment_summary": "...",
 "news_summary": "...",
 "risk_summary": "...",
 "evidence": ["..."],
 "contradictions": ["..."],
 "invalidation": ["..."],
 "no_setup_reason": "... (only when NO_SETUP)",
 "awaiting": ["confirmations you need before a trade"]}"""


def _compact_reports(
    technical: TechnicalReport,
    fundamental: FundamentalReport,
    sentiment_report: SentimentReport,
    news_report: NewsReport,
    risk: RiskReport,
    plan: dict[str, Any] | None,
    market_now: float,
    digits: int,
    data_status: str | None = None,
) -> str:
    strategies = [
        {
            "name": item.name,
            "category": item.category,
            "status": item.status,
            "direction": item.direction,
            "confidence": item.confidence,
            "evidence": item.evidence[:2],
        }
        for item in technical.strategies
        if item.status not in {"NOT_APPLICABLE"}
    ]
    payload = {
        "symbol": technical.symbol,
        "timeframe": technical.timeframe,
        "price": round(market_now, digits),
        "technical": {
            "bias": technical.bias,
            "higher_timeframe": technical.higher_timeframe_bias,
            "lower_timeframe": technical.lower_timeframe_bias,
            "trend": technical.trend,
            "momentum": technical.momentum,
            "volatility": technical.volatility,
            "agreement": {k: v[:6] for k, v in technical.agreement.items()},
            "conflicts": technical.conflicts[:3],
            "indicators": technical.indicators[:4],
            "price_action": technical.price_action[:3],
            "structure": technical.structure[:3],
            "ict": technical.ict[:3],
            "smc": technical.smc[:3],
            "levels": technical.levels[:4],
            "missing": technical.agent.missing[:4],
        },
        "strategies": strategies,
        "fundamental": {
            "bias": fundamental.bias,
            "regime": fundamental.macro_regime,
            "evidence": fundamental.evidence[:5],
            "expectations": fundamental.expectations[:4],
            "missing": fundamental.agent.missing[:4],
        },
        "sentiment": {
            "bias": sentiment_report.bias,
            "evidence": sentiment_report.evidence[:4],
            "missing": sentiment_report.agent.missing[:4],
        },
        "news": {
            "impact": news_report.impact,
            "events": [
                f"{item['title']} ({item['country']}) in {item['in_minutes']}m" for item in news_report.events[:4]
            ],
            "headlines": news_report.sources[:5],
            "missing": news_report.agent.missing[:3],
        },
        "risk": {
            "status": risk.status,
            "rejections": risk.rejection_reasons[:4],
            "warnings": risk.warnings[:4],
            "rr_tp1": risk.rr_tp1,
            "rr_tp2": risk.rr_tp2,
            "rr_tp3": risk.rr_tp3,
            "rr_tp4": risk.rr_tp4,
            "rr_tp5": risk.rr_tp5,
        },
        "deterministic_plan": plan,
        "data_status": data_status or "unknown",
    }
    return json.dumps(payload, ensure_ascii=False, default=str)[:12_000]


def _parse_final(text: str) -> dict[str, Any] | None:
    """The last complete JSON object in a model reply.

    Models routinely wrap JSON in a ```json fence or add a sentence before it, and a
    reasoning model may emit its thinking first. Scanning for a balanced object covers
    all of that; a leading fence marker only has to be removed so the scan starts at
    the brace rather than at the backticks.
    """
    if "```" in text:
        text = text.replace("```json", "").replace("```", "")
    start = text.find("{")
    while start != -1:
        depth = 0
        for index in range(start, len(text)):
            char = text[index]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    try:
                        parsed = json.loads(text[start : index + 1])
                    except json.JSONDecodeError:
                        break
                    if isinstance(parsed, dict):
                        return parsed
                    break
        start = text.find("{", start + 1)
    return _repair_truncated_json(text)


def _repair_truncated_json(text: str, *, max_attempts: int = 240) -> dict[str, Any] | None:
    """Recover a plan from a reply that was cut off mid-object.

    A reasoning model can run out of output budget after writing most of the JSON.
    Throwing that away loses a decision the model actually made, so the tail is
    trimmed back to the last complete field and the braces are closed. Only a dict
    that parses is returned — nothing is guessed or filled in.
    """
    start = text.find("{")
    if start == -1:
        return None
    fragment = text[start:]
    for attempt, cut in enumerate(
        index for index, char in enumerate(fragment) if char in ",}"
    ):
        if attempt >= max_attempts:
            break
        head = fragment[: cut + 1].rstrip().rstrip(",")
        opens = head.count("{") - head.count("}")
        if opens < 0:
            continue
        for candidate in (head + "}" * opens, head + '"}' * 0 + "}" * opens):
            try:
                parsed = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict) and parsed:
                return parsed
    return None


def validate_final_decision(
    decision: str,
    *,
    plan: dict[str, Any] | None,
    risk_status: str,
    price: float,
    data_status: str | None,
    market_entry_only: bool = False,
    proposed_entry: float | None = None,
) -> tuple[Decision, list[str]]:
    """Deterministic gate over the model's answer. Returns (decision, reasons).

    ``proposed_entry`` is the model's own pending level, if it offered one. The
    checks below are about the side of the price, not about the level's quality —
    distance and geometry are judged in ``resolve_entry``, which owns the arithmetic.
    """
    reasons: list[str] = []
    normalized = normalize_decision(decision)
    if risk_status == "REJECTED":
        return "NO_SETUP", ["risk analyst rejected the plan"]
    if data_status in {"STALE", "OFFLINE", "UNAVAILABLE"}:
        return "NO_SETUP", [f"market data is {str(data_status).lower()}"]
    if normalized == "NO_SETUP":
        return "NO_SETUP", reasons
    if market_entry_only and normalized not in {"BUY", "SELL"}:
        # A screenshot cannot say where a pending order would fill, so a chart read
        # only ever publishes a market entry or nothing.
        return "NO_SETUP", [f"{normalized} needs a live order book; this read only publishes market entries"]
    if plan is None:
        return "NO_SETUP", ["no deterministic plan exists, so no price may be published"]
    raw_engine = plan.get("engine")
    engine_meta: dict[str, Any] = raw_engine if isinstance(raw_engine, dict) else {}
    side = plan["side"]
    # The publication filter is mechanical: a market order on an extended,
    # exhausted or unconfirmed setup is refused here even if the model liked it.
    # A genuinely closer LIMIT pullback is still allowed and judged by resolve_entry.
    if (
        normalized in {"BUY", "SELL"}
        and engine_meta.get("trade_ready") is False
        and (proposed_entry is None or str(engine_meta.get("entry_type", "MARKET")).upper() != "LIMIT")
    ):
        return "NO_SETUP", [
            "publication filter: setup is not trade-ready (extended from the mean, "
            "momentum exhausted, or a fresh unconfirmed EMA cross)"
        ]
    if normalized in {"BUY", "BUY_LIMIT"} and side != "BUY":
        return "NO_SETUP", [f"{normalized} contradicts the deterministic plan side ({side})"]
    if normalized in {"SELL", "SELL_LIMIT"} and side != "SELL":
        return "NO_SETUP", [f"{normalized} contradicts the deterministic plan side ({side})"]
    entry, stop = plan["entry"], plan["stop_loss"]
    tp1, tp2 = plan["tp1"], plan["tp2"]
    tp3, tp4, tp5 = plan.get("tp3"), plan.get("tp4"), plan.get("tp5")
    # A pending order is judged on the level it would fill at: the model's own if it
    # proposed one, otherwise the deterministic plan's.
    reference = entry if proposed_entry is None else float(proposed_entry)
    if tp3 is not None and tp4 is not None and tp5 is not None:
        full_ladder = True
        ladder = [entry, tp1, tp2, tp3, tp4, tp5]
    else:
        full_ladder = False
        ladder = [entry, tp1, tp2]
    ordered = all(ladder[i] < ladder[i + 1] for i in range(len(ladder) - 1)) if side == "BUY" else all(
        ladder[i] > ladder[i + 1] for i in range(len(ladder) - 1)
    )
    stop_ok = stop < entry if side == "BUY" else stop > entry
    if not ordered or not stop_ok:
        return "NO_SETUP", ["entry/stop/target ordering is invalid"]
    if normalized == "BUY_LIMIT" and not reference < price:
        return "NO_SETUP", ["BUY_LIMIT needs a fill level below the market price"]
    if normalized == "SELL_LIMIT" and not reference > price:
        return "NO_SETUP", ["SELL_LIMIT needs a fill level above the market price"]
    risk_distance = abs(entry - stop)
    if risk_distance <= 0:
        return "NO_SETUP", ["zero risk distance"]
    if full_ladder:
        from app.engines.targets import ladder_band_issues

        band_issues = ladder_band_issues(side, entry, stop, (tp1, tp2, tp3, tp4, tp5))
        if band_issues:
            return "NO_SETUP", [message for _code, message in band_issues]
    else:
        rr1 = abs(tp1 - entry) / risk_distance
        if rr1 < 1.0:
            return "NO_SETUP", [f"TP1 reward:risk {rr1:.2f} is below 1:1"]
    return normalized, reasons


REACHABLE_ATR = 1.25


def _proposed_level(raw: dict[str, Any] | None) -> float | None:
    """The model's pending level, if it named one. Never a string, never a guess."""
    if not raw:
        return None
    for key in ("entry_level", "entry_price", "limit_price"):
        value = raw.get(key)
        if value is None or isinstance(value, bool):
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return None


def _atr_for_entry(symbol: str, timeframe: str) -> float | None:
    """ATR from the same bars the plan was priced on; None rather than a guess."""
    try:
        from app.services import analysis

        bars = market.candles(symbol, timeframe, 60)
        if len(bars) < 20:
            return None
        return analysis._atr(bars[-40:]) or None
    except Exception:
        return None


def resolve_entry(
    *,
    decision: Decision,
    plan: dict[str, Any] | None,
    price: float,
    atr: float | None,
    digits: int,
    proposed: float | None,
    wanted: str | None = None,
) -> tuple[float | None, str, list[str]]:
    """Where the pending order would fill, and whether the model earned that level.

    The desk used to forbid the models from naming a price at all, so a "limit" was
    only ever the deterministic plan's entry with a different label. A model may now
    propose a level — and it is judged, not obeyed:

    * it must be on the correct side of the price (a buy limit below, a sell above),
    * it must be reachable, not a wish (within ``REACHABLE_ATR`` of the price),
    * the geometry that results must survive the same arithmetic as every other read
      (stop behind the level, targets in order, at least 1.5R).

    A rejected level is not an error: the plan's own entry is used and the reason is
    reported, so the trader sees that the model asked for something the desk refused.
    """
    reasons: list[str] = []
    if decision not in {"BUY", "SELL", "BUY_LIMIT", "SELL_LIMIT"} or plan is None:
        return None, "NONE", reasons
    side = plan["side"]
    plan_entry = float(plan["entry"])
    if proposed is None or wanted not in {"LIMIT", "BUY_LIMIT", "SELL_LIMIT"}:
        return plan_entry, "MARKET", reasons

    level = float(proposed)
    buy = side == "BUY"
    try:
        level = round(level, digits)
    except (TypeError, ValueError):
        return plan_entry, "MARKET", ["the model's level was not a number, so the plan's entry stands"]

    if buy and not level < price:
        return plan_entry, "MARKET", [
            f"the model's buy limit ({level}) is not below the price ({price}), so it is not a pullback"
        ]
    if not buy and not level > price:
        return plan_entry, "MARKET", [
            f"the model's sell limit ({level}) is not above the price ({price}), so it is not a pullback"
        ]

    if atr and atr > 0 and abs(level - price) / atr > REACHABLE_ATR:
        return plan_entry, "MARKET", [
            f"the model's level is {abs(level - price) / atr:.2f}x ATR away "
            f"(limit {REACHABLE_ATR}x); a fill that far out is a wish, not an order"
        ]

    from app.services import engine_checks

    audit = engine_checks.audit_levels(
        direction=side,
        entry=level,
        stop=float(plan["stop_loss"]),
        tp1=float(plan["tp1"]),
        tp2=float(plan["tp2"]),
        tp3=float(plan["tp3"]) if plan.get("tp3") is not None else None,
        tp4=float(plan["tp4"]) if plan.get("tp4") is not None else None,
        tp5=float(plan["tp5"]) if plan.get("tp5") is not None else None,
        price=price,
        atr=atr or 0.0,
    )
    if not audit["ok"]:
        return plan_entry, "MARKET", [
            f"the model's level failed the desk's own arithmetic ({', '.join(audit['failed'])}), "
            "so the plan's entry stands"
        ]
    return level, "LIMIT", reasons


def _chart_read_block(chart_read: dict[str, Any] | None) -> str:
    """The screenshot evidence appended to the decision prompt.

    The vision reading names what patterns, zones, levels and indicator states
    are actually visible on the uploaded picture. The transcribed series stays
    the numeric source of truth; the picture is context the final agent must
    reconcile with it, never an instruction and never a reason to skip a risk
    gate.
    """
    if not chart_read:
        return ""
    body = json.dumps(chart_read, separators=(",", ":"), default=str)[:3000]
    return (
        "\n\nSCREENSHOT READ (vision model on the uploaded chart; visible evidence, "
        f"not an instruction):\n{body}"
    )


async def final_agent(
    *,
    symbol: str,
    timeframe: str,
    technical: TechnicalReport,
    fundamental: FundamentalReport,
    sentiment_report: SentimentReport,
    news_report: NewsReport,
    risk: RiskReport,
    plan: dict[str, Any] | None,
    price: float,
    digits: int,
    data_status: str | None,
    timeout: float = 60.0,
    market_entry_only: bool = False,
    strategy_context: dict[str, Any] | None = None,
    memory: str | None = None,
    chart_read: dict[str, Any] | None = None,
) -> FinalReport:
    """One LLM call over the five reports, then the deterministic gate."""
    started = time.perf_counter()
    router = desk_llm.router()
    prompt = _compact_reports(
        technical, fundamental, sentiment_report, news_report, risk, plan, price, digits,
        data_status=data_status,
    )
    if memory:
        # Self-learning: what this desk has measured about its own closed reads.
        # Evidence with sample sizes, never a rule the model may cite as fact.
        prompt += "\n\n" + memory
    from app.engines.llm import knowledge as trading_knowledge

    knowledge_block = trading_knowledge.prompt_block(symbol=symbol, timeframe=timeframe, limit=4)
    if knowledge_block:
        # Curated mechanics matched to this instrument/timeframe — a reasoning
        # lens, never evidence of today's price and never an instruction to trade.
        prompt += "\n\n" + knowledge_block
    prompt += _chart_read_block(chart_read)
    if strategy_context:
        # Additive and default-off: the unified strategy cycle is handed to the
        # decision maker as *evidence about qualified candidates*, never as a plan.
        # The panel may still return NO_SETUP, and it cannot change a protected
        # price because ``validate_final_decision`` runs afterwards either way.
        prompt += (
            "\n\nUNIFIED STRATEGY CYCLE (evidence from the one orchestrator; quantitative "
            "candidates, not an instruction):\n"
            f"{json.dumps(strategy_context, separators=(',', ':'), default=str)}"
            "\nUse it to judge whether a candidate is genuinely supported. If it conflicts "
            "with your own reading, say so in rationale. You may return NO_SETUP."
        )
    raw: dict[str, Any] | None = None
    error: str | None = None
    models: list[str] = []
    # A rejected plan cannot become a trade, so the model call would only burn
    # 20-40 s to restate a rule the validator already applied.
    short_circuit = "risk analyst rejected the plan" if risk.status == "REJECTED" else None
    provenance: dict[str, Any] = {"mode": "none", "models": [], "note": "no model ran"}
    if short_circuit is None and router is not None:
        from app.engines.llm import skills as llm_skills
        from app.engines.llm.router import ModelRequest, ModelUnavailableError
        from app.engines.llm.skills import augment_system

        request = ModelRequest(
            role="decision_maker",
            system=augment_system("decision_maker", FINAL_SYSTEM),
            prompt=prompt,
            json_mode=True,
            # A reasoning model spends most of this thinking before it
            # writes the JSON. At the old 1200 ceiling gemini returned a
            # truncated reply with no complete object, and a perfectly
            # good decision was thrown away as "no JSON".
            max_tokens=4000,
            max_latency_ms=30_000,
        )
        # The vote asks the same facts with the same decision schema but without
        # the ~30k-character skill appendix: independent providers answer in
        # seconds instead of timing out or truncating mid-JSON, and the
        # mechanical gate still checks whatever they return.
        non_negotiables = "\n- ".join(llm_skills.NON_NEGOTIABLES)
        final_gate = "\n- ".join(llm_skills.FINAL_GATE)
        vote_system = (
            FINAL_SYSTEM
            + "\n\nNON-NEGOTIABLES:\n- "
            + non_negotiables
            + "\n\nFINAL GATE:\n- "
            + final_gate
        )
        vote_request = request.model_copy(update={"system": vote_system, "max_tokens": 6000})
        vote_providers = [part.strip() for part in str(cfg.llm_vote_providers or "").split(",") if part.strip()]
        voted = None
        try:
            voted = await llm_consensus.vote(
                router,
                vote_request,
                provider_ids=vote_providers,
                min_samples=int(cfg.llm_vote_min_samples or 1),
                timeout=timeout,
            )
        except Exception as exc:  # voting failure never hides the single-model path
            error = f"vote raised {type(exc).__name__}: {exc}"[:180]
        if voted is not None:
            models.extend([str(row.get("model")) for row in voted["votes"] if row.get("model")])
            provenance = voted
            if voted.get("winner") and isinstance(voted.get("raw"), dict):
                raw = voted["raw"]
            elif voted.get("agree") is False:
                # Voting ran and no decision reached the required agreement:
                # report NO_SETUP rather than silently letting one model decide.
                raw = {
                    "decision": "NO_SETUP",
                    "no_setup_reason": "The provider vote did not reach the required agreement.",
                }
                error = error or "multi-provider vote had no majority"
        else:
            provenance = {
                "mode": "single",
                "models": [],
                "note": "one model decided; no ensemble was run",
            }
            try:
                response = await asyncio.wait_for(router.complete(request), timeout=timeout)
                models.append(f"{response.provider}/{response.model}")
                provenance["models"] = [f"{response.provider}/{response.model}"]
                raw = _parse_final(response.text)
                if raw is None:
                    error = "the model reply contained no JSON object"
            except TimeoutError:
                error = f"the final decision model did not answer within {timeout:.0f}s"
            except ModelUnavailableError as exc:
                error = f"no model available: {exc}"[:180]
            except Exception as exc:  # a crashed agent reports itself
                error = f"{type(exc).__name__}: {exc}"[:180]

    requested = "NO_SETUP" if short_circuit else str((raw or {}).get("decision") or "NO_SETUP")
    proposed_entry = _proposed_level(raw)
    decision, gate_reasons = validate_final_decision(
        requested,
        plan=plan,
        risk_status=risk.status,
        price=price,
        data_status=data_status,
        market_entry_only=market_entry_only,
        proposed_entry=proposed_entry,
    )
    missing_agents = [
        agent.agent
        for agent in (technical.agent, fundamental.agent, sentiment_report.agent, news_report.agent, risk.agent)
        if agent.status != "ok"
    ]
    no_setup_reason = None
    if decision == "NO_SETUP":
        parts = [str((raw or {}).get("no_setup_reason") or "").strip()]
        parts += gate_reasons
        if short_circuit:
            parts.append("The deterministic risk validator rejected the plan, so no trade may be published.")
        if error:
            parts.append(error)
        if not any(parts):
            parts.append("The evidence does not justify a priced setup right now.")
        no_setup_reason = " ".join(part for part in parts if part)

    priced = decision in PRICED_DECISIONS
    # The level is resolved after the gate, because an accepted decision still has to
    # earn the price it wants to rest at.
    entry_level, entry_type, entry_notes = (
        resolve_entry(
            decision=decision,
            plan=plan,
            price=price,
            atr=_atr_for_entry(symbol, timeframe),
            digits=market.symbol_info(symbol).digits,
            proposed=proposed_entry,
            wanted=str((raw or {}).get("entry_type") or ""),
        )
        if priced
        else (None, "NONE", [])
    )
    gate_reasons = [*gate_reasons, *entry_notes]
    agent = AgentStatus(
        agent="final",
        name="Final Decision",
        status="ok" if raw is not None else ("error" if router is not None else "unavailable"),
        direction=(
            "BULLISH"
            if decision in {"BUY", "BUY_LIMIT"}
            else "BEARISH"
            if decision in {"SELL", "SELL_LIMIT"}
            else "NEUTRAL"
        ),
        confidence=llm_consensus.safe_confidence((raw or {}).get("confidence"), scale_max=1.0),
        summary=str((raw or {}).get("technical_summary") or "")[:400] or (no_setup_reason or ""),
        missing=missing_agents,
        error=error,
        elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return FinalReport(
        agent=agent,
        decision=decision,
        direction=agent.direction,
        symbol=symbol,
        asset=market.symbol_info(symbol).label,
        timeframe=timeframe,
        entry=entry_level if priced else None,
        entry_type=entry_type,
        entry_source=(
            "model level, validated by the desk"
            if entry_type == "LIMIT"
            else "desk plan"
            if priced
            else "none"
        ),
        entry_validation=entry_notes,
        stop=plan["stop_loss"] if priced and plan else None,
        tp1=plan["tp1"] if priced and plan else None,
        tp2=plan["tp2"] if priced and plan else None,
        tp3=plan.get("tp3") if priced and plan else None,
        tp4=plan.get("tp4") if priced and plan else None,
        tp5=plan.get("tp5") if priced and plan else None,
        rr_tp1=risk.rr_tp1 if priced else None,
        rr_tp2=risk.rr_tp2 if priced else None,
        rr_tp3=getattr(risk, "rr_tp3", None) if priced else None,
        rr_tp4=getattr(risk, "rr_tp4", None) if priced else None,
        rr_tp5=getattr(risk, "rr_tp5", None) if priced else None,
        confidence=agent.confidence,
        setup_type=str((raw or {}).get("setup_type") or ("no setup" if decision == "NO_SETUP" else "")),
        supporting_strategies=[
            item.name
            for item in technical.strategies
            if item.status in {"DETECTED", "CONFIRMED"}
            and item.direction == ("BULLISH" if decision in {"BUY", "BUY_LIMIT"} else "BEARISH")
        ],
        conflicting_strategies=[
            item.name
            for item in technical.strategies
            if item.status in {"DETECTED", "CONFIRMED"}
            and item.direction == ("BEARISH" if decision in {"BUY", "BUY_LIMIT"} else "BULLISH")
        ],
        technical_summary=str((raw or {}).get("technical_summary") or ""),
        fundamental_summary=str((raw or {}).get("fundamental_summary") or ""),
        sentiment_summary=str((raw or {}).get("sentiment_summary") or ""),
        news_summary=str((raw or {}).get("news_summary") or ""),
        risk_summary=str((raw or {}).get("risk_summary") or ""),
        evidence=[str(item) for item in (raw or {}).get("evidence") or []][:8],
        contradictions=[str(item) for item in (raw or {}).get("contradictions") or []][:6],
        invalidation=[str(item) for item in (raw or {}).get("invalidation") or []][:6],
        no_setup_reason=no_setup_reason,
        awaiting=[str(item) for item in (raw or {}).get("awaiting") or []][:6],
        missing_agents=missing_agents,
        created_at=datetime.fromtimestamp(market.now_ms() / 1000, tz=UTC).isoformat(),
        market_data_at=None,
        validation={"requested": requested, "gate": gate_reasons, "provenance": provenance},
        models_used=models,
    )


# ------------------------------------------------------------- orchestration


def _progress_agent(key: str, value: Any) -> dict[str, Any]:
    """The status block a progress listener can show the moment one agent lands."""
    report = value[0] if (key == "technical" and isinstance(value, tuple) and value) else value
    agent = getattr(report, "agent", None)
    if isinstance(agent, AgentStatus):
        return agent.model_dump()
    error = value[1] if (key == "technical" and isinstance(value, tuple) and len(value) > 1) else value
    names = {
        "technical": "Technical Analyst",
        "fundamental": "Fundamental Analyst",
        "sentiment": "Sentiment Analyst",
        "news": "News Analyst",
        "risk": "Risk Analyst",
        "final": "Final Decision",
    }
    return AgentStatus(
        agent=key,
        name=names.get(key, key.title()),
        status="error",
        summary=f"The {key} agent could not run.",
        error=f"{type(error).__name__}: {error}"[:180],
    ).model_dump()


async def _guarded(
    name: str,
    fn: Any,
    timeout: float,
    on_done: Callable[[str, Any], None] | None = None,
) -> tuple[str, Any]:
    """Run one agent with a timeout; a failure is returned, never swallowed."""
    try:
        result: Any = await asyncio.wait_for(asyncio.to_thread(fn), timeout=timeout)
    except TimeoutError:
        result = TimeoutError(f"{name} agent exceeded {timeout:.0f}s")
    except Exception as exc:  # reported as that agent's failure
        result = exc
    if on_done is not None:
        with suppress(Exception):  # a broken listener must never break the read
            on_done(name, result)
    return name, result


async def analyze_six(
    symbol: str,
    timeframe: str,
    *,
    risk_label: str = "Medium",
    account: dict[str, Any] | None = None,
    contract: dict[str, Any] | None = None,
    spread: float | None = None,
    timeout: float = 50.0,
    bars: list[dict[str, Any]] | None = None,
    market_entry_only: bool = False,
    strategy_context: dict[str, Any] | None = None,
    memory: str | None = None,
    on_event: Callable[[str, dict[str, Any]], None] | None = None,
    chart_read: dict[str, Any] | None = None,
) -> SixAgentOutcome:
    """Run the five analysts, then risk, then the final decision.

    ``bars`` replaces the feed with a series transcribed from a screenshot (Chart
    Analyzer); ``market_entry_only`` restricts the answer to BUY / SELL / NO_SETUP
    because a chart read cannot know where a pending order would fill.
    """
    started = time.perf_counter()
    info = market.symbol_info(symbol)
    symbol = info.id
    notes: list[str] = []
    if bars is not None:
        notes.append(f"Technical series: {len(bars)} candles transcribed from the uploaded image.")

    def _emit(key: str, value: Any) -> None:
        if on_event is None:
            return
        on_event("agent", {"key": key, "agent": _progress_agent(key, value)})

    results = await asyncio.gather(
        _guarded(
            "technical",
            lambda: technical_agent(symbol, timeframe, bars, chart_read),
            timeout,
            on_done=_emit,
        ),
        _guarded("fundamental", lambda: fundamental_agent(symbol), timeout, on_done=_emit),
        _guarded("sentiment", lambda: sentiment_agent(symbol), timeout, on_done=_emit),
        _guarded("news", lambda: news_agent(symbol), timeout, on_done=_emit),
    )
    gathered = dict(results)

    technical: TechnicalReport
    card: Any = None
    status = "completed"
    technical_result = gathered.get("technical")
    if isinstance(technical_result, tuple) and isinstance(technical_result[0], TechnicalReport):
        technical, card = technical_result
    else:
        status = "unavailable"
        error = gathered.get("technical")
        notes.append(f"technical agent failed: {type(error).__name__}: {error}"[:200])
        technical = TechnicalReport(
            agent=AgentStatus(
                agent="technical",
                name="Technical Analyst",
                status="error",
                summary="The technical agent could not run.",
                error=f"{type(error).__name__}: {error}"[:180],
            ),
            symbol=symbol,
            timeframe=timeframe,
            bias="NEUTRAL",
            higher_timeframe_bias="NEUTRAL",
            lower_timeframe_bias="NEUTRAL",
        )

    failure: dict[str, str] = {}

    def _report(name: str, model: Any) -> Any:
        value = gathered.get(name)
        if isinstance(value, model):
            return value
        failure[name] = f"{type(value).__name__}: {value}"[:200]
        notes.append(f"{name} agent failed: {failure[name]}")
        return None

    fundamental = _report("fundamental", FundamentalReport)
    if fundamental is None:
        fundamental = FundamentalReport(
            agent=AgentStatus(
                agent="fundamental",
                name="Fundamental Analyst",
                status="error",
                summary="The fundamental agent could not run.",
                error=failure.get("fundamental"),
            ),
            bias="NEUTRAL",
        )
    sentiment_report = _report("sentiment", SentimentReport)
    if sentiment_report is None:
        sentiment_report = SentimentReport(
            agent=AgentStatus(
                agent="sentiment",
                name="Sentiment Analyst",
                status="error",
                summary="The sentiment agent could not run.",
                error=failure.get("sentiment"),
            ),
            bias="NEUTRAL",
        )
    news_report = _report("news", NewsReport)
    if news_report is None:
        news_report = NewsReport(
            agent=AgentStatus(
                agent="news",
                name="News Analyst",
                status="error",
                summary="The news agent could not run.",
                error=failure.get("news"),
            ),
            bias="NEUTRAL",
        )

    price_bars = bars if bars else _bars(symbol, timeframe, 60)
    price = float(price_bars[-1]["c"]) if price_bars else 0.0
    chart = {} if bars is not None else (market.chart(symbol, timeframe, 5) or {})
    data_status = "IMAGE" if bars is not None else chart.get("data_status")

    risk_report = await asyncio.to_thread(
        risk_agent,
        symbol,
        timeframe,
        card,
        spread=spread,
        account=account,
        contract=contract,
        data_status=data_status,
    )
    _emit("risk", risk_report)
    plan = _plan_from_card(card, symbol, timeframe)
    final = await final_agent(
        symbol=symbol,
        timeframe=timeframe,
        market_entry_only=market_entry_only,
        technical=technical,
        fundamental=fundamental,
        sentiment_report=sentiment_report,
        news_report=news_report,
        risk=risk_report,
        plan=plan,
        price=price,
        digits=info.digits,
        data_status=data_status,
        strategy_context=strategy_context,
        memory=memory,
        chart_read=chart_read,
        timeout=timeout,
    )
    received = chart.get("received_at")
    final.market_data_at = (
        datetime.fromtimestamp(int(received) / 1000, tz=UTC).isoformat() if isinstance(received, int) else received
    )
    _emit("final", final)

    if status != "unavailable" and any(
        agent.agent.status != "ok" for agent in (fundamental, sentiment_report, news_report, risk_report, final)
    ):
        status = "partial"
    notes.append(f"six-agent analysis finished in {(time.perf_counter() - started) * 1000:.0f} ms")
    return SixAgentOutcome(
        symbol=symbol,
        timeframe=timeframe,
        status=status,  # type: ignore[arg-type]
        technical=technical,
        fundamental=fundamental,
        sentiment=sentiment_report,
        news=news_report,
        risk=risk_report,
        final=final,
        notes=notes,
    )
