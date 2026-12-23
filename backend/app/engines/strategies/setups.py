"""Setup models — one per strategy family, normalised to a single proposal shape.

The boundary this module respects:

* A **strategy** says *what it sees* (an :class:`~app.engines.strategies.evidence.Evidence`).
* A **family setup** says *what the trade would be*: entry, stop, TP1, TP2, expiry
  and the conditions under which it must be refused.
* The **risk validator** (:func:`app.engines.risk.validate_trading_plan`) is the only
  thing allowed to call a plan valid. Nothing here invents a second risk model; it
  *proposes* and then hands the plan to the authority.

Levels are derived from real inputs only: the snapshot's last closed close, the
real ATR(14) from :mod:`app.engines.strategies.regime`, the desk's existing
``engine.stop_band()`` clamp, and the R multiples declared per family. There is no
random number, no "+37 pips looks nice", and no fabricated structural level.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.engines.strategies.confluence import quorum_for
from app.engines.strategies.evidence import MarketSnapshot
from app.engines.strategies.families import FamilyDef, get_family, trade_families
from app.engines.strategies.regime import RegimeRead, compatible

VERSION = "1.1.0"

#: Mirror of the desk's existing floor (``RiskConfig.min_reward_risk``).
MIN_RR = 1.35

#: ATR may not exceed this multiple of its own recent median before entries are
#: refused. Above it the market is in a cascade, not a trend.
MAX_VOLATILITY_RATIO = 2.5

#: Families that may trade a TRANSITIONAL tape when, and only when, the rest of the
#: tape strongly agrees. Transitional means "between states", so neither the trend
#: families nor the range families can claim the regime on their own.
TRANSITIONAL_TOLERANT: frozenset[str] = frozenset({"trend_following", "smc", "breakout"})

#: How far (in ATR) entry may sit from the 20-EMA before the trade is a chase.
#: Four ATR from the mean is not a trend entry any more, it is a late one. Trends
#: legitimately run 2–3 ATR extended, so the *score* starts penalising at
#: :data:`EXTENSION_SCALE` while only the extreme is refused outright.
MAX_EXTENSION_ATR = 4.0
EXTENSION_SCALE = 2.5

#: Spread may consume at most this share of the risked distance. Above it the
#: edge is being paid to the broker, not to the trader.
MAX_SPREAD_R = 0.12

#: Publication floor. A validated setup whose blended score is below this is not
#: published: "the least bad of a weak set" is not a signal.
MIN_SCORE = 0.55

#: Detectors that describe *structure* — where price actually turned or where a level
#: sits. Indicator agreement alone can no longer qualify a setup.
STRUCTURE_DETECTORS: frozenset[str] = frozenset(
    {
        "structure.market_structure",
        "smc.zones",
        "ict.liquidity",
        "levels.support_resistance",
        "levels.pivots",
        "snr.confluence",
        "wyckoff.phase",
    }
)

#: Bars a proposal stays live for, per timeframe. Chosen so a setup expires before
#: the evidence that produced it can plausibly go stale.
EXPIRY_BARS: dict[str, int] = {
    "1m": 15,
    "5m": 12,
    "15m": 8,
    "30m": 6,
    "1h": 5,
    "4h": 4,
    "1d": 3,
    "1w": 2,
}


@dataclass(frozen=True, slots=True)
class SetupSpec:
    """How one family turns evidence into a priced proposal."""

    family_id: str
    #: ATR multiple for the initial stop, before the desk band clamps it.
    stop_atr: float
    #: Target 1 / target 2 as multiples of the (clamped) stop distance.
    tp1_r: float
    tp2_r: float
    #: Independent confirmations this family demands before it will propose.
    min_confirmations: int = 2
    #: The family trades with the regime (continuation) or against it (reversion).
    mode: str = "continuation"
    #: Require at least one structural confirmation (structure / SMC / ICT / levels),
    #: not just correlated indicators. Two oscillators agreeing is not a setup.
    requires_structure: bool = True
    #: Honest note shown next to the setup.
    note: str = ""


#: One spec per trade family. Multiples are conventional ATR/R structures, not
#: fitted numbers, and every one is visible to the panel and the operator.
SPECS: dict[str, SetupSpec] = {
    "trend_following": SetupSpec(
        "trend_following", stop_atr=1.5, tp1_r=1.5, tp2_r=3.0, mode="continuation",
        note="Pullback entry in an established trend; wrong if the trend structure breaks.",
    ),
    "trend_reversal": SetupSpec(
        "trend_reversal", stop_atr=1.8, tp1_r=1.4, tp2_r=2.8, min_confirmations=3,
        mode="reversion",
        note="Fades an exhausted move; the higher confirmation bar reflects the risk of catching a knife.",
    ),
    "breakout": SetupSpec(
        "breakout", stop_atr=1.6, tp1_r=1.5, tp2_r=3.0, mode="continuation",
        note="Acceptance beyond a boundary; a close back inside invalidates it.",
    ),
    "ict": SetupSpec(
        "ict", stop_atr=1.5, tp1_r=1.6, tp2_r=3.2, mode="continuation",
        note="Liquidity/OTE narrative; invalidation is the swept level, not a round number.",
    ),
    "smc": SetupSpec(
        "smc", stop_atr=1.5, tp1_r=1.6, tp2_r=3.2, mode="continuation",
        note="Displacement-validated zone entry; a close through the zone kills it.",
    ),
    "price_action": SetupSpec(
        "price_action", stop_atr=1.4, tp1_r=1.5, tp2_r=2.8, mode="continuation",
        note="Candle geometry; entry is only valid after the pattern bar closes.",
    ),
    "snr": SetupSpec(
        "snr", stop_atr=1.4, tp1_r=1.4, tp2_r=2.6, mode="reversion",
        note="Reaction at a horizontal level; a close beyond it converts support to resistance.",
    ),
    "liquidity": SetupSpec(
        "liquidity", stop_atr=1.6, tp1_r=1.6, tp2_r=3.0, min_confirmations=3, mode="reversion",
        note="Requires a genuine sweep plus a reclaim; a stop hunt without reclaim is not a setup.",
    ),
    "range_mean_reversion": SetupSpec(
        "range_mean_reversion", stop_atr=1.5, tp1_r=1.2, tp2_r=2.2, mode="reversion",
        note="Fades extension toward a mean; structurally wrong in a strong trend.",
    ),
    "momentum": SetupSpec(
        "momentum", stop_atr=1.5, tp1_r=1.5, tp2_r=2.9, mode="continuation",
        note="Acceleration continuation; an exhausted extreme is a rejection, not a confirmation.",
    ),
    "volatility": SetupSpec(
        "volatility", stop_atr=2.0, tp1_r=1.5, tp2_r=3.0, min_confirmations=2,
        note="Volatility expansion trade; the wider stop reflects the expansion itself.",
    ),
    "volume_orderflow": SetupSpec(
        "volume_orderflow", stop_atr=1.6, tp1_r=1.5, tp2_r=2.8, mode="continuation",
        note="Participation-backed move; proxies are labelled proxies, never real order flow.",
    ),
    "session": SetupSpec(
        "session", stop_atr=1.4, tp1_r=1.5, tp2_r=2.8, mode="continuation",
        note="Clock-driven setup; expires with the session, not with the daily close.",
    ),
    "harmonic_patterns": SetupSpec(
        "harmonic_patterns", stop_atr=1.7, tp1_r=1.5, tp2_r=3.0, min_confirmations=2,
        mode="reversion",
        note="Measured geometry; invalidation is beyond X (the pattern's own failure point).",
    ),
    "quant_statistical": SetupSpec(
        "quant_statistical", stop_atr=1.8, tp1_r=1.3, tp2_r=2.4, min_confirmations=2,
        note="Statistical context; correlation is not causation and the stop assumes mean reversion.",
    ),
    "advanced_snr": SetupSpec(
        "advanced_snr", stop_atr=1.4, tp1_r=1.4, tp2_r=2.6, min_confirmations=3, mode="reversion",
        note="Multi-source confluence; three independent sources are required to avoid re-labelling one level.",
    ),
}


@dataclass(slots=True)
class Proposal:
    """A priced, provisional trade. Not a signal and not a card."""

    family_id: str
    family_name: str
    side: str  # BUY | SELL
    entry: float
    stop_loss: float
    tp1: float
    tp2: float
    reward_risk: float
    expiry_bars: int
    confirmations: list[str] = field(default_factory=list)
    invalidations: list[str] = field(default_factory=list)
    rejections: list[str] = field(default_factory=list)
    strategies: list[str] = field(default_factory=list)
    note: str = ""
    structural: bool = False
    atr: float | None = None
    regime: str | None = None
    stopped_by_band: bool = False
    validated: bool = False
    validation_issues: list[str] = field(default_factory=list)
    #: Position sizing from the supplied account + contract specs. ``None`` when the
    #: caller did not supply them; never guessed.
    sizing: dict[str, Any] | None = None
    #: 0..1 ranking score, built from independent confirmations and data quality.
    score: float = 0.0
    #: Letter grade derived from the score (A+ / A / B / C); display only.
    grade: str = ""
    #: The score's factor breakdown, so ranking is inspectable rather than magic.
    factors: dict[str, Any] = field(default_factory=dict)
    #: Full five-target ladder (tp3..tp5 added after the original two).
    tp3: float = 0.0
    tp4: float = 0.0
    tp5: float = 0.0

    @property
    def key(self) -> str:
        return f"{self.family_id}:{self.side}"

    @property
    def stop_distance(self) -> float:
        return abs(self.entry - self.stop_loss)

    @property
    def canonical_key(self) -> str:
        """A stable label for the trade this proposal describes.

        ``BUY@1.0842`` is the same trade whether a trend family or a momentum
        family found it, so the key is direction plus entry, not family.
        """
        return f"{self.side}@{self.entry:.5f}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "family_id": self.family_id,
            "family_name": self.family_name,
            "side": self.side,
            "entry": round(self.entry, 6),
            "stop_loss": round(self.stop_loss, 6),
            "tp1": round(self.tp1, 6),
            "tp2": round(self.tp2, 6),
            "tp3": round(self.tp3, 6),
            "tp4": round(self.tp4, 6),
            "tp5": round(self.tp5, 6),
            "reward_risk": round(self.reward_risk, 3),
            "expiry_bars": self.expiry_bars,
            "confirmations": list(self.confirmations),
            "invalidations": list(self.invalidations),
            "rejections": list(self.rejections),
            "strategies": list(self.strategies),
            "note": self.note,
            "structural": self.structural,
            "atr": None if self.atr is None else round(self.atr, 6),
            "regime": self.regime,
            "stopped_by_band": self.stopped_by_band,
            "validated": self.validated,
            "validation_issues": list(self.validation_issues),
            "sizing": self.sizing,
            "score": round(self.score, 4),
            "grade": self.grade or grade_for(self.score),
            "factors": dict(self.factors),
            "version": VERSION,
        }


@dataclass(slots=True)
class SetupsOutcome:
    proposals: list[Proposal] = field(default_factory=list)
    rejections: list[dict[str, Any]] = field(default_factory=list)
    #: Validated setups that only missed the publication floor. Never published;
    #: surfaced so a strong developing setup is visible instead of silently gone.
    near_misses: list[Proposal] = field(default_factory=list)

    def ranked(self) -> list[Proposal]:
        return sorted(self.proposals, key=lambda p: (-p.score, p.family_id))

    def watchlist(self, limit: int = 5) -> list[Proposal]:
        return sorted(self.near_misses, key=lambda p: (-p.score, p.family_id))[:limit]

    def to_dict(self) -> dict[str, Any]:
        return {
            "proposed": len(self.proposals),
            "rejected": len(self.rejections),
            "proposals": [p.to_dict() for p in self.ranked()],
            "watchlist": [p.to_dict() for p in self.watchlist()],
            "rejections": self.rejections,
        }


def _reject(
    outcome: SetupsOutcome, family: FamilyDef, reason: str, detail: str = ""
) -> None:
    outcome.rejections.append(
        {"family_id": family.id, "family_name": family.name, "reason": reason, "detail": detail}
    )


def _stop_band(symbol: str, price: float) -> tuple[float, float]:
    """Delegate the desk's existing clamp; never reinvent the band here."""
    from app.services.engine import stop_band

    return stop_band(symbol, price)


