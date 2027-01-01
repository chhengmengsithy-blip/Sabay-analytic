"""Risk engine: plan validation, target rules, reward:risk floor, sizing."""

from __future__ import annotations

from app.engines.risk import (
    ContractSpec,
    RiskConfig,
    RiskEngine,
    atr_stop,
    position_size,
    structure_stop,
    validate_trading_plan,
)
from app.engines.schemas import TradingPlan
from tests.engines.conftest import make_market

GOLD = ContractSpec(
    symbol="XAUUSD",
    asset_class="metals",
    contract_size=100,
    tick_size=0.01,
    tick_value=1.0,
    min_lot=0.01,
    lot_step=0.01,
    account_currency="USD",
    source="test-fixture",
)


def plan(**overrides) -> TradingPlan:
    payload = {
        "symbol": "XAUUSD",
        "asset_class": "metals",
        "timeframe": "15m",
        "side": "BUY",
        "entry": 2400.0,
        "stop_loss": 2390.0,
        "tp1": 2406.0,
        "tp2": 2411.0,
        "tp3": 2420.0,
    }
    payload.update(overrides)
    return TradingPlan(**payload)


def test_valid_buy_plan_with_three_targets() -> None:
    result = validate_trading_plan(plan(), atr_value=8.0)
    assert result.valid is True
    assert result.status == "success"
    assert result.metrics["rr_tp1"] == 0.6
    assert result.metrics["rr_tp2"] == 1.1
    assert result.metrics["rr_tp3"] == 2.0
    assert result.metrics["break_even_win_rate"] == round(1 / 1.6, 4)


def test_valid_sell_plan() -> None:
    result = validate_trading_plan(
        plan(side="SELL", entry=2400.0, stop_loss=2410.0, tp1=2394.0, tp2=2389.0, tp3=2380.0), atr_value=8.0
    )
    assert result.valid is True


def test_missing_target_is_rejected_by_schema() -> None:
    with pytest_raises_validation():
        plan(tp2=None)


def pytest_raises_validation():
    import pytest
    from pydantic import ValidationError

    return pytest.raises(ValidationError)


def test_duplicate_targets_are_rejected() -> None:
    result = validate_trading_plan(plan(tp1=2406.0, tp2=2406.0))
    assert result.valid is False
    assert any(issue.code == "duplicate_targets" for issue in result.issues)


def test_incorrect_target_order_is_rejected() -> None:
    result = validate_trading_plan(plan(tp1=2411.0, tp2=2406.0))
    assert result.valid is False
    assert any(issue.code == "target_order" for issue in result.issues)


def test_stop_on_wrong_side_is_rejected() -> None:
    result = validate_trading_plan(plan(stop_loss=2410.0))
    assert result.valid is False
    assert any(issue.code == "invalid_stop" for issue in result.issues)


def test_three_target_bands_are_enforced() -> None:
    result = validate_trading_plan(plan(tp1=2405.0, tp2=2415.0))
    assert result.valid is False
    assert any(issue.code == "tp1_out_of_band" for issue in result.issues)
    assert any(issue.code == "tp2_out_of_band" for issue in result.issues)


def test_spread_validation() -> None:
    tight = validate_trading_plan(plan(), atr_value=8.0, spread=0.4)
    assert tight.valid is True and tight.metrics["spread_atr"] == 0.05

    wide = validate_trading_plan(plan(), atr_value=8.0, spread=4.0)
    assert wide.valid is False
    assert any(issue.code == "spread_too_wide" for issue in wide.issues)


def test_position_sizing_requires_contract_specification() -> None:
    without = validate_trading_plan(plan(), account={"balance": 10000, "risk_percent": 1.0})
    assert any(issue.code == "contract_spec_required" for issue in without.issues)
    assert without.valid is True  # warning only, plan is still structurally valid

    with_spec = validate_trading_plan(plan(), account={"balance": 10000, "risk_percent": 1.0}, contract=GOLD)
    sizing = with_spec.metrics["position_size"]
    assert sizing["status"] == "ok"
    assert sizing["lots"] == 0.1
    assert sizing["risk_money"] == 100.0


def test_risk_percent_limit_is_enforced() -> None:
    result = validate_trading_plan(
        plan(),
        risk=RiskConfig(max_risk_percent=1.0),
        account={"balance": 10000, "risk_percent": 5.0},
        contract=GOLD,
    )
    assert result.valid is False
    assert any(issue.code == "risk_percent_too_high" for issue in result.issues)


def test_stop_helpers() -> None:
    assert atr_stop("BUY", 100.0, 2.0, 1.5) == 97.0
    assert atr_stop("SELL", 100.0, 2.0, 1.5) == 103.0
    assert structure_stop("BUY", 98.0, 0.5) == 97.5
    assert structure_stop("SELL", 102.0, 0.5) == 102.5


def test_position_size_rejects_sub_minimum_lots() -> None:
    result = position_size(balance=50.0, risk_percent=0.1, stop_distance=100.0, contract=GOLD)
    assert result["status"] == "unavailable"


def test_risk_engine_runs_and_reports_no_execution() -> None:
    market = make_market()
    engine = RiskEngine()
    valid = engine.run(market, options={"plan": plan().model_dump(), "code": "A"})
    assert valid.status == "success"
    assert valid.results["valid"] is True
    assert "never places orders" in valid.results["execution"]

    invalid = engine.run(market, options={"plan": plan(tp1=2401.0, tp2=2402.0, tp3=2403.0).model_dump()})
    assert invalid.results["valid"] is False
    assert invalid.results["issues"]


def test_risk_engine_requires_a_plan() -> None:
    result = RiskEngine().run(make_market())
    assert result.status == "invalid_input"
