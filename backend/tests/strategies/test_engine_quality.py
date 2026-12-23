"""Engine quality: graded scores, factor breakdown, consensus and watchlist."""

from __future__ import annotations

import math

from app.engines.strategies.evidence import MarketSnapshot
from app.engines.strategies.regime import RegimeRead
from app.engines.strategies.setups import (
    _blend,
    _score_factors,
    build,
    conviction_for,
    grade_for,
)

START = 1_700_000_000_000
TF = 15 * 60 * 1000


def candles(n: int = 220, step: float = 0.6, wick: float = 0.2) -> list[dict]:
    out, price = [], 2000.0
    for index in range(n):
        cycle = math.sin(index / 7.0) * 0.8
        open_ = price
        close = price + step + cycle * 0.4
        high = max(open_, close) + abs(cycle) * 0.3 + wick
        low = min(open_, close) - abs(cycle) * 0.3 - wick
        out.append({"t": START + index * TF, "o": open_, "h": high, "l": low, "c": close, "v": 1000})
        price = close
    return out


def snapshot() -> MarketSnapshot:
    return MarketSnapshot.from_context(
        {
            "symbol": "BTCUSDT",
            "timeframe": "15m",
            "asset_class": "crypto",
            "bars": candles(),
            "data_status": "LIVE",
        }
    )


def _transitional() -> RegimeRead:
    return RegimeRead(regime="TRANSITIONAL", status="OK", atr_value=2.0)


def _build(**overrides):
    kwargs = dict(
        bias_votes={"BULLISH": 5, "BEARISH": 0},
        confirmations_by_family={"trend_following": ["smc.bos"]},
        confirmed_by_family={"trend_following": ["smc.bos"]},
        family_reliability={"trend_following": {"all": 1.0}},
        min_score=0.0,
    )
    kwargs.update(overrides)
    return build(snapshot(), _transitional(), **kwargs)


def test_grade_and_conviction_are_monotone():
    assert [grade_for(s) for s in (0.2, 0.66, 0.76, 0.9)] == ["C", "B", "A", "A+"]
    assert conviction_for(0.9) == "HIGH"
    assert conviction_for(0.7) == "MEDIUM"
    assert conviction_for(0.5) == "LOW"


def test_proposal_exposes_factors_grade_and_conviction():
    outcome = _build()
    assert outcome.proposals
    proposal = outcome.proposals[0]
    assert proposal.grade in {"A+", "A", "B", "C"}
    factors = proposal.factors
    for key in ("evidence", "quality", "reliability", "structure", "payoff", "cost", "entry", "consensus", "opposition_ratio"):
        assert key in factors
    assert proposal.to_dict()["grade"] == proposal.grade
    assert proposal.to_dict()["factors"]["consensus"] == factors["consensus"]


def _trending(**overrides):
    kwargs = dict(
        bias_votes={"BULLISH": 2, "BEARISH": 0},
        confirmations_by_family={"trend_following": ["smc.bos", "structure.market_structure"]},
        confirmed_by_family={"trend_following": ["smc.bos"]},
        family_reliability={"trend_following": {"all": 1.0}},
        min_score=0.0,
    )
    kwargs.update(overrides)
    regime = RegimeRead(regime="TRENDING_UP", status="OK", atr_value=2.0)
    return build(snapshot(), regime, **kwargs)


def test_consensus_raises_the_score_and_conflict_lowers_it():
    base = _trending()
    assert base.proposals
    base_score = base.proposals[0].score
    broader = _trending(bias_votes={"BULLISH": 6, "BEARISH": 0})
    assert broader.proposals[0].score > base_score
    opposed = _trending(bias_votes={"BULLISH": 5, "BEARISH": 3})
    assert opposed.proposals[0].score < broader.proposals[0].score
    factors = _score_factors(
        2, _spec(), snapshot(), 2.0, structural=True, reliability=1.0, consensus=1.0, opposition_ratio=0.5
    )
    assert factors["consensus"] == 1.0 and factors["opposition_ratio"] == 0.5
    assert _blend(factors) <= 1.0


def _spec():
    from app.engines.strategies.setups import SPECS

    return SPECS["trend_following"]


def test_a_setup_just_below_the_floor_enters_the_watchlist_but_never_candidates():
    baseline = _build().proposals[0].score
    strict = _build(min_score=round(baseline + 0.03, 4))
    assert strict.proposals == []
    assert strict.near_misses, "a geometry-valid near-miss must be visible as developing"
    scores = [p.score for p in strict.watchlist()]
    assert scores == sorted(scores, reverse=True)
    assert any(r["reason"] == "below_quality_floor" for r in strict.rejections)
    assert strict.near_misses[0].validated is False
    payload = strict.to_dict()
    assert payload["watchlist"] and payload["proposals"] == []
