"""The ONE orchestrator. Every strategy decision passes through here.

Pipeline (deterministic, in this order):

    1. MarketSnapshot      one immutable picture, closed bars only
    2. Regime              classify once, share the result
    3. Discovery           run each detector ONCE per snapshot
    4. Confluence          independent vs duplicate vs contradictory + resolution
    5. Setups              16 families propose priced plans (or are refused)
    6. Ranking             deterministic ordering of validated proposals
    7. Handoff             candidates for the existing 11-agent panel

Guarantees:

* **One execution id** derived from the snapshot fingerprint, so two runs on the
  same closed bars are reproducible and traceable.
* **Error isolation**: a failing stage is recorded and the cycle continues where it
  is safe to. A failing *critical* stage (snapshot/regime) ends in ``NO_SETUP``,
  never in an unvalidated trade.
* **No strategy can bypass this function.** There is no other entry point that
  produces a proposal.
* **No signal is published here.** The orchestrator ends at ranked candidates; the
  existing card engine and risk validator own publication.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.engines.strategies.confluence import ConfluenceOutcome, resolve
from app.engines.strategies.discovery import DiscoveryResult, discover
from app.engines.strategies.evidence import Evidence, MarketSnapshot, merge_evidence
from app.engines.strategies.families import detectors_for_families, trade_families
from app.engines.strategies.regime import RegimeRead, classify, compatibility_map
from app.engines.strategies.setups import Proposal, SetupsOutcome, build

VERSION = "1.0.0"

#: Whole-cycle budget. Checked between stages; a blow-out degrades to NO_SETUP
#: rather than returning a half-built plan.
DEFAULT_BUDGET_SECONDS = 25.0

STAGES = (
    "snapshot",
    "regime",
    "discovery",
    "confluence",
    "setups",
    "ranking",
)


@dataclass(slots=True)
class UnifiedOutcome:
    """The single result shape of one full intelligence cycle."""

    execution_id: str
    symbol: str
    timeframe: str
    decision: str  # BULLISH | BEARISH | NO_SETUP | CONFLICT | BLOCKED
    status: str  # OK | PARTIAL | DEGRADED | FAILED
    snapshot: MarketSnapshot | None = None
    regime: RegimeRead | None = None
    discovery: DiscoveryResult | None = None
    confluence: ConfluenceOutcome | None = None
    setups: SetupsOutcome | None = None
    evidence: list[Evidence] = field(default_factory=list)
    candidates: list[Proposal] = field(default_factory=list)
    #: Geometry-valid setups that only missed the publication floor. Never
    #: published and never ranked as candidates; shown as developing watchlist.
    watchlist: list[dict[str, Any]] = field(default_factory=list)
    families: list[dict[str, Any]] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)
    timings_ms: dict[str, float] = field(default_factory=dict)
    errors: list[dict[str, Any]] = field(default_factory=list)
    versions: dict[str, str] = field(default_factory=dict)
    #: Resolved risk profile + trading style this cycle was run under.
    profiles: dict[str, Any] = field(default_factory=dict)

    @property
    def top(self) -> Proposal | None:
        return self.candidates[0] if self.candidates else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "execution_id": self.execution_id,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "decision": self.decision,
            "status": self.status,
            "versions": self.versions,
            "profiles": self.profiles,
            "snapshot": self.snapshot.to_dict() if self.snapshot else None,
            "regime": (
                None
                if self.regime is None
                else {
                    "regime": self.regime.regime,
                    "direction": self.regime.direction,
                    "adx": self.regime.adx,
                    "atr": self.regime.atr_value,
                    "atr_percentile": self.regime.atr_percentile,
                    "volatility": self.regime.volatility,
                    "status": self.regime.status,
                }
            ),
            "discovery": self.discovery.to_dict() if self.discovery else None,
            "confluence": self.confluence.to_dict() if self.confluence else None,
            "setups": self.setups.to_dict() if self.setups else None,
            "evidence_summary": merge_evidence(self.evidence),
            "candidates": [c.to_dict() for c in self.candidates],
            "watchlist": self.watchlist,
            "families": self.families,
            "blockers": self.blockers,
            "trace": self.trace,
            "timings_ms": {k: round(v, 2) for k, v in self.timings_ms.items()},
            "errors": self.errors,
        }

    def panel_context(self) -> dict[str, Any]:
        """The compact, timestamp-aligned payload for the existing LLM panel.

        This does not replace the panel's own evidence gathering for engines it
        reads directly; it supplies the coordinated strategy verdict so the agents
        argue over *one* set of qualified candidates instead of inventing their own.
        """
        return {
            "execution_id": self.execution_id,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "data_status": self.snapshot.data_status if self.snapshot else "UNKNOWN",
            "snapshot_fingerprint": self.snapshot.fingerprint if self.snapshot else None,
            "regime": (
                {
                    "regime": self.regime.regime,
                    "volatility": self.regime.volatility,
                    "adx": self.regime.adx,
                }
                if self.regime
                else None
            ),
            "strategy_decision": self.decision,
            "confluence": (
                {
                    "outcome": self.confluence.outcome,
                    "net_bias": self.confluence.net_bias,
                    "votes": self.confluence.votes,
                    "independent": [f.strategy_id for f in self.confluence.independent],
                    "contradictions": [c.to_dict() for c in self.confluence.contradictions],
                }
                if self.confluence
                else None
            ),
            "candidates": [c.to_dict() for c in self.candidates[:5]],
            "watchlist": self.watchlist[:3],
            "blockers": self.blockers,
        }


def _execution_id(snapshot: MarketSnapshot, families: list[str]) -> str:
    payload = f"{snapshot.fingerprint}|{snapshot.timeframe}|{'/'.join(sorted(families))}|{VERSION}"
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def _reading_holders(finding: Any) -> list[str]:
    """Every strategy that reads the fact this finding reports.

    Confluence publishes **one finding per detector**, because two strategies on the
    same detector are one vote, not two. That dedupe must not decide *which family*
    gets to use the fact: `technical.trend` publishing a bullish channel break is a
    reading that `bo.donchian` (breakout) *and* `trend.donchian` (trend following)
    both take. Crediting only the first strategy left the other family with one
    confirmation fewer and silently refused a setup the detector had produced.

    So the finding is credited to every executable strategy that shares its detector
    **and** its concept — never to a strategy that reads a different concept from the
    same engine, and never across detectors.
    """
    credited = [finding.strategy_id]
    detector = getattr(finding, "detector", None)
    concept = getattr(finding, "concept", None)
    if not detector or not concept:
        return credited
    from app.engines.strategies.catalog import all_strategies

    for definition in all_strategies():
        if definition.id in credited or not definition.executable:
            continue
        if definition.detector == detector and concept in definition.concepts:
            credited.append(definition.id)
    return credited


def run_cycle(
    ctx: dict[str, Any],
    *,
    family_ids: list[str] | None = None,
    #: Restrict discovery to these strategies. Used by the strategy backtester, which
    #: must replay ONE strategy rather than the whole book on each bar.
    strategy_ids: list[str] | None = None,
    asset_class: str | None = None,
    budget_seconds: float = DEFAULT_BUDGET_SECONDS,
    run_detector: Callable[[str, dict[str, Any]], Any] | None = None,
    now_ms: int | None = None,
    per_detector_seconds: float | None = None,
    account: dict[str, Any] | None = None,
    contract: dict[str, Any] | None = None,
    family_reliability: dict[str, float] | None = None,
    min_score: float | None = None,
    profile: str | None = None,
    style: str | None = None,
) -> UnifiedOutcome:
    """Run the entire unified pipeline once for one instrument/timeframe."""
    started = time.monotonic()
    from app.engines.strategies.profiles import combined, get_profile, get_style, style_supports

    risk_profile = get_profile(profile)
    trade_style = get_style(style)
    chosen_families = family_ids or [f.id for f in trade_families()]
    style_timeframe_ok = style_supports(trade_style, str(ctx.get("timeframe", "")))
    outcome = UnifiedOutcome(
        execution_id="pending",
        symbol=str(ctx.get("symbol", "")),
        timeframe=str(ctx.get("timeframe", "")),
        decision="NO_SETUP",
        status="OK",
        versions={"orchestrator": VERSION},
    )

    outcome.profiles = combined(profile, style)

    if not style_timeframe_ok:
        outcome.decision = "NO_SETUP"
        outcome.blockers.append(
            f"{trade_style.label} does not trade {ctx.get('timeframe')}; "
            f"it trades {', '.join(trade_style.timeframes)}"
        )
        outcome.trace.append(
            f"style gate: {trade_style.id} rejects timeframe {ctx.get('timeframe')}"
        )
        outcome.status = "OK"
        return outcome

    def stage(name: str, fn: Callable[[], Any]) -> tuple[bool, Any]:
        """Run one stage with isolation + budget accounting."""
        if (time.monotonic() - started) > budget_seconds:
            outcome.errors.append({"stage": name, "error": "budget_exhausted"})
            return False, None
        begin = time.monotonic()
        try:
            value = fn()
        except Exception as exc:  # isolation: one stage cannot kill the cycle
            outcome.errors.append(
                {"stage": name, "error": f"{type(exc).__name__}: {exc}"}
            )
            outcome.status = "DEGRADED"
            return False, None
        finally:
            outcome.timings_ms[name] = (time.monotonic() - begin) * 1000
        return True, value

    # -- 1. snapshot -------------------------------------------------------
    def _snapshot() -> MarketSnapshot:
        context = dict(ctx)
        if asset_class:
            context["asset_class"] = asset_class
        if now_ms is not None:
            context.setdefault("as_of_ms", now_ms)
        return MarketSnapshot.from_context(context)

    ok, snapshot = stage("snapshot", _snapshot)
    if not ok or snapshot is None:
        outcome.status = "FAILED"
        outcome.decision = "BLOCKED"
        outcome.blockers.append(
            "no valid market snapshot (empty or non-closed bars); refusing to analyse"
        )
        outcome.trace.append("critical stage failed: snapshot")
        return outcome

    outcome.snapshot = snapshot
    outcome.execution_id = _execution_id(snapshot, chosen_families)
    outcome.trace.append(
        f"snapshot {snapshot.symbol} {snapshot.timeframe}: {len(snapshot.candles)} closed bars "
        f"({snapshot.data_status}, fingerprint {snapshot.fingerprint})"
    )
    if not snapshot.is_fresh:
        outcome.blockers.append(f"market data is {snapshot.data_status}")

    # -- 2. regime ---------------------------------------------------------
    ok, regime = stage("regime", lambda: classify(snapshot))
    if ok and regime is not None:
        outcome.regime = regime
        outcome.trace.append(
            f"regime {regime.regime} ({regime.status}), volatility {regime.volatility}"
        )
    else:
        outcome.status = "DEGRADED"
        outcome.blockers.append("regime unavailable; family appropriateness unknown")

    # -- 3. discovery ------------------------------------------------------
    def _discover() -> DiscoveryResult:
        kwargs: dict[str, Any] = {
            "family_ids": chosen_families,
            "strategy_ids": strategy_ids,
            "run": run_detector,
        }
        if per_detector_seconds is not None:
            kwargs["per_detector_seconds"] = per_detector_seconds
            kwargs["budget_seconds"] = max(1.0, budget_seconds)
        return discover(snapshot, **kwargs)

    ok, discovery = stage("discovery", _discover)
    if ok and discovery is not None:
        outcome.discovery = discovery
        outcome.evidence = discovery.evidence
        counts = discovery.scan_meta.get("counts", {})
        outcome.trace.append(
            f"discovery: {discovery.scan_meta.get('strategies_evaluated', 0)} strategies, "
            f"{counts.get('CONFIRMED', 0)} confirmed / {counts.get('DETECTED', 0)} detected"
        )
        if discovery.scan_meta.get("detectors_failed"):
            outcome.status = "PARTIAL"
    else:
        outcome.status = "DEGRADED"
        outcome.blockers.append("discovery failed; no strategy evidence was produced")

    findings = discovery.findings() if discovery else []

    def _mtf_bias() -> str | None:
        """Direction of the higher timeframe, when the panel actually measured one."""
        votes = {"BULLISH": 0, "BEARISH": 0}
        for item in outcome.evidence:
            if item.component_id not in {"mtf.multi_timeframe", "trend.mtf_alignment"}:
                continue
            if item.status != "OK" or item.bias not in votes:
                continue
            votes[item.bias] += 1
        bull, bear = votes["BULLISH"], votes["BEARISH"]
        if bull > bear:
            return "BULLISH"
        if bear > bull:
            return "BEARISH"
        return None

    mtf_bias = _mtf_bias()
    if mtf_bias:
        outcome.trace.append(f"higher-timeframe bias: {mtf_bias}")

    # -- 4. confluence -----------------------------------------------------
    def _confluence() -> ConfluenceOutcome:
        return resolve(
            findings,
            snapshot=snapshot,
            regime=outcome.regime,
            evidence=outcome.evidence,
        )

    ok, confluence = stage("confluence", _confluence)
    if ok and confluence is not None:
        outcome.confluence = confluence
        outcome.decision = confluence.outcome
        outcome.blockers.extend(b for b in confluence.blockers if b not in outcome.blockers)
        outcome.trace.extend(confluence.trace)
    else:
        outcome.status = "DEGRADED"
        outcome.decision = "BLOCKED"
        outcome.blockers.append("confluence failed; refusing to pick a side")

    # -- 5. setups ---------------------------------------------------------
    confirmations: dict[str, list[str]] = {}
    confirmed: dict[str, list[str]] = {}
    strategies_by_family: dict[str, list[str]] = {}
    for finding in (confluence.independent if confluence else []):
        for strategy_id in _reading_holders(finding):
            from app.engines.strategies.families import family_for_strategy

            family = family_for_strategy(strategy_id)
            if family is None:
                continue
            if strategy_id not in confirmations.setdefault(family.id, []):
                confirmations[family.id].append(strategy_id)
            strategies_by_family.setdefault(family.id, []).append(strategy_id)
            if getattr(finding, "status", None) == "CONFIRMED":
                confirmed.setdefault(family.id, []).append(strategy_id)

    def _setups() -> SetupsOutcome:
        if outcome.regime is None:
            raise RuntimeError("regime is required to build setups")
        votes = confluence.votes if confluence else {"BULLISH": 0, "BEARISH": 0}
        return build(
            snapshot,
            outcome.regime,
            bias_votes=votes,
            family_ids=chosen_families,
            confirmations_by_family=confirmations,
            confirmed_by_family=confirmed,
            min_score=min_score,
            profile=risk_profile,
            style=trade_style,
            strategies_by_family=strategies_by_family,
            account=account,
            contract=contract,
            mtf_bias=mtf_bias,
            family_reliability=family_reliability,
        )

    ok, setups = stage("setups", _setups)
    if ok and setups is not None:
        outcome.setups = setups
        outcome.candidates = setups.ranked()
        outcome.watchlist = [p.to_dict() for p in setups.watchlist()]
        outcome.trace.append(
            f"setups: {len(outcome.candidates)} validated proposal(s), "
            f"{len(setups.rejections)} family refusal(s)"
            + (f", {len(outcome.watchlist)} developing watchlist item(s)" if outcome.watchlist else "")
        )
    else:
        if outcome.status == "OK":
            outcome.status = "PARTIAL"
        outcome.trace.append("setups stage did not produce proposals")

    # -- 6. ranking + final decision ---------------------------------------
    def _rank() -> list[Proposal]:
        return sorted(outcome.candidates, key=lambda p: (-p.score, p.family_id))[:3]

    ok, ranked = stage("ranking", _rank)
    if ok and ranked is not None:
        outcome.candidates = ranked

    if outcome.regime is not None:
        compat = compatibility_map(outcome.regime)
        outcome.families = [
            {
                "family_id": f.id,
                "name": f.name,
                "confirmations": len(confirmations.get(f.id, [])),
                "compatible": compat[f.id].compatible,
                "reason": compat[f.id].reason,
                "proposed": any(p.family_id == f.id for p in outcome.candidates),
            }
            for f in trade_families()
        ]

    if not outcome.candidates:
        # A blocked cycle keeps its BLOCKED label so the UI can say why.
        if outcome.blockers and outcome.decision in {"BULLISH", "BEARISH"}:
            outcome.decision = "BLOCKED"
        elif outcome.decision in {"BULLISH", "BEARISH"}:
            outcome.decision = "NO_SETUP"
            outcome.trace.append(
                "bias existed but no family produced a validated plan; reporting NO_SETUP"
                + (f" ({len(outcome.watchlist)} developing setup(s) below the floor)" if outcome.watchlist else "")
            )
    else:
        outcome.decision = outcome.candidates[0].side
        if outcome.status == "OK" and outcome.blockers:
            outcome.status = "PARTIAL"

    outcome.timings_ms["total"] = (time.monotonic() - started) * 1000
    outcome.trace.append(
        f"cycle finished in {outcome.timings_ms['total']:.0f} ms with decision {outcome.decision}"
    )
    return outcome


def detectors_required(family_ids: list[str] | None = None) -> list[str]:
    """Public helper: exactly which engines this cycle will need."""
    return detectors_for_families(family_ids)
