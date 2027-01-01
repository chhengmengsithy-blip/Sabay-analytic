"""Observed performance, with the sample size stated first.

Every number here comes from **closed, graded outcomes**. A strategy with 3 trades
is reported as "3 trades", not as a 67% win rate, and it never receives a
production weight until it clears :data:`MIN_SAMPLE`.

This module is deliberately pure: it aggregates records it is given. It does not
write to the database, does not rewrite strategy rules, and does not promote a
change. Live-rule mutation stays a versioned, approved process (see
``docs/engine/SELF_LEARNING_ARCHITECTURE.md``).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

VERSION = "1.0.0"

#: Below this many closed outcomes, a record is "insufficient" and must not be
#: used to rank or weight a strategy.
MIN_SAMPLE = 20

#: Terminal graded states. Wins/losses are decided from realized R in
#: :func:`compute`; these sets document the desk ladder: ``tp3`` is the full
#: three-target runner, ``tp2`` is the legacy full target, ``tp2_sl``/``tp1_sl``
#: are positive partial stop-outs, and ``sl`` is the full loss. Bare
#: ``tp1``/``tp2_hit``/``open`` states are milestones, not closed results.
_WINS = {"tp3", "tp2", "tp2_sl", "tp1_sl"}
_LOSSES = {"sl"}


@dataclass(slots=True)
class Outcome:
    """One graded result. Immutable, so history cannot be rewritten in place."""

    strategy_id: str | None
    family_id: str | None
    symbol: str
    timeframe: str
    regime: str | None
    outcome: str  # tp1 | tp2_hit | tp2_sl | tp3 | sl | timed_out | not_filled | undecidable
    r_multiple: float | None
    spread_cost_r: float | None = None
    fees_r: float | None = None
    slippage_r: float | None = None
    execution_quality: str | None = None


def _net_r(record: Outcome) -> float | None:
    """Realistic R after spread, fees and slippage when they are known."""
    if record.r_multiple is None:
        return None
    return (
        record.r_multiple
        - (record.spread_cost_r or 0.0)
        - (record.fees_r or 0.0)
        - (record.slippage_r or 0.0)
    )


@dataclass(slots=True)
class Stats:
    key: str
    trades: int = 0
    closed: int = 0
    wins: int = 0
    losses: int = 0
    win_rate: float | None = None
    profit_factor: float | None = None
    expectancy_r: float | None = None
    avg_r: float | None = None
    max_drawdown_r: float | None = None
    gross_profit_r: float = 0.0
    gross_loss_r: float = 0.0
    sufficient: bool = False
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "trades": self.trades,
            "closed": self.closed,
            "wins": self.wins,
            "losses": self.losses,
            "win_rate": None if self.win_rate is None else round(self.win_rate, 4),
            "profit_factor": None if self.profit_factor is None else round(self.profit_factor, 3),
            "expectancy_r": None if self.expectancy_r is None else round(self.expectancy_r, 4),
            "avg_r": None if self.avg_r is None else round(self.avg_r, 4),
            "max_drawdown_r": (
                None if self.max_drawdown_r is None else round(self.max_drawdown_r, 3)
            ),
            "sample_sufficient": self.sufficient,
            "min_sample": MIN_SAMPLE,
            "note": self.note,
        }


def compute(records: Iterable[Outcome], key: str = "all") -> Stats:
    """Aggregate one group of graded outcomes into honest statistics."""
    rows = list(records)
    stats = Stats(key=key, trades=len(rows))

    closed: list[float] = []
    for record in rows:
        if record.outcome not in _WINS | _LOSSES:
            continue  # only filled AND closed results count
        net = _net_r(record)
        if net is None:
            continue
        closed.append(net)
        # Win/loss comes from the graded R itself, so a partial win (``tp1_sl``,
        # +0.5R) is counted as a win and a full stop (-1R) as a loss — the sign of
        # the outcome, not the label, decides.
        if net > 0 or (net == 0 and record.outcome in _WINS):
            stats.wins += 1
        else:
            stats.losses += 1

    stats.closed = len(closed)
    if not closed:
        stats.note = "no closed outcomes yet"
        return stats

    stats.gross_profit_r = sum(r for r in closed if r > 0)
    stats.gross_loss_r = abs(sum(r for r in closed if r < 0))
    stats.win_rate = stats.wins / stats.closed
    stats.avg_r = sum(closed) / len(closed)
    stats.expectancy_r = stats.avg_r
    stats.profit_factor = (
        stats.gross_profit_r / stats.gross_loss_r if stats.gross_loss_r > 0 else None
    )

    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    for r in closed:
        equity += r
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    stats.max_drawdown_r = max_dd

    stats.sufficient = stats.closed >= MIN_SAMPLE
    if not stats.sufficient:
        stats.note = (
            f"{stats.closed} closed outcome(s); {MIN_SAMPLE} required before these "
            "numbers may influence ranking"
        )
    return stats


def group_by(records: Iterable[Outcome], dimension: str) -> dict[str, Stats]:
    """Per-strategy / per-family / per-symbol / per-timeframe / per-regime stats."""
    valid = {
        "strategy",
        "family",
        "symbol",
        "timeframe",
        "regime",
        "execution_quality",
    }
    if dimension not in valid:
        raise ValueError(f"unknown dimension {dimension!r}; expected one of {sorted(valid)}")

    buckets: dict[str, list[Outcome]] = {}
    for record in records:
        key = getattr(record, dimension, None) or getattr(
            record, {"strategy": "strategy_id", "family": "family_id"}.get(dimension, dimension), None
        )
        weight = str(key) if key is not None else "unknown"
        buckets.setdefault(weight, []).append(record)

    return {key: compute(rows, key=key) for key, rows in sorted(buckets.items())}


def ranking_weight(stats: Stats, *, default: float = 0.5) -> float:
    """A conservative weight in 0..1 used by the ranker.

    Deliberately shrunk toward ``default`` at low sample sizes, so a 2-trade
    "100% win rate" cannot outrank a 200-trade 55% record.
    """
    if not stats.sufficient or stats.expectancy_r is None:
        return default
    # Map expectancy (R per trade) through a logistic centred at 0.
    import math

    raw = 1.0 / (1.0 + math.exp(-2.0 * stats.expectancy_r))
    confidence = min(1.0, stats.closed / (MIN_SAMPLE * 4))
    return round(default + (raw - default) * confidence, 4)


#: Closed outcomes a family needs *inside one regime* before that regime's record
#: may speak for it. Below this it inherits the family's overall weight, which is
#: itself shrunk toward neutral.
MIN_REGIME_SAMPLE = 10


def conditional_weights(records: Iterable[Outcome]) -> dict[str, dict[str, float]]:
    """Family weight, with a per-regime weight when that regime has a record.

    A breakout family that works in TRENDING_UP and fails in RANGE must not carry
    its aggregate weight into both. The regime number is only admitted once the
    sample supports it; otherwise the family's overall weight stands.
    """
    by_family: dict[str, list[Outcome]] = {}
    for record in records:
        if not record.family_id:
            continue
        by_family.setdefault(record.family_id, []).append(record)

    table: dict[str, dict[str, float]] = {}
    for family_id, rows in by_family.items():
        overall = compute(rows, key=family_id)
        entry: dict[str, float] = {"all": ranking_weight(overall)}
        for regime, stats in group_by(rows, "regime").items():
            if regime in {None, "", "UNKNOWN"}:
                continue
            if stats.closed >= MIN_REGIME_SAMPLE:
                entry[str(regime)] = ranking_weight(stats)
        table[family_id] = entry
    return table


def reliability_report(records: Iterable[Outcome]) -> dict[str, Any]:
    """The full per-dimension report an operator or the panel can read."""
    rows = list(records)
    return {
        "version": VERSION,
        "min_sample": MIN_SAMPLE,
        "overall": compute(rows, key="all").to_dict(),
        "by_strategy": {k: v.to_dict() for k, v in group_by(rows, "strategy").items()},
        "by_family": {k: v.to_dict() for k, v in group_by(rows, "family").items()},
        "by_symbol": {k: v.to_dict() for k, v in group_by(rows, "symbol").items()},
        "by_timeframe": {k: v.to_dict() for k, v in group_by(rows, "timeframe").items()},
        "by_regime": {k: v.to_dict() for k, v in group_by(rows, "regime").items()},
    }


# --------------------------------------------------------- live signal loader


#: Labels written by the original seed before the strategy layer existed. They are
#: mapped explicitly rather than guessed from keywords, so the attribution is
#: auditable and a new label has to be added deliberately.
LEGACY_PLAYBOOKS: dict[str, str] = {
    "trending": "trend_following",
    "breakdown attempt": "breakout",
    "breakout attempt": "breakout",
    "reversal attempt": "trend_reversal",
    "range fade": "range_mean_reversion",
    "liquidity sweep": "liquidity",
}


def resolve_playbook(playbook: str | None) -> tuple[str | None, str | None]:
    """Map a stored ``Signal.playbook`` to (strategy_id, family_id).

    A playbook is whatever the card was run with: a catalogued strategy id, an
    engine id, or a display name. All three existed in the database before this
    layer, so all three are resolved rather than assumed.
    """
    from app.engines.strategies.catalog import get_strategy, strategies_for_detector
    from app.engines.strategies.families import family_for_strategy

    if not playbook:
        return None, None

    definition = get_strategy(playbook)
    if definition is None:
        # an engine id: attribute it to the first catalogued strategy it powers
        by_detector = strategies_for_detector(playbook)
        definition = by_detector[0] if by_detector else None
    if definition is not None:
        family = family_for_strategy(definition.id)
        return definition.id, (family.id if family else None)

    # 3. a family id or display name ("trend_following", "Trend Following")
    from app.engines.strategies.families import get_family, trade_families

    lowered = playbook.strip().lower()
    for family in trade_families():
        if lowered in {family.id.lower(), family.name.lower()}:
            return None, family.id

    # 4. a legacy seed label
    legacy = LEGACY_PLAYBOOKS.get(lowered)
    if legacy and get_family(legacy) is not None:
        return None, legacy

    return None, None


def from_signals(rows: Iterable[Any], **_assumptions: Any) -> list[Outcome]:
    """Convert graded ``Signal`` rows into :class:`Outcome` records.

    Only rows whose state is a closed result are carried over; a signal that is
    still open must not contribute to a win rate.
    """
    from app.services.grading import RESULT_STATES

    allowed = set(RESULT_STATES)
    records: list[Outcome] = []
    for row in rows:
        # Demo/seed history must not weight a family that real trading has not judged.
        from app.services.lanes import is_demo

        if is_demo(row):
            continue
        state = str(getattr(row, "state", "") or "")
        if state not in allowed:
            continue
        strategy_id, family_id = resolve_playbook(getattr(row, "playbook", None))
        records.append(
            Outcome(
                strategy_id=strategy_id,
                family_id=family_id,
                symbol=str(getattr(row, "symbol", "") or "unknown"),
                timeframe=str(getattr(row, "timeframe", "") or "unknown"),
                # stored at publication time; NULL stays unknown, never guessed
                regime=(getattr(row, "regime", None) or None),
                outcome=state,
                r_multiple=getattr(row, "r_multiple", None),
                spread_cost_r=_assumptions.get("spread_cost_r"),
                fees_r=_assumptions.get("fees_r"),
                slippage_r=_assumptions.get("slippage_r"),
            )
        )
    return records