def _has_structure(confirmations: list[str]) -> bool:
    """True when at least one confirmation comes from a structural detector."""
    from app.engines.strategies.catalog import get_strategy

    for strategy_id in confirmations:
        definition = get_strategy(strategy_id)
        if definition is not None and definition.detector in STRUCTURE_DETECTORS:
            return True
    return False


def _extension_atr(
    candles: tuple[tuple[int, float, float, float, float, float], ...],
    atr: float,
) -> float | None:
    """Distance from the 20-EMA in ATR — how far the entry is chasing the mean.

    Every family here enters at market. On a bar that is already 3 ATR from its own
    mean, the stop is far away and the reward is ahead of a pullback that has not
    happened yet. ``None`` when there is not enough history to compute an EMA.
    """
    if atr <= 0 or len(candles) < 25:
        return None
    closes = [bar[4] for bar in candles[-60:]]
    k = 2.0 / 21.0
    ema = closes[0]
    for price in closes[1:]:
        ema = price * k + ema * (1.0 - k)
    return abs(candles[-1][4] - ema) / atr


def _volatility_spike(
    candles: tuple[tuple[int, float, float, float, float, float], ...],
) -> float | None:
    """Current ATR as a multiple of its own recent median.

    A liquidation cascade triples ATR for a few bars. Stops and targets sized from
    that candle are fiction, and every oscillator screams at once — which is
    exactly when the desk used to take its worst trades. ``None`` when there are
    too few bars to say anything.
    """
    if len(candles) < 60:
        return None
    ranges: list[float] = []
    previous_close = candles[0][4]
    for bar in candles[-120:]:
        high, low = bar[2], bar[3]
        ranges.append(max(high - low, abs(high - previous_close), abs(low - previous_close)))
        previous_close = bar[4]
    if len(ranges) < 60:
        return None
    ordered = sorted(ranges)
    median = ordered[len(ordered) // 2]
    if median <= 0:
        return None
    recent = sum(ranges[-14:]) / 14
    return recent / median


def _reliability_for(table: dict[str, Any] | None, family_id: str, regime: str) -> float:
    """Measured family weight, preferring the record from this regime.

    Accepts either a flat ``{family: weight}`` map (the old shape) or a nested one
    carrying per-regime weights. A family with no record stays neutral.
    """
    if not table:
        return 0.5
    entry = table.get(family_id)
    if entry is None:
        return 0.5
    if isinstance(entry, dict):
        for key in (regime, "all", "ALL"):
            value = entry.get(key)
            if value is not None:
                try:
                    return float(value)
                except (TypeError, ValueError):
                    continue
        return 0.5
    try:
        return float(entry)
    except (TypeError, ValueError):
        return 0.5


def grade_for(score: float) -> str:
    """Letter grade for a 0..1 blended quality score (display, not a new gate)."""
    if score >= 0.85:
        return "A+"
    if score >= 0.75:
        return "A"
    if score >= 0.65:
        return "B"
    return "C"


def conviction_for(score: float) -> str:
    """Desk conviction label for a validated proposal score."""
    if score >= 0.80:
        return "HIGH"
    if score >= 0.68:
        return "MEDIUM"
    return "LOW"


#: Consensus may add at most +0.05, opposing evidence may subtract at most -0.05.
CONSENSUS_BONUS = 0.05
CONFLICT_PENALTY = 0.05


def _score_factors(
    confirmations: int,
    spec: SetupSpec,
    snapshot: MarketSnapshot,
    rr: float,
    *,
    structural: bool,
    reliability: float,
    cost_r: float | None = None,
    extension_atr: float | None = None,
    spread_ceiling: float = MAX_SPREAD_R,
    extension_ceiling: float = EXTENSION_SCALE,
    consensus: float = 0.5,
    opposition_ratio: float = 0.0,
) -> dict[str, float]:
    """Every component of the ranking score, kept separate for audit and tuning."""
    evidence = min(1.0, confirmations / max(1, spec.min_confirmations + 1))
    quality = 1.0 if snapshot.data_status == "LIVE" else 0.85 if snapshot.data_status == "DELAYED" else 0.5
    payoff = min(1.0, max(0.0, (rr - MIN_RR) / (3.0 - MIN_RR)))
    structure = 1.0 if structural else 0.0
    cost = 1.0 if cost_r is None else max(0.0, 1.0 - (cost_r / max(spread_ceiling, 1e-9)))
    entry = (
        0.75
        if extension_atr is None
        else max(0.0, 1.0 - (extension_atr / max(extension_ceiling, 1e-9)))
    )
    return {
        "evidence": round(min(1.0, max(0.0, evidence)), 4),
        "quality": round(quality, 4),
        "reliability": round(max(0.0, min(1.0, reliability)), 4),
        "structure": round(structure, 4),
        "payoff": round(payoff, 4),
        "cost": round(cost, 4),
        "entry": round(entry, 4),
        "consensus": round(max(0.0, min(1.0, consensus)), 4),
        "opposition_ratio": round(max(0.0, min(1.0, opposition_ratio)), 4),
    }


def _blend(factors: dict[str, float]) -> float:
    base = (
        0.32 * factors["evidence"]
        + 0.16 * factors["quality"]
        + 0.16 * factors["reliability"]
        + 0.09 * factors["structure"]
        + 0.09 * factors["payoff"]
        + 0.09 * factors["cost"]
        + 0.09 * factors["entry"]
    )
    base += CONSENSUS_BONUS * factors["consensus"]
    base -= CONFLICT_PENALTY * factors["opposition_ratio"]
    return round(min(1.0, max(0.0, base)), 4)


def _score(
    confirmations: int,
    spec: SetupSpec,
    snapshot: MarketSnapshot,
    rr: float,
    *,
    structural: bool,
    reliability: float,
    cost_r: float | None = None,
    extension_atr: float | None = None,
    spread_ceiling: float = MAX_SPREAD_R,
    extension_ceiling: float = EXTENSION_SCALE,
    consensus: float = 0.5,
    opposition_ratio: float = 0.0,
) -> float:
    """Blend of evidence volume, data quality, observed edge, payoff and tape agreement.

    Reliability is the family's *measured* record (shrunk toward neutral at low
    sample size by :mod:`app.engines.strategies.reliability`), so a family that has actually
    worked ranks above one that merely produced more confirmations. Consensus adds
    at most +0.05 and opposing evidence subtracts at most -0.05, so a broad tape
    can promote a sound setup without letting a weak setup clear the floor.
    """
    factors = _score_factors(
        confirmations,
        spec,
        snapshot,
        rr,
        structural=structural,
        reliability=reliability,
        cost_r=cost_r,
        extension_atr=extension_atr,
        spread_ceiling=spread_ceiling,
        extension_ceiling=extension_ceiling,
        consensus=consensus,
        opposition_ratio=opposition_ratio,
    )
    return _blend(factors)

def build(
    snapshot: MarketSnapshot,
    regime: RegimeRead,
    *,
    bias_votes: dict[str, int],
    family_ids: list[str] | None = None,
    confirmations_by_family: dict[str, list[str]] | None = None,
    confirmed_by_family: dict[str, list[str]] | None = None,
    min_score: float | None = None,
    profile: Any | None = None,
    style: Any | None = None,
    strategies_by_family: dict[str, list[str]] | None = None,
    account: dict[str, Any] | None = None,
    contract: dict[str, Any] | None = None,
    mtf_bias: str | None = None,
    family_reliability: dict[str, float] | None = None,
) -> SetupsOutcome:
    """Turn one bias + regime into at most one proposal per family.

    ``bias_votes`` is the confluence vote count (independent confirmations), so a
    family only proposes when the *evidence* supports it — not merely because a
    detector exists.
    """
    outcome = SetupsOutcome()
    confirmations_by_family = confirmations_by_family or {}
    strategies_by_family = strategies_by_family or {}

    side = "BUY" if bias_votes.get("BULLISH", 0) > bias_votes.get("BEARISH", 0) else (
        "SELL" if bias_votes.get("BEARISH", 0) > bias_votes.get("BULLISH", 0) else None
    )
    families = (
        [get_family(fid) for fid in family_ids]
        if family_ids
        else list(trade_families())
    )
    families = [f for f in families if f is not None]

    from app.engines.strategies.profiles import get_profile, get_style

    risk = profile if profile is not None else get_profile(None)
    horizon = style if style is not None else get_style(None)
    if min_score is None:
        min_score = risk.min_score

    if side is None:
        for family in families:
            _reject(outcome, family, "no_directional_bias", "confluence has no leading side")
        return outcome

    if not snapshot.is_fresh:
        for family in families:
            _reject(
                outcome,
                family,
                "stale_data",
                f"market data is {snapshot.data_status}; a setup cannot be confirmed on it",
            )
        return outcome

    # Votes are keyed BULLISH/BEARISH while a side is BUY/SELL; one translation,
    # computed once, so the tape strength is never read from the wrong key.
    side_votes = bias_votes.get("BULLISH" if side == "BUY" else "BEARISH", 0)
    opposing_votes = bias_votes.get("BEARISH" if side == "BUY" else "BULLISH", 0)
    tape_quorum = quorum_for(regime)
    strong_tape = side_votes >= tape_quorum + 2
    total_votes = side_votes + opposing_votes
    # Breadth of agreement on this side (0..1), and how much evidence disagrees.
    consensus = min(1.0, side_votes / max(1, tape_quorum + 2))
    opposition_ratio = (opposing_votes / total_votes) if total_votes > 0 else 0.0

    atr_value = regime.atr_value
    if atr_value is None or atr_value <= 0:
        for family in families:
            _reject(
                outcome,
                family,
                "no_atr",
                "ATR(14) is unavailable, so no defensible stop distance exists",
            )
        return outcome

    entry = snapshot.last_close
    band_low, band_high = _stop_band(snapshot.symbol, entry)

    for family in families:
        spec = SPECS.get(family.id)
        if spec is None:
            _reject(outcome, family, "no_setup_spec", "family has no setup model registered")
            continue

        compat = compatible(family, regime)
        # TRANSITIONAL: a trend family may act, but only under the strong-tape rule
        # checked below, and only if it brings structure.
        if (
            not compat.compatible
            and regime.regime == "TRANSITIONAL"
            and family.id in TRANSITIONAL_TOLERANT
            and strong_tape
        ):
            compat = type(compat)(
                compat.family_id,
                True,
                f"TRANSITIONAL tolerated for {family.id} under a quorum+1 tape",
            )
        if not compat.compatible:
            _reject(outcome, family, "regime_incompatible", compat.reason)
            continue

        if spec.mode == "reversion" and regime.regime in {"TRENDING_UP", "TRENDING_DOWN"}:
            _reject(
                outcome,
                family,
                "regime_incompatible",
                f"mean-reversion family inside {regime.regime}; the trend would run it over",
            )
            continue

        confirmations = confirmations_by_family.get(family.id, [])

        # How many confirmations does *this* family need?
        #
        # The confluence quorum already proves that several independent readings
        # agree on a side. Demanding two confirmations *per family* on top of that
        # asks the same question twice, and it was why a tape with seven agreeing
        # votes produced nothing: each family held one vote and every family wanted
        # two. A tape that clears the quorum by a full extra vote buys a family the
        # right to enter on one structural confirmation — but never without
        # structure, and never on a bare quorum.
        # A single confirmation only buys a trade when it is *confirmed* structure
        # (a status the detector earned), not a merely detected hint.
        confirmed_here = set((confirmed_by_family or {}).get(family.id, []))
        earned = any(sid in confirmed_here for sid in confirmations)
        required = spec.min_confirmations
        if strong_tape and earned and spec.min_confirmations > 1 and _has_structure(confirmations):
            required = spec.min_confirmations - 1
        if len(confirmations) < required:
            _reject(
                outcome,
                family,
                "insufficient_confirmation",
                f"{len(confirmations)} independent confirmation(s); {required} required"
                + (" (quorum+1 tape, structure held)" if required < spec.min_confirmations else ""),
            )
            continue

        structural = _has_structure(confirmations)
        # Structure is required, but a genuinely broad agreement can stand in for it:
        # three independent readings across different detectors is more than "two
        # oscillators agree". Thin, indicator-only agreement is still refused.
        broad = len(confirmations) >= spec.min_confirmations + 1
        if spec.requires_structure and not structural and not broad:
            _reject(
                outcome,
                family,
                "no_structural_evidence",
                "confirmations came only from indicators; structure/SMC/levels must agree "
                f"(or {spec.min_confirmations + 1}+ independent confirmations are needed)",
            )
            continue

        # A higher timeframe leaning the other way is the most common way a good
        # lower-timeframe setup fails. Continuation families must not fight it.
        side_bias = "BULLISH" if side == "BUY" else "BEARISH"
        if (
            spec.mode == "continuation"
            and mtf_bias in {"BULLISH", "BEARISH"}
            and mtf_bias != side_bias
        ):
            _reject(
                outcome,
                family,
                "higher_timeframe_conflict",
                f"higher timeframe leans {mtf_bias} while this setup is {side}",
            )
            continue

        raw_distance = atr_value * spec.stop_atr * horizon.stop_scale
        distance = min(max(raw_distance, band_low), band_high)
        clamped = abs(distance - raw_distance) > 1e-9

        from app.engines.strategies.profiles import STYLE_TARGET_LADDER

        ladder = STYLE_TARGET_LADDER.get(horizon.id, STYLE_TARGET_LADDER["intraday"])
        if side == "BUY":
            stop_loss = entry - distance
            tp1, tp2, tp3, tp4, tp5 = (entry + distance * mult for mult in ladder)
        else:
            stop_loss = entry + distance
            tp1, tp2, tp3, tp4, tp5 = (entry - distance * mult for mult in ladder)

        if min(stop_loss, tp1, tp2, tp3, tp4, tp5) <= 0:
            _reject(outcome, family, "invalid_levels", "a computed level is non-positive")
            continue

        # Headline reward:risk is the runner target (TP5) in R.
        reward_risk = round(abs(tp5 - entry) / abs(entry - stop_loss), 4)

        # A cascade is not a trend: refuse entries while volatility is spiking.
        spike = _volatility_spike(snapshot.candles)
        if spike is not None and spike > risk.volatility_ceiling:
            _reject(
                outcome,
                family,
                "volatility_spike",
                f"ATR is {spike:.1f}x its recent median (ceiling {risk.volatility_ceiling}x); "
                "stops and targets sized on a cascade are fiction",
            )
            continue

        # Entering far from the mean is chasing: the stop is wide, the pullback has
        # not happened yet, and the confirmation was already priced in.
        extension = _extension_atr(snapshot.candles, atr_value)
        # Continuation modes enter in the direction of the extension, so chasing is
        # their failure mode. Reversion modes are far from the mean by design.
        if (
            spec.mode == "continuation"
            and extension is not None
            and extension > risk.max_extension_atr
        ):
            _reject(
                outcome,
                family,
                "overextended_entry",
                f"entry is {extension:.1f} ATR from the 20-EMA (ceiling "
                f"{risk.max_extension_atr} ATR); this is a chase, not an entry",
            )
            continue

        # What share of the risked distance does the spread eat?
        cost_r: float | None = None
        if snapshot.spread is not None and snapshot.spread > 0:
            cost_r = round(snapshot.spread / max(1e-12, abs(entry - stop_loss)), 4)
            if cost_r > risk.max_spread_share:
                _reject(
                    outcome,
                    family,
                    "spread_dominates_risk",
                    f"spread costs {cost_r:.1%} of the risked distance "
                    f"(ceiling {risk.max_spread_share:.0%})",
                )
                continue

        proposal = Proposal(
            family_id=family.id,
            family_name=family.name,
            side=side,
            entry=entry,
            stop_loss=stop_loss,
            tp1=tp1,
            tp2=tp2,
            tp3=tp3,
            tp4=tp4,
            tp5=tp5,
            reward_risk=reward_risk,
            expiry_bars=horizon.expiry_bars,
            confirmations=list(confirmations),
            invalidations=[
                f"close beyond the stop at {stop_loss:.6f}",
                "the confirming family loses its detector evidence",
            ],
            strategies=list(strategies_by_family.get(family.id, [])),
            note=spec.note,
            structural=structural,
            atr=atr_value,
            regime=regime.regime,
            stopped_by_band=clamped,
        )

        # Width is judged on the *intended* stop (ATR × family × style). The venue
        # band above can only widen it to a symbol's minimum distance, which is a
        # mechanical constraint, not a decision the profile should overrule.
        if raw_distance / atr_value > risk.max_stop_atr:
            _reject(
                outcome,
                family,
                "stop_too_wide",
                f"stop is {raw_distance / atr_value:.2f} ATR wide; the {risk.label} "
                f"profile allows {risk.max_stop_atr} ATR",
            )
            continue

        if reward_risk < max(MIN_RR, risk.min_rr):
            proposal.rejections.append(
                f"reward:risk {reward_risk:.2f} is below the {risk.label} floor "
                f"{max(MIN_RR, risk.min_rr):.2f}"
            )

        # The authoritative validator decides. We only record its verdict.
        issues = validate_proposal(proposal, snapshot)
        proposal.validation_issues = issues
        proposal.validated = not issues
        if issues:
            proposal.rejections.extend(issues)
            # A family that proposed but was refused by the risk authority is reported
            # as such. Dropping it silently would make an empty result look like
            # "nothing was found" when in fact something was refused.
            _reject(
                outcome,
                family,
                "risk_validation_failed",
                "; ".join(issues),
            )

        # The profile supplies the risk percentage when the caller did not: the
        # desk should not size a "low risk" plan at a hand-typed 1%.
        sized_account = account
        if account is not None and account.get("risk_percent") is None:
            sized_account = {**account, "risk_percent": risk.risk_percent}
        proposal.sizing = size_proposal(
            proposal, account=sized_account, contract=contract
        )
        factors = _score_factors(
            len(confirmations),
            spec,
            snapshot,
            reward_risk,
            structural=structural,
            reliability=_reliability_for(family_reliability, family.id, regime.regime),
            cost_r=cost_r,
            extension_atr=extension,
            spread_ceiling=risk.max_spread_share,
            extension_ceiling=min(EXTENSION_SCALE, risk.max_extension_atr),
            consensus=consensus,
            opposition_ratio=opposition_ratio,
        )
        proposal.factors = factors
        proposal.score = _blend(factors)
        proposal.grade = grade_for(proposal.score)
        if proposal.validated and proposal.reward_risk >= max(MIN_RR, risk.min_rr):
            proposal.rejections = [r for r in proposal.rejections if "reward:risk" not in r]

        # The floor is applied to the score, not to the family: a strong family can
        # still produce a weak setup on a bad bar, and that setup is not published.
        floor = MIN_SCORE if min_score is None else float(min_score)
        if proposal.score < floor:
            proposal.validated = False
            proposal.rejections.append(
                f"quality score {proposal.score:.3f} is below the publication floor "
                f"{floor:.2f}"
            )
            # A geometry-valid setup that only missed the floor by a little is a
            # developing watchlist item: visible, never publishable.
            if not issues and proposal.score >= max(0.40, floor - 0.10):
                outcome.near_misses.append(proposal)
            _reject(
                outcome,
                family,
                "below_quality_floor",
                f"quality score {proposal.score:.3f} is below the publication floor "
                f"{floor:.2f}",
            )
            continue

        outcome.proposals.append(proposal)

    # Ranked, validated proposals only — then collapsed onto canonical trade identity
    # so two families describing one trade are not counted as two independent trades.
    validated = [p for p in outcome.ranked() if p.validated]
    outcome.proposals, merged = dedupe_proposals(validated)
    if merged:
        outcome.rejections.append(
            {
                "family_id": "canonical_dedupe",
                "family_name": "Canonical setup identity",
                "reason": "duplicate_setup",
                "detail": "; ".join(
                    f"{item['absorbed']} -> {item['kept']}" for item in merged
                ),
            }
        )
    return outcome


def dedupe_proposals(proposals: list[Proposal]) -> tuple[list[Proposal], list[dict[str, Any]]]:
    """Collapse proposals that describe the same trade, keeping the best-scoring one.

    This is the canonical setup identity rule: the same side at the same price is
    one trade regardless of how many strategies noticed it. The absorbed families
    are recorded, never silently dropped, and the winner keeps its full confirmation
    list so the evidence that supported it is still visible.
    """
    kept: list[Proposal] = []
    merged: list[dict[str, Any]] = []
    for proposal in proposals:
        existing = next(
            (
                candidate
                for candidate in kept
                if _same_trade(candidate, proposal)
            ),
            None,
        )
        if existing is None:
            kept.append(proposal)
            continue
        winner, loser = (
            (proposal, existing) if proposal.score > existing.score else (existing, proposal)
        )
        # Keep the winner but retain the loser's confirmations as corroboration.
        for confirmation in loser.confirmations:
            if confirmation not in winner.confirmations:
                winner.confirmations.append(confirmation)
        winner.invalidations = list(dict.fromkeys([*winner.invalidations, *loser.invalidations]))
        if loser is not existing:
            kept = [item for item in kept if item is not existing]
        kept.append(winner)
        merged.append({"kept": winner.family_id, "absorbed": loser.family_id})

    ordered = sorted(kept, key=lambda p: (-p.score, p.family_id))
    return ordered, merged


def _same_trade(a: Proposal, b: Proposal, tolerance: float = 0.25) -> bool:
    """One trade if same side and entries sit within a fraction of the tighter stop.

    Scaling the tolerance by the stop distance is what makes this comparable across
    families: 0.25 x a 10-point stop is 2.5 points, which is close enough that two
    families are plainly talking about the same entry.
    """
    if a.side != b.side:
        return False
    scale = min(a.stop_distance, b.stop_distance)
    if scale <= 0:
        return a.entry == b.entry
    return abs(a.entry - b.entry) <= tolerance * scale


def size_proposal(
    proposal: Proposal,
    *,
    account: dict[str, Any] | None,
    contract: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Size the proposal with the existing risk helper.

    Returns ``None`` when the caller supplied no account/contract: a lot size invented
    from a default balance would be a fabricated number. When the specs are present the
    result is whatever ``risk.position_size`` returns, including its ``unavailable``
    reasons (a size below the minimum lot is a real answer, not an error).
    """
    if not account or not contract:
        return None
    try:
        from app.engines.risk import ContractSpec, position_size

        spec = (
            contract
            if isinstance(contract, ContractSpec)
            else ContractSpec.model_validate(contract)
        )
        return position_size(
            balance=float(account.get("balance", 0.0)),
            risk_percent=float(account.get("risk_percent", 1.0)),
            stop_distance=proposal.stop_distance,
            contract=spec,
        )
    except Exception as exc:
        return {"status": "unavailable", "reason": f"sizing not computable: {exc}"}


def validate_proposal(proposal: Proposal, snapshot: MarketSnapshot) -> list[str]:
    """Ask the existing risk authority. Returns its error messages, if any."""
    from app.engines.risk import RiskConfig, validate_trading_plan
    from app.engines.schemas import TradingPlan

    try:
        plan = TradingPlan(
            symbol=snapshot.symbol,
            asset_class=_asset_class(snapshot.asset_class),
            timeframe=_timeframe(snapshot.timeframe),
            side=proposal.side,  # type: ignore[arg-type]
            entry=proposal.entry,
            stop_loss=proposal.stop_loss,
            tp1=proposal.tp1,
            tp2=proposal.tp2,
            tp3=proposal.tp3 or None,
            tp4=proposal.tp4 or None,
            tp5=proposal.tp5 or None,
        )
    except Exception as exc:
        return [f"plan could not be expressed in the engine contract: {exc}"]

    result = validate_trading_plan(
        plan,
        risk=RiskConfig(),
        atr_value=proposal.atr,
        spread=snapshot.spread,
    )
    return [issue.message for issue in result.issues if issue.severity == "error"]


_ASSET = {
    "forex": "forex",
    "metals": "metals",
    "indices": "indices",
    "stocks": "stocks",
    "crypto": "crypto",
    "commodities": "commodities",
}
_TF = {"1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w"}


def _asset_class(value: str) -> Any:
    return _ASSET.get(value, "forex")


def _timeframe(value: str) -> Any:
    return value if value in _TF else "15m"
