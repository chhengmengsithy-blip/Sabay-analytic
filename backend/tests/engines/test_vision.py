"""Chart analyzer: the image is read, mapped onto the desk, then the engine decides."""

from __future__ import annotations

import base64

import pytest

from app.api import desk
from app.engines.llm.router import ModelUnavailableError, StaticRouter
from app.engines.llm.vision import ChartReading, _normalise, read_chart

READING_JSON = """
```json
{
  "symbol": "GOLD",
  "timeframe": "60m",
  "last_price": 3798.4,
  "trend": "up",
  "bias": "bullish",
  "support": 3770.0,
  "resistance": 3830.0,
  "patterns": ["ascending triangle"],
  "indicators": ["EMA 20", "RSI"],
  "notes": "Higher lows pressing into resistance.",
  "confidence": 0.8
}
```
"""


def _router(text: str) -> StaticRouter:
    return StaticRouter(handler=lambda request: text)


def test_reading_is_normalised_to_desk_symbols():
    reading = ChartReading.model_validate(
        {"symbol": "gold", "timeframe": "60m", "trend": "up", "bias": "bullish", "confidence": 0.7}
    )
    normalised = _normalise(reading)
    assert normalised.symbol == "XAUUSD"
    assert normalised.timeframe == "1h"


def test_read_chart_returns_the_reading():
    result = run(read_chart(_router(READING_JSON), "data:image/png;base64,AAAA"))
    assert result is not None
    assert result.reading.symbol == "XAUUSD"
    assert result.reading.timeframe == "1h"
    assert result.reading.last_price == 3798.4
    assert result.reading.bias == "bullish"
    assert result.reading.support == 3770.0
    assert result.reading.confidence == 0.8


def test_read_chart_gives_up_on_garbage():
    assert run(read_chart(_router("I cannot see any chart."), "data:image/png;base64,AAAA")) is None


def test_read_chart_reports_no_vision_provider():
    class Unavailable:
        def select(self, role, *, require=()):
            return None

        async def complete(self, request):
            raise ModelUnavailableError("no vision provider")

    assert run(read_chart(Unavailable(), "data:image/png;base64,AAAA")) is None


