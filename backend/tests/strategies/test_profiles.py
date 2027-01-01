"""Risk profiles and trading styles: the presets must actually change the plan."""

from __future__ import annotations

import math

from app.engines.strategies.evidence import MarketSnapshot
from app.engines.strategies.orchestrator import run_cycle
from app.engines.strategies.profiles import (
    PROFILES,
    STYLES,
    catalogue,
    get_profile,
    get_style,
)
from app.engines.strategies.regime import classify
from app.engines.strategies.setups import build

START = 1_700_000_000_000
TF_MS = 15 * 60 * 1000


def bars(n: int = 220) -> list[dict]:
    out, price = [], 2000.0
    for index in range(n):
        cycle = math.sin(index / 7.0) * 0.8
        open_ = price
        close = price + 0.6 + cycle * 0.4
        out.append(
            {
                "t": START + index * TF_MS,
                "o": open_,
                "h": max(open_, close) + abs(cycle) * 0.3 + 0.2,
                "l": min(open_, close) - abs(cycle) * 0.3 - 0.2,
                "c": close,
                "v": 1000,
            }
        )
        price = close
    return out


def ctx(timeframe: str = "15m", **overrides) -> dict:
    payload = {
        "symbol": "BTCUSDT",
        "timeframe": timeframe,
        "asset_class": "crypto",
        "bars": bars(),
        "data_status": "LIVE",
    }
    payload.update(overrides)
    return payload


def snapshot(**overrides) -> MarketSnapshot:
    return MarketSnapshot.from_context(ctx(**overrides))


def test_the_catalogue_has_three_of_each():
    data = catalogue()

    assert [profile["id"] for profile in data["profiles"]] == ["low", "medium", "high"]
    assert [style["id"] for style in data["styles"]] == ["scalper", "intraday", "swing"]
    assert data["defaults"] == {"profile": "medium", "style": "intraday"}


def test_risk_is_ordered_and_each_provenance_is_explicit():
    low, medium, high = (get_profile(name) for name in ("low", "medium", "high"))

    assert low.risk_percent < medium.risk_percent < high.risk_percent
    assert low.min_score > medium.min_score > high.min_score
    assert low.max_stop_atr < medium.max_stop_atr < high.max_stop_atr
    assert low.max_spread_share < medium.max_spread_share < high.max_spread_share


def test_unknown_ids_fall_back_to_the_documented_defaults():
    assert get_profile("nonsense").id == "medium"
    assert get_style(None).id == "intraday"
    assert {style.id for style in STYLES} == {"scalper", "intraday", "swing"}


def test_a_swing_style_refuses_a_scalping_timeframe_with_a_reason():
    outcome = run_cycle(ctx("15m"), profile="medium", style="swing").to_dict()

    assert outcome["decision"] == "NO_SETUP"
    assert outcome["candidates"] == []
    assert any("does not trade 15m" in blocker for blocker in outcome["blockers"])
    assert outcome["profiles"]["style"]["id"] == "swing"


def test_a_scalper_trades_fifteen_minutes_and_expires_fast():
    outcome = run_cycle(ctx("15m"), profile="high", style="scalper").to_dict()

    # The style gate let it through; whether a setup is found depends on the tape.
    assert not any("does not trade" in blocker for blocker in outcome["blockers"])
    assert outcome["profiles"]["style"]["expiry_bars"] == 3


def test_style_scales_the_targets_and_expiry():
    snap = snapshot()
    read = classify(snap)
    common = dict(
        bias_votes={"BULLISH": 5, "BEARISH": 0},
        confirmations_by_family={"trend_following": ["smc.bos"]},
        confirmed_by_family={"trend_following": ["smc.bos"]},
        family_reliability={"trend_following": {"all": 1.0}},
        min_score=0.0,
    )

    intraday = build(snap, read, profile=get_profile("medium"), style=get_style("intraday"), **common)
    swing = build(snap, read, profile=get_profile("medium"), style=get_style("swing"), **common)

    assert intraday.proposals and swing.proposals
    day = intraday.proposals[0]
    wider = swing.proposals[0]
    assert wider.tp1 > day.tp1 and wider.tp2 > day.tp2
    assert wider.tp3 == day.tp3
    assert wider.reward_risk == day.reward_risk == 2.0
    assert wider.expiry_bars == 20
    assert day.expiry_bars == 8


def test_a_stricter_profile_asks_for_more_evidence():
    snap = snapshot()
    read = classify(snap)
    common = dict(
        bias_votes={"BULLISH": 5, "BEARISH": 0},
        # Two independent confirmations: the point of this test is the extension
        # ceiling, so the proposal must clear the measured score floor first.
        confirmations_by_family={"trend_following": ["smc.bos", "trend.adx_strength"]},
        confirmed_by_family={"trend_following": ["smc.bos", "trend.adx_strength"]},
        family_reliability={"trend_following": {"all": 1.0}},
    )

    low = build(snap, read, profile=get_profile("low"), style=get_style("intraday"), **common)
    high = build(snap, read, profile=get_profile("high"), style=get_style("intraday"), **common)

    # This tape is 3.6 ATR from its mean: inside the low profile's 2.0 ceiling it is
    # a chase, inside high's 5.0 it is a trend entry.
    assert low.proposals == []
    assert any(r["reason"] == "overextended_entry" for r in low.rejections)
    assert high.proposals


def test_the_profile_supplies_the_risk_percentage_when_the_account_omits_it():
    snap = snapshot()
    read = classify(snap)
    contract = {
        "symbol": "BTCUSDT",
        "asset_class": "crypto",
        "contract_size": 1.0,
        "tick_size": 0.1,
        "tick_value": 0.1,
        "min_lot": 0.001,
        "lot_step": 0.001,
    }
    common = dict(
        bias_votes={"BULLISH": 5, "BEARISH": 0},
        confirmations_by_family={"trend_following": ["smc.bos"]},
        confirmed_by_family={"trend_following": ["smc.bos"]},
        family_reliability={"trend_following": {"all": 1.0}},
        min_score=0.0,
        contract=contract,
    )

    small = build(
        snap, read, profile=get_profile("medium"), style=get_style("intraday"),
        account={"balance": 10_000.0}, **common
    )
    large = build(
        snap, read, profile=get_profile("high"), style=get_style("intraday"),
        account={"balance": 10_000.0}, **common
    )

    assert small.proposals and large.proposals
    small_size = small.proposals[0].sizing
    large_size = large.proposals[0].sizing
    assert small_size["status"] == "ok" and large_size["status"] == "ok"
    # 0.75% vs 1.5% of 10k, through the same contract.
    assert small_size["risk_money"] < large_size["risk_money"]


def test_profiles_are_reported_in_the_cycle_payload():
    outcome = run_cycle(ctx("15m"), profile="high", style="intraday").to_dict()

    assert outcome["profiles"]["profile"]["id"] == "high"
    assert outcome["profiles"]["profile"]["risk_percent"] == PROFILES[2].risk_percent


def test_the_catalogue_is_served_over_the_api(client):
    response = client.get("/api/v1/strategies/profiles")

    assert response.status_code == 200
    data = response.json()["data"]
    assert [p["id"] for p in data["profiles"]] == ["low", "medium", "high"]
    assert [s["id"] for s in data["styles"]] == ["scalper", "intraday", "swing"]
