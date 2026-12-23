"""Five-target ladder: TP1-TP5 in R bands, across the engine and API surfaces."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.engines.risk import validate_trading_plan
from app.engines.schemas import TradingPlan
from app.services import analysis, structural

BANDS = ((0.5, 1.0, False), (1.0, 1.5, False), (1.5, 2.0, True), (2.0, 2.5, True), (2.5, 3.0, True))


def _plan(**overrides) -> TradingPlan:
    payload = {
        "symbol": "XAUUSD",
        "asset_class": "metals",
        "timeframe": "15m",
        "side": "BUY",
        "entry": 100.0,
        "stop_loss": 90.0,
        "tp1": 105.0,
        "tp2": 110.0,
        "tp3": 116.0,
        "tp4": 121.0,
        "tp5": 126.0,
    }
    payload.update(overrides)
    return TradingPlan(**payload)


def _assert_bands(side: str, entry: float, stop: float, levels: list[float]) -> None:
    risk = abs(entry - stop)
    values = [abs(level - entry) / risk for level in levels]
    assert len(values) == 5
    for rr, (low, high, strict_low) in zip(values, BANDS, strict=True):
        assert rr >= low - 1e-6 if not strict_low else rr > low + 1e-6
        assert rr <= high + 1e-6


def test_a_valid_five_target_ladder_passes_with_r_metrics():
    result = validate_trading_plan(_plan(), atr_value=8.0)
    assert result.valid is True, [issue.message for issue in result.issues]
    for index in range(1, 6):
        assert f"rr_tp{index}" in result.metrics
    assert result.metrics["rr_tp1"] == 0.5
    assert result.metrics["rr_tp5"] == 2.6
    # SELL mirror is valid too.
    sell = validate_trading_plan(
        _plan(side="SELL", entry=100.0, stop_loss=110.0, tp1=95.0, tp2=90.0, tp3=84.0, tp4=79.0, tp5=74.0)
    )
    assert sell.valid is True, [issue.message for issue in sell.issues]


def test_each_tp_band_is_enforced():
    bad_cases = {
        "tp1": ({"tp1": 104.0}, "tp1_out_of_band"),  # 0.4R below 0.5
        "tp1_hi": ({"tp1": 111.0, "tp2": 112.0}, "tp1_out_of_band"),  # 1.1R above 1.0
        "tp2_lo": ({"tp2": 109.0}, "tp2_out_of_band"),  # 0.9R below 1.0
        "tp2_hi": ({"tp2": 116.0, "tp3": 117.0}, "tp2_out_of_band"),  # 1.6R above 1.5
        "tp3_lo": ({"tp3": 115.0, "tp4": 121.0}, "tp3_out_of_band"),  # exactly 1.5R is excluded
        "tp3_hi": ({"tp3": 121.0, "tp4": 122.0}, "tp3_out_of_band"),  # 2.1R above 2.0
        "tp4_lo": ({"tp4": 120.0, "tp5": 126.0}, "tp4_out_of_band"),  # exactly 2.0R excluded
        "tp4_hi": ({"tp4": 126.0, "tp5": 127.0}, "tp4_out_of_band"),  # 2.6R above 2.5
        "tp5_lo": ({"tp5": 125.0}, "tp5_out_of_band"),  # exactly 2.5R excluded
        "tp5_hi": ({"tp5": 131.0}, "tp5_out_of_band"),  # 3.1R above 3.0
    }
    for name, (override, code) in bad_cases.items():
        result = validate_trading_plan(_plan(**override))
        assert result.valid is False, name
        codes = {issue.code for issue in result.issues}
        assert code in codes, f"{name}: expected {code}, got {sorted(codes)}"


def test_structural_engine_publishes_five_targets_inside_the_bands():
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
    assert card["entry"] < card["tp1"] < card["tp2"] < card["tp3"] < card["tp4"] < card["tp5"]
    _assert_bands("BUY", card["entry"], card["stop"], [card[f"tp{i}"] for i in range(1, 6)])


def test_analysis_and_plan_endpoint_carry_five_targets(client: TestClient):
    data = analysis.analyze("XAUUSD", "15m", "Medium")["decision"]
    assert data["direction"] in {"BUY", "SELL"}
    levels = [data[f"tp{i}"] for i in range(1, 6)]
    assert all(level is not None for level in levels)
    _assert_bands(data["direction"], data["entry"], data["stop"], levels)

    plan = client.get("/api/v1/markets/plan?symbol=XAUUSD&timeframe=15m").json()["data"]
    assert all(plan.get(f"tp{i}") is not None for i in range(1, 6))
    if plan["direction"] in {"BUY", "SELL"}:
        _assert_bands(plan["direction"], plan["entry"], plan["stop"], [plan[f"tp{i}"] for i in range(1, 6)])
