"""Backtest analytics: reward-aware metrics, calibration and the book replay."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.services import strategy_backtest as sb


def _closed(rows: list[tuple[float, float]]) -> list[dict]:
    return [
        {"r": r, "confidence": conf, "state": "tp2" if r > 0 else "sl"}
        for conf, r in rows
    ]


def test_metrics_report_profit_factor_payoff_and_a_deterministic_interval():
    closed = _closed([(0.5, -1.0), (0.5, -1.0), (0.7, 2.0), (0.7, 2.0), (0.8, 1.5)])
    metrics = sb._metrics(closed, -2.0, [])
    assert metrics["profit_factor"] == round(5.5 / 2.0, 2)
    assert metrics["payoff_ratio"] == round(1.8333 / 1.0, 2)
    assert metrics["expectancy_ci95"] == sb._metrics(closed, -2.0, [])["expectancy_ci95"]
    low, high = metrics["expectancy_ci95"]
    assert low <= metrics["avg_win_r"] and high >= low
    assert metrics["max_consecutive_losses"] == 2
    assert metrics["sharpe_r"] is not None
    assert metrics["breakeven_win_rate"] is not None


def test_metrics_and_calibration_are_empty_safe():
    empty = sb._metrics([], 0.0, [])
    assert empty["trades"] == 0 and empty["profit_factor"] is None
    cal = sb._calibration([])
    assert cal["confidence_r_correlation"] is None
    assert all(bucket["trades"] == 0 for bucket in cal["buckets"])


def test_calibration_detects_monotone_confidence_and_correlation():
    good = _closed(
        [(0.30, -1.0)] * 3
        + [(0.50, -0.5)] * 3
        + [(0.65, 0.5)] * 3
        + [(0.85, 1.5)] * 3
    )
    cal = sb._calibration(good)
    assert cal["confidence_r_correlation"] is not None and cal["confidence_r_correlation"] > 0.8
    assert cal["monotone"] is True
    bad = _closed([(0.30, 2.0)] * 3 + [(0.85, -1.0)] * 3)
    assert sb._calibration(bad)["confidence_r_correlation"] < 0


def test_single_strategy_run_includes_metrics_and_calibration():
    sb._cache.clear()
    try:
        result = sb.run("bo.donchian", symbol="BTCUSDT", timeframe="15m", bars=400, samples=20)
    finally:
        sb._cache.clear()
    assert "metrics" in result and "calibration" in result
    assert result["metrics"]["trades"] == result["trades"]
    assert "profit_factor" in result["metrics"]
    assert "buckets" in result["calibration"]


def test_book_replay_ranks_strategies_and_prices_costs_once():
    sb._cache.clear()
    try:
        result = sb.run_book(
            symbol="BTCUSDT",
            timeframe="15m",
            bars=300,
            samples=6,
            strategies=["smc.bos", "bo.donchian", "trend.ema_stack"],
        )
    finally:
        sb._cache.clear()
    assert result["scope"] == "book"
    assert result["strategies_evaluated"] == 3
    assert result["samples"] == 6
    assert result["book"]["trades"] >= 0
    assert result["costs"]["priced_into_r"] is True
    assert {row["id"] for row in result["strategies"]} <= {"smc.bos", "bo.donchian", "trend.ema_stack"}
    expectancies = [row["expectancy"] for row in result["strategies"]]
    assert expectancies == sorted(expectancies, reverse=True)
    assert "metrics" in result["book"] and "calibration" in result["book"]


def test_book_replay_rejects_unknown_strategies():
    result = sb.run_book(strategies=["nope.nothing"])
    assert result["ok"] is False
    assert result["error"]["code"] == "unknown_strategy"


def test_book_endpoint_requires_auth(client: TestClient):
    unauthorized = client.post("/api/v1/backtest/strategy/book", json={"symbol": "BTCUSDT"})
    assert unauthorized.status_code == 401


def test_book_endpoint_runs_when_signed_in(client: TestClient, pro_account):
    sb._cache.clear()
    try:
        response = client.post(
            "/api/v1/backtest/strategy/book",
            json={
                "symbol": "BTCUSDT",
                "timeframe": "15m",
                "bars": 300,
                "samples": 6,
                "strategies": ["smc.bos", "bo.donchian"],
            },
        )
    finally:
        sb._cache.clear()
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["scope"] == "book"
    assert data["strategies_evaluated"] == 2
