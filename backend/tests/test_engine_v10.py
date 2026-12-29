"""Engine identity: every decision surface carries the same version."""

from __future__ import annotations

from types import SimpleNamespace

from app.services import analysis, grading, structural


def test_engine_v11_constants_are_set():
    assert structural.ENGINE_VERSION == "26.0.0"
    assert structural.GATE_ENGINE == "gate-ladder-v26"
    assert structural.GATE_ENGINE_LEGACY == "gate-ladder"
    assert "v26.0" in structural.ENGINE_LABEL
    assert structural.MIN_TRADE_READY_STRENGTH == 60
    assert structural.REJECT_TOUCH_ATR == 0.8
    assert structural.STOP_MAX_ATR == 2.5
    assert 0.5 <= structural.TP1_R <= 1.0
    assert 1.0 <= structural.TP2_R <= 1.5
    assert 1.5 < structural.TP3_R <= 2.0
    assert 2.0 < structural.TP4_R <= 2.5
    assert 2.5 < structural.TP5_R <= 3.0
    assert frozenset({"5m", "15m", "30m", "1h", "4h"}) == structural.TRADE_READY_TIMEFRAMES
    assert structural.MAX_ADX == 34.0
    assert structural.MAX_HTF_STRETCH_ATR == 1.2


def test_market_plan_and_analysis_expose_engine_v11(client):
    plan = client.get("/api/v1/markets/plan?symbol=XAUUSD&timeframe=15m").json()["data"]
    assert plan["engine"] == structural.GATE_ENGINE
    assert plan["engine_version"] == structural.ENGINE_VERSION
    assert plan["engine_label"] == structural.ENGINE_LABEL
    assert plan["source"] == "shared structural gate ladder"


def test_analysis_payload_carries_engine_v11():
    payload = analysis.analyze("XAUUSD", "15m")
    assert payload["engine"] == structural.GATE_ENGINE
    assert payload["engine_version"] == structural.ENGINE_VERSION
    assert payload["decision"]["engine_version"] == structural.ENGINE_VERSION


def test_grading_accepts_legacy_v1_to_v11_gate_engine_rows():
    legacy = SimpleNamespace(why_json='{"engine":"gate-ladder","tp2":2440}')
    current = SimpleNamespace(why_json='{"engine":"gate-ladder-v26","tp2":2440}')
    rows = [
        SimpleNamespace(why_json=f'{{"engine":"gate-ladder-{tag}","tp2":2440}}')
        for tag in ("v2", "v3", "v4", "v5", "v6", "v7", "v8", "v9", "v10", "v11", "v12", "v13", "v14", "v15", "v16", "v17", "v18", "v19", "v20", "v21", "v22", "v23", "v24", "v25", "v26")
    ]
    other = SimpleNamespace(why_json='{"engine":"other-engine"}')
    assert grading._is_gated_row(legacy) is True
    assert grading._is_gated_row(current) is True
    for row in rows:
        assert grading._is_gated_row(row) is True
    assert grading._is_gated_row(other) is False


def test_chart_analyzer_payload_and_signal_carry_engine_v11(monkeypatch):
    from tests.test_chart_read_signal import _bars, _prepare, _read

    _prepare(monkeypatch, _bars(drift=0.55, breakout=True))
    data = _read(symbol="BTCUSDT")
    assert data["engine"] == structural.GATE_ENGINE
    assert data["engine_version"] == structural.ENGINE_VERSION
    assert data["engine_label"] == structural.ENGINE_LABEL
    signal = data["signal"]
    if signal is not None:
        assert signal["engine"] == structural.GATE_ENGINE
        assert signal["engine_version"] == structural.ENGINE_VERSION
        assert signal["engine_label"] == structural.ENGINE_LABEL
    assert data["engine_label"] == "SABAY Engine v26.0"