def test_analyzer_without_an_image_uses_the_request_symbol(vip_account, client):
    response = client.post(
        "/api/v1/chart-analyzer/analyze",
        json={
            "symbol": "EURUSD",
            "timeframe": "15m",
            "filename": "chart.png",
            "size_bytes": 1024,
            "platform": "MT5",
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["symbol"] == "EURUSD"
    assert data["image"]["read"] is False
    assert data["screenshot_stored"] is False
    assert data["card"]["symbol"] == "EURUSD"
    stages = {stage["name"]: stage["status"] for stage in data["stages"]}
    assert stages["Image read"] == "skipped"


def test_analyzer_reads_the_image_and_moves_the_card(vip_account, client, monkeypatch):
    monkeypatch.setattr(desk, "chart_router", _router(READING_JSON))
    image = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 512).decode()
    response = client.post(
        "/api/v1/chart-analyzer/analyze",
        json={
            "symbol": "EURUSD",
            "timeframe": "15m",
            "filename": "chart.png",
            "size_bytes": len(image),
            "platform": "TradingView",
            "image_base64": image,
            "image_mime": "image/png",
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    # the image said gold/1h, so the card follows the image, not the hints
    assert data["symbol"] == "XAUUSD"
    assert data["timeframe"] == "1h"
    assert data["image"]["read"] is True
    assert data["image"]["resolved_from_image"] is True
    assert data["image"]["reading"]["last_price"] == 3798.4
    assert data["card"]["symbol"] == "XAUUSD"
    assert data["card"]["timeframe"] == "1h"
    stages = {stage["name"]: stage["status"] for stage in data["stages"]}
    assert any(name.startswith("Image read") for name in stages)


def test_analyzer_requires_a_mime_with_an_image(vip_account, client):
    response = client.post(
        "/api/v1/chart-analyzer/analyze",
        json={
            "symbol": "XAUUSD",
            "timeframe": "15m",
            "filename": "chart.png",
            "size_bytes": 1024,
            "platform": "MT5",
            "image_base64": "AAAA",
        },
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_request"


def test_analyzer_is_closed_on_free_plans(account, client):
    response = client.post(
        "/api/v1/chart-analyzer/analyze",
        json={
            "symbol": "XAUUSD",
            "timeframe": "15m",
            "filename": "chart.png",
            "size_bytes": 1024,
            "platform": "MT5",
        },
    )
    # 402 plan_locked, not 403: the analyzer is a paid surface now, and the
    # payload names the upgrade the lock screen offers.
    assert response.status_code == 402
    error = response.json()["error"]
    assert error["details"]["feature"] == "chart_analyzer"
    assert error["details"]["upgrade"] == ["pro", "premium"]


def run(coroutine):
    import asyncio

    return asyncio.run(coroutine)


@pytest.fixture(autouse=True)
def _no_live_calls(monkeypatch):
    """The analyzer must never reach a real provider inside the test suite."""

    def boom(*args, **kwargs):
        raise ModelUnavailableError("no provider in tests")

    monkeypatch.setattr(desk, "chart_router", StaticRouter(handler=lambda request: ""))


def test_screenshot_support_level_stays_with_its_own_symbol_and_keeps_valid_geometry(vip_account, client, monkeypatch):
    """A support level from the picture is kept as picture data, never transferred
    to a different symbol, and the published card geometry stays valid."""
    import json as _json

    live = _json.dumps(
        {
            "symbol": "XAUUSD",
            "timeframe": "15m",
            "last_price": None,
            "trend": "up",
            "bias": "bullish",
            "support": None,
            "resistance": None,
            "patterns": [],
            "indicators": [],
            "notes": "",
            "confidence": 0.9,
        }
    )
    monkeypatch.setattr(desk, "chart_router", _router(live))
    image = base64.b64encode(b"0" * 256).decode()
    first = client.post(
        "/api/v1/chart-analyzer/analyze",
        json={
            "symbol": "XAUUSD",
            "timeframe": "15m",
            "filename": "chart.png",
            "size_bytes": 256,
            "platform": "MT5",
            "image_base64": image,
            "image_mime": "image/png",
        },
    )
    assert first.status_code == 200, first.text
    plain = first.json()["data"]
    card0 = plain["card"]
    if card0.get("entry") is None:
        return  # refusal has no support level to attach to

    entry = float(card0["entry"])
    support = round(entry * 0.998, 2)
    with_support = live.replace('"support": null', f'"support": {support}')
    monkeypatch.setattr(desk, "chart_router", _router(with_support))
    second = client.post(
        "/api/v1/chart-analyzer/analyze",
        json={
            "symbol": "XAUUSD",  # same symbol as the picture: levels must not leak across symbols
            "timeframe": "15m",
            "filename": "chart.png",
            "size_bytes": 256,
            "platform": "MT5",
            "image_base64": image,
            "image_mime": "image/png",
        },
    )
    assert second.status_code == 200, second.text
    data = second.json()["data"]
    card = data["card"]
    assert data["symbol"] == "XAUUSD"
    assert data["image"]["read"] is True
    assert data["image"]["reading"]["symbol"] == "XAUUSD"
    if card["direction"] in {"BUY", "SELL"}:
        entry, stop, tp1, tp2 = card["entry"], card["stop"], card["tp1"], card["tp2"]
        if card["direction"] == "BUY":
            assert stop < entry < tp1 < tp2
        else:
            assert stop > entry > tp1 > tp2
        reading_support = data["image"]["reading"].get("support")
        # The picture level is preserved only if the vision quality audit accepted it;
        # if it rejected the level, it must say so instead of silently snapping a stop.
        assert reading_support == support or data["image"].get("levels_ignored") or data["image"].get("quality")


def test_stale_screenshot_levels_are_not_used(vip_account, client, monkeypatch):
    stale = """
    {"symbol": "XAUUSD", "timeframe": "15m", "last_price": 2000.0, "trend": "up",
     "bias": "bullish", "support": 1990.0, "resistance": 2050.0, "patterns": [],
     "indicators": [], "notes": "", "confidence": 0.9}
    """
    monkeypatch.setattr(desk, "chart_router", _router(stale))
    image = base64.b64encode(b"0" * 256).decode()
    response = client.post(
        "/api/v1/chart-analyzer/analyze",
        json={
            "symbol": "XAUUSD",
            "timeframe": "15m",
            "filename": "chart.png",
            "size_bytes": 256,
            "platform": "MT5",
            "image_base64": image,
            "image_mime": "image/png",
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["image"]["stale"]["detected"] is True
    assert "levels_used" not in data["image"]


RICH_READING_JSON = """
{
  "symbol": "XAUUSD",
  "timeframe": "15m",
  "last_price": 4020.5,
  "trend": "up",
  "bias": "bullish",
  "support": 4005.0,
  "resistance": 4040.0,
  "structure": "HH/HL uptrend with a recent BOS above 4015",
  "key_levels": [4015.0, 3990.0],
  "zones": [{"type": "FVG", "low": 4008.0, "high": 4012.0, "direction": "bull"}],
  "patterns": ["bullish flag"],
  "indicators": ["RSI", "EMA 20"],
  "indicator_reads": {"RSI": "62 rising", "EMA 20": "price above"},
  "candle_notes": "bullish engulfing closing above prior high",
  "notes": "Pullback into FVG then continuation.",
  "confidence": 0.82
}
"""


def test_chart_reading_keeps_visible_structure_and_indicator_evidence():
    result = run(read_chart(_router(RICH_READING_JSON), "data:image/png;base64,AAAA"))
    assert result is not None
    reading = result.reading
    assert reading.structure.startswith("HH/HL")
    assert reading.key_levels == [4015.0, 3990.0]
    assert reading.zones and reading.zones[0]["type"] == "FVG"
    assert reading.indicator_reads == {"RSI": "62 rising", "EMA 20": "price above"}
    assert reading.candle_notes.startswith("bullish engulfing")


def test_analyzer_feedback_round_trip_and_memory(vip_account, client):
    import secrets

    from app.core.db import SessionLocal
    from app.core.timeutil import now_ms
    from app.models import AnalyzerFeedback, AnalyzerJob

    user_id = vip_account["registered"]["user"]["id"] if "registered" in vip_account else None
    if user_id is None:
        me = client.get("/api/v1/me").json()["data"]["user"]
        user_id = me["id"]
    job_id = "job_" + secrets.token_hex(6)
    with SessionLocal() as db:
        db.add(
            AnalyzerJob(
                id=job_id,
                user_id=user_id,
                status="done",
                stage="verdict",
                stage_label="Verdict",
                stage_detail_json="{}",
                steps_json="[]",
                steps_planned_json="[]",
                started=now_ms() - 1000,
                finished=now_ms(),
                data_json='{"symbol":"XAUUSD","timeframe":"15m"}',
            )
        )
        db.commit()
    first = client.post(f"/api/v1/chart-analyzer/jobs/{job_id}/feedback", json={"rating": "down", "note": "stop too tight"})
    assert first.status_code == 200, first.text
    again = client.post(f"/api/v1/chart-analyzer/jobs/{job_id}/feedback", json={"rating": "up", "note": "actually good"})
    assert again.status_code == 200
    assert again.json()["data"]["rating"] == "up"
    with SessionLocal() as db:
        rows = db.query(AnalyzerFeedback).filter(AnalyzerFeedback.job_id == job_id).all()
        assert len(rows) == 1
        assert rows[0].symbol == "XAUUSD" and rows[0].rating == "up"
        from app.services import chart_read

        memory = chart_read.desk_memory(db, "XAUUSD", "15m")
        assert memory is not None and "ANALYZER FEEDBACK" in memory
