"""Three-target ladder: TP1-TP3 in R bands, across the engine and API surfaces."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.engines.risk import validate_trading_plan
from app.engines.schemas import TradingPlan
from app.services import analysis, structural


def _plan(**overrides) -> TradingPlan:
    payload = {
        "symbol": "XAUUSD",
        "asset_class": "metals",
        "timeframe": "15m",
        "side": "BUY",
        "entry": 100.0,
        "stop_loss": 90.0,
        "tp1": 106.0,
        "tp2": 111.0,
        "tp3": 120.0,
    }
    payload.update(overrides)
    return TradingPlan(**payload)


def _assert_bands(side: str, entry: float, stop: float, levels: list[float]) -> None:
    risk = abs(entry - stop)
    values = [abs(level - entry) / risk for level in levels]
    assert len(values) == 3
    assert 0.5 < values[0] < 1.0
    assert 1.0 < values[1] < 1.5
    assert abs(values[2] - 2.0) <= 0.02


def test_a_valid_three_target_ladder_passes_with_r_metrics():
    result = validate_trading_plan(_plan(), atr_value=8.0)
    assert result.valid is True, [issue.message for issue in result.issues]
    for index in range(1, 4):
        assert f"rr_tp{index}" in result.metrics
    assert result.metrics["rr_tp1"] == 0.6
    assert result.metrics["rr_tp2"] == 1.1
    assert result.metrics["rr_tp3"] == 2.0
    # SELL mirror is valid too.
    sell = validate_trading_plan(
        _plan(side="SELL", entry=100.0, stop_loss=110.0, tp1=94.0, tp2=89.0, tp3=80.0)
    )
    assert sell.valid is True, [issue.message for issue in sell.issues]


def test_each_tp_band_is_enforced():
    bad_cases = {
        "tp1_lo": ({"tp1": 105.0}, "tp1_out_of_band"),  # exactly 0.5R is excluded
        "tp1_hi": ({"tp1": 110.0}, "tp1_out_of_band"),  # exactly 1.0R is excluded
        "tp2_lo": ({"tp2": 110.0}, "tp2_out_of_band"),  # exactly 1.0R is excluded
        "tp2_hi": ({"tp2": 115.0, "tp3": 121.0}, "tp2_out_of_band"),  # exactly 1.5R excluded
        "tp3_lo": ({"tp3": 119.0}, "tp3_out_of_band"),  # 1.9R below 2.0R
        "tp3_hi": ({"tp3": 121.0}, "tp3_out_of_band"),  # 2.1R above 2.0R
    }
    for name, (override, code) in bad_cases.items():
        result = validate_trading_plan(_plan(**override))
        assert result.valid is False, name
        codes = {issue.code for issue in result.issues}
        assert code in codes, f"{name}: expected {code}, got {sorted(codes)}"

    missing = validate_trading_plan(_plan(tp3=None))
    assert missing.valid is False
    assert "target_order" in {issue.code for issue in missing.issues}
    assert "tp4" not in _plan().model_dump() and "tp5" not in _plan().model_dump()


def test_structural_engine_publishes_three_targets_inside_the_bands():
    import math

    bars = []
    price = 3700.0
    for i in range(300):
        wave = math.sin(i / 3.0) * 0.6 + math.sin(7 + i / 7.0) * 0.3
        open_ = price
        close = price + 0.55 + wave * 0.15
        bars.append(
            {
                "t": 1_700_000_000_000 + i * 900_000,
                "o": round(open_, 2),
                "h": round(max(open_, close) + abs(wave) * 0.8 + 0.2, 2),
                "l": round(min(open_, close) - abs(wave) * 0.8 - 0.2, 2),
                "c": round(close, 2),
            }
        )
        price = close
    top = max(bar["h"] for bar in bars[-21:-1])
    close = round(top + 1.4, 2)
    bars[-1].update({"o": round(close - 1.0, 2), "c": close, "h": round(close + 0.3, 2), "l": round(close - 1.2, 2)})

    setup = structural.evaluate(symbol="XAUUSD", timeframe="15m", bars=bars, digits=2)
    assert setup.found is True and setup.card is not None
    card = setup.card
    assert card["entry"] < card["tp1"] < card["tp2"] < card["tp3"]
    assert "tp4" not in card and "tp5" not in card
    _assert_bands("BUY", card["entry"], card["stop"], [card[f"tp{i}"] for i in range(1, 4)])


def test_analysis_and_plan_endpoint_carry_three_targets(client: TestClient):
    data = analysis.analyze("XAUUSD", "15m", "Medium")["decision"]
    assert data["direction"] in {"BUY", "SELL"}
    levels = [data[f"tp{i}"] for i in range(1, 4)]
    assert all(level is not None for level in levels)
    assert "tp4" not in data and "tp5" not in data
    _assert_bands(data["direction"], data["entry"], data["stop"], levels)

    plan = client.get("/api/v1/markets/plan?symbol=XAUUSD&timeframe=15m").json()["data"]
    assert all(plan.get(f"tp{i}") is not None for i in range(1, 4))
    assert "tp4" not in plan and "tp5" not in plan
    if plan["direction"] in {"BUY", "SELL"}:
        _assert_bands(plan["direction"], plan["entry"], plan["stop"], [plan[f"tp{i}"] for i in range(1, 4)])
