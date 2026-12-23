"""Backtesting: both replays must run, and must refuse to flatter themselves.

The page was broken for a mundane reason — it sent the preset's *description* where
the API wanted its id — so these tests pin the contract that broke: valid ids in,
results out, and no win rate manufactured from four trades.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.services import strategy_backtest


def test_catalog_lists_every_strategy(client: TestClient, pro_account) -> None:
    body = client.get("/api/v1/backtest/strategies").json()["data"]
    assert len(body["strategies"]) >= 90, "the catalog is the whole book, not a sample"
    assert len(body["families"]) >= 10
    first = body["strategies"][0]
    assert {"id", "name", "family", "detector"} <= set(first)
    # Every strategy must name the family that will judge it.
    assert all(row["family"] for row in body["strategies"])


def test_rule_presets_expose_ids_not_descriptions(client: TestClient, pro_account) -> None:
    """The page once sent `preset.rules` (prose) as the id and every run 400'd."""
    data = client.get("/api/v1/backtest/presets").json()["data"]
    ids = {preset["id"] for preset in data["presets"]}
    assert ids == {"ema_pullback", "box_breakout", "macd_continue"}
    for preset in data["presets"]:
        assert preset["id"] != preset["rules"]


def test_a_rule_backtest_runs(client: TestClient, pro_account) -> None:
    response = client.post(
        "/api/v1/backtest",
        json={"rules": "ema_pullback", "symbol": "BTCUSDT", "timeframe": "15m", "bars": 300, "rr": 1.6},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["rules"] == "ema_pullback"
    assert isinstance(data["trades"], int)
    assert "win_rate" in data


def test_a_strategy_backtest_runs_and_reports_its_sample(client: TestClient, pro_account, monkeypatch) -> None:
    """Replay one catalog strategy without waiting on 40 real cycles.

    The cycle itself is covered by its own tests; here the point is the contract —
    the sample is reported, small samples hide the rate, and grading is real.
    """
    strategy_backtest._cache.clear()
    try:
        data = client.post(
            "/api/v1/backtest/strategy",
            json={"strategy": "smc.bos", "symbol": "BTCUSDT", "timeframe": "15m", "bars": 300, "samples": 8},
        ).json()["data"]
    finally:
        strategy_backtest._cache.clear()

    assert data["strategy"]["id"] == "smc.bos"
    assert data["samples"] >= 1
    assert data["trades"] == data["wins"] + data["losses"]
    # Under ten graded trades the rate is withheld rather than dressed up.
    if data["trades"] < 10:
        assert data["win_rate_visible"] is False
    assert "note" in data and "sampled" in data["note"].lower()


def test_unknown_strategy_is_a_clean_404(client: TestClient, pro_account) -> None:
    response = client.post(
        "/api/v1/backtest/strategy",
        json={"strategy": "nope.nothing", "symbol": "XAUUSD", "timeframe": "15m", "bars": 300, "samples": 6},
    )
    assert response.status_code == 404
    assert "no strategy" in response.json()["error"]["message"]


def test_the_replay_is_cached_per_closed_bar(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two identical requests must not burn the CPU twice; a new bar must."""
    from app.engines.strategies import discovery as discovery_module

    strategy_backtest._cache.clear()
    calls: list[int] = []
    real = discovery_module.discover

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(discovery_module, "discover", counting)
    try:
        first = strategy_backtest.run("smc.bos", symbol="BTCUSDT", timeframe="15m", bars=300, samples=6)
        after_first = len(calls)
        assert after_first == 6, "one detector run per sampled cut"
        second = strategy_backtest.run("smc.bos", symbol="BTCUSDT", timeframe="15m", bars=300, samples=6)
        assert len(calls) == after_first, "a cached replay must not run the cycle again"
        assert second["generated_at"] == first["generated_at"]
    finally:
        strategy_backtest._cache.clear()


def test_strategy_replay_uses_its_own_detector_and_prices_friction() -> None:
    """The strategy backtest replays the chosen strategy's detector, not the quorum.

    It used to run the full cycle and filter for the strategy afterwards, so every
    strategy but a handful reported zero trades. Replaying the detector itself
    gives that strategy a real sample, and friction is charged once (the grader is
    called with apply_costs=False) and reported per trade.
    """
    strategy_backtest._cache.clear()
    try:
        result = strategy_backtest.run("bo.donchian", symbol="BTCUSDT", timeframe="15m", bars=400, samples=40)
        assert result.get("samples") == 40
        assert result["trades"] >= 1, "a breakout strategy must produce trades on 400 bars"
        assert result["trades"] == result["wins"] + result["losses"]
        assert result["costs"]["priced_into_r"] is True
        assert result["costs"]["friction_r_per_trade"] > 0
        assert all("friction_r" in trade for trade in result["recent"])
    finally:
        strategy_backtest._cache.clear()
