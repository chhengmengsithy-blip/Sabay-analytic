"""Python validation that no LLM may bypass before a signal is published.

The LLM proposes; this module decides. A proposal is refused unless it carries
structured reasoning, resolution-checkable evidence references, explicit
invalidation conditions and a plan that passes the deterministic risk engine.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.engines.risk import ContractSpec, RiskConfig, validate_trading_plan
from app.engines.schemas import PlanValidation, TradingPlan

MIN_EVIDENCE_REFS = 2

# The panel may cite things no engine produced — the desk measured them itself.
# They are valid references, and they are marked so a reader can tell them apart
# from engine output instead of being silently dropped.
CONTEXT_REFS = {"context.news", "context.macro", "context.calendar", "context.sentiment"}

# Loose names models actually write, mapped to the catalog id. Measured live:
# "volume_profile" and "news" failed an otherwise correct panel decision.
_ALIASES = {
    "volume_profile": "volume.profile",
    "volumeprofile": "volume.profile",
    "profile": "volume.profile",
    "orderflow": "orderflow.pressure",
    "order_flow": "orderflow.pressure",
    "snr": "snr.confluence",
    "support_resistance": "levels.support_resistance",
    "sr": "levels.support_resistance",
    "pivots": "levels.pivots",
    "ichimoku": "ichimoku.cloud",
    "bbma": "bbma.setups",
    "wyckoff": "wyckoff.phase",
    "harmonic": "patterns.harmonic",
    "patterns": "price_action.patterns",
    "price_action": "price_action.patterns",
    "structure": "structure.market_structure",
    "market_structure": "structure.market_structure",
    "smc": "smc.zones",
    "ict": "ict.liquidity",
    "regime": "regime.market_regime",
    "correlation": "correlation.cross_asset",
    "mtf": "mtf.multi_timeframe",
    "multi_timeframe": "mtf.multi_timeframe",
    "trend": "technical.trend",
    "momentum": "technical.momentum",
    "moving_averages": "technical.moving_averages",
    "ma": "technical.moving_averages",
    "volatility": "technical.volatility",
    "volume": "technical.volume",
    "news": "context.news",
    "headlines": "context.news",
    "macro": "context.macro",
    "fundamental": "context.macro",
    "fundamentals": "context.macro",
    "calendar": "context.calendar",
    "sentiment": "context.sentiment",
}


def normalise_refs(refs: list[str], known: set[str]) -> list[str]:
    """Resolve a model's evidence names to catalog ids, keeping the order.

    An exact id always wins. Otherwise the name is normalised (case, spaces and
    dashes to dots) and looked up as a suffix, so ``volume.profile`` and
    ``volume_profile`` both land on the same engine — but a name that matches
    nothing stays as written so the gate reports it instead of hiding it.
    """
    resolved: list[str] = []
    for raw in refs:
        ref = str(raw).strip()
        if not ref:
            continue
        if ref in known or ref in CONTEXT_REFS:
            resolved.append(ref)
            continue
        key = ref.lower().replace(" ", "_").replace("-", "_")
        if key in _ALIASES:
            candidate = _ALIASES[key]
            if candidate in known or candidate in CONTEXT_REFS:
                resolved.append(candidate)
                continue
        dotted = key.replace("_", ".")
        if dotted in known or dotted in CONTEXT_REFS:
            resolved.append(dotted)
            continue
        matches = sorted(item for item in known if item.endswith("." + dotted) or item == dotted)
        if len(matches) == 1:
            resolved.append(matches[0])
            continue
        resolved.append(ref)
    # de-duplicate, keep order
    seen: set[str] = set()
    unique: list[str] = []
    for ref in resolved:
        if ref in seen:
            continue
        seen.add(ref)
        unique.append(ref)
    return unique


class SignalProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str
    asset_class: str
    timeframe: str
    side: Literal["BUY", "SELL", "NO_SETUP", "NO_TRADE"]
    entry: float | None = None
    stop_loss: float | None = None
    tp1: float | None = None
    tp2: float | None = None
    tp3: float | None = None
    tp4: float | None = None
    tp5: float | None = None
    confidence: float = Field(ge=0, le=1)
    rationale: list[str] = Field(min_length=1)
    invalidation: list[str] = Field(min_length=1)
    evidence_refs: list[str] = Field(min_length=1)


class PublishDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accepted: bool
    status: Literal["accepted", "rejected", "no_trade", "no_setup"]
    issues: list[dict[str, Any]] = Field(default_factory=list)
    plan_validation: dict[str, Any] | None = None
    evidence_checked: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)


def validate_proposal(
    proposal: SignalProposal,
    *,
    evidence: Mapping[str, Any],
    risk: RiskConfig | None = None,
    atr_value: float | None = None,
    spread: float | None = None,
    contract: ContractSpec | Mapping[str, Any] | None = None,
    account: Mapping[str, Any] | None = None,
    min_evidence_refs: int = MIN_EVIDENCE_REFS,
) -> PublishDecision:
    issues: list[dict[str, Any]] = []
    known = set(evidence)
    proposal = proposal.model_copy(update={"evidence_refs": normalise_refs(proposal.evidence_refs, known)})
    missing = [ref for ref in proposal.evidence_refs if ref not in known and ref not in CONTEXT_REFS]
    checked = [
        ref
        for ref in proposal.evidence_refs
        if ref in known or ref in CONTEXT_REFS
    ]

    if missing:
        issues.append(
            {
                "code": "unknown_evidence",
                "message": f"Evidence reference(s) not produced by any engine: {', '.join(missing)}",
                "severity": "error",
            }
        )

    required_refs = 1 if proposal.side in {"NO_SETUP", "NO_TRADE"} else min_evidence_refs
    if len(checked) < required_refs:
        issues.append(
            {
                "code": "insufficient_evidence",
                "message": f"At least {required_refs} resolvable evidence reference(s) are required.",
                "severity": "error",
            }
        )

    if not proposal.invalidation:
        issues.append(
            {"code": "missing_invalidation", "message": "Invalidation conditions are required.", "severity": "error"}
        )

    if proposal.side in {"NO_SETUP", "NO_TRADE"}:
        accepted = not any(issue["severity"] == "error" for issue in issues)
        return PublishDecision(
            accepted=accepted,
            status="no_setup" if accepted else "rejected",
            issues=issues,
            evidence_checked=checked,
            missing_evidence=missing,
        )

    if proposal.entry is None or proposal.stop_loss is None or proposal.tp1 is None or proposal.tp2 is None:
        issues.append(
            {
                "code": "incomplete_plan",
                "message": "An actionable signal needs entry, stop loss, TP1 and TP2.",
                "severity": "error",
            }
        )
        return PublishDecision(
            accepted=False,
            status="rejected",
            issues=issues,
            evidence_checked=checked,
            missing_evidence=missing,
        )

    if proposal.side not in {"BUY", "SELL"}:
        # Unreachable: NO_SETUP returned above. Narrowed for the plan contract.
        raise ValueError(f"cannot price a {proposal.side} proposal")
    plan = TradingPlan(
        symbol=proposal.symbol,
        asset_class=proposal.asset_class,  # type: ignore[arg-type]
        timeframe=proposal.timeframe,  # type: ignore[arg-type]
        side=proposal.side,
        entry=proposal.entry,
        stop_loss=proposal.stop_loss,
        tp1=proposal.tp1,
        tp2=proposal.tp2,
        tp3=proposal.tp3,
        tp4=proposal.tp4,
        tp5=proposal.tp5,
        confidence=proposal.confidence,
        rationale=proposal.rationale,
        invalidation=proposal.invalidation,
        evidence_refs=proposal.evidence_refs,
    )
    try:
        validation: PlanValidation = validate_trading_plan(
            plan,
            risk=risk,
            atr_value=atr_value,
            spread=spread,
            contract=contract,
            account=account,
        )
    except Exception as exc:  # a malformed contract/account must not become a 500
        issues.append(
            {
                "code": "invalid_risk_input",
                "message": f"The supplied contract/account could not be validated: {exc}"[:300],
                "severity": "error",
            }
        )
        return PublishDecision(
            accepted=False,
            status="rejected",
            issues=issues,
            evidence_checked=checked,
            missing_evidence=missing,
        )
    issues.extend(
        {
            "code": issue.code,
            "message": issue.message,
            "severity": issue.severity,
        }
        for issue in validation.issues
    )
    rejected = any(issue["severity"] == "error" for issue in issues)
    return PublishDecision(
        accepted=not rejected,
        status="accepted" if not rejected else "rejected",
        issues=issues,
        plan_validation=validation.model_dump(),
        evidence_checked=checked,
        missing_evidence=missing,
    )


class SignalRejected(RuntimeError):
    def __init__(self, decision: PublishDecision) -> None:
        super().__init__("Signal rejected by deterministic validation.")
        self.decision = decision


class PublishGate:
    """The only path from an LLM proposal to a published signal."""

    def __init__(self, *, risk: RiskConfig | None = None, min_evidence_refs: int = MIN_EVIDENCE_REFS) -> None:
        self.risk = risk or RiskConfig()
        self.min_evidence_refs = min_evidence_refs

    def review(self, proposal: SignalProposal, **context: Any) -> PublishDecision:
        return validate_proposal(proposal, risk=self.risk, min_evidence_refs=self.min_evidence_refs, **context)

    def publish(self, proposal: SignalProposal, **context: Any) -> PublishDecision:
        decision = self.review(proposal, **context)
        if not decision.accepted:
            raise SignalRejected(decision)
        return decision
