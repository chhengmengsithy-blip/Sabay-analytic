"""Card workflow: alerts arming, detail trail, track-record strip, quota honesty."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _card(client: TestClient) -> dict:
    symbols = ("XAUUSD", "BTCUSDT", "ETHUSDT", "EURUSD", "GBPUSD", "NAS100", "USO")
    timeframes = ("15m", "1h", "5m", "4h")
    for i in range(28):
        response = client.post(
            "/api/v1/cards/analyze",
            json={"symbol": symbols[i % len(symbols)], "timeframe": timeframes[i % len(timeframes)]},
        )
        if response.status_code == 402:
            continue
        assert response.status_code == 200, response.text
        payload = response.json()["data"]
        if payload["card"]["kind"] != "REFUSED":
            return payload
    raise AssertionError("no publishable card produced")


def test_card_analyze_returns_alerts_and_arm_is_idempotent(client: TestClient, account):
    payload = _card(client)
    card = payload["card"]
    assert isinstance(payload["alerts"], list)

    first = client.post(f"/api/v1/cards/{card['id']}/arm")
    assert first.status_code == 200, first.text
    armed = first.json()["data"]
    assert armed["limit"] >= 1
    levels = [round(float(a["level"]), 6) for a in armed["alerts"]]
    assert round(float(card["alert_at"]), 6) in levels
    assert round(float(card["stop"]), 6) in levels
    assert round(float(card["tp1"]), 6) in levels
    assert armed["used"] == len(armed["alerts"])

    second = client.post(f"/api/v1/cards/{card['id']}/arm")
    assert second.status_code == 200, second.text
    again = second.json()["data"]
    assert again["count"] == 0
    assert set(again["already_armed"]) == {"entry", "stop", "tp1"}

    detail = client.get(f"/api/v1/cards/{card['id']}").json()["data"]
    assert detail["card"]["id"] == card["id"]
    assert any(event["kind"] == "alerts_armed" for event in detail["events"])
    assert len(detail["alerts"]) == len(armed["alerts"])


def test_arm_respects_the_alert_limit(client: TestClient, account):
    payload = _card(client)
    card = payload["card"]
    listed = client.get("/api/v1/alerts").json()["data"]
    limit = listed["limit"]
    # Fill the allowance with ordinary price alerts, leaving no room for new ones.
    used = len(listed["alerts"])
    for index in range(max(0, limit - used)):
        created = client.post(
            "/api/v1/alerts",
            json={"symbol": "XAUUSD", "kind": "Price", "level": 9000 + index},
        )
        assert created.status_code == 201, created.text

    response = client.post(f"/api/v1/cards/{card['id']}/arm")
    assert response.status_code == 402
    assert response.json()["error"]["code"] == "quota_exceeded"


def test_track_record_exposes_recent_closed_results(client: TestClient):
    data = client.get("/api/v1/track-record?window=all").json()["data"]
    assert "recent_closed" in data
    assert isinstance(data["recent_closed"], list)
    assert len(data["recent_closed"]) <= 5
    for row in data["recent_closed"]:
        assert row["closed_at"] is not None
        assert row["r_multiple"] is not None


def test_markets_analysis_does_not_spend_a_signal(client: TestClient, pro_account):
    before = client.get("/api/v1/me/usage").json()["data"]["signals"]["used"]
    response = client.get("/api/v1/markets/analysis?symbol=XAUUSD&timeframe=15m&risk=Medium")
    assert response.status_code == 200, response.text
    after = client.get("/api/v1/me/usage").json()["data"]["signals"]["used"]
    assert after == before
