"""API contracts for the market endpoints: freshness fields and closed/forming split.

The chart depends on these fields; engines depend on `candles` staying closed-only.
"""

from __future__ import annotations

import time


def test_candles_payload_has_contract(client):
    response = client.get("/api/v1/markets/candles?symbol=XAUUSD&timeframe=15m&count=60")
    assert response.status_code == 200
    data = response.json()["data"]

    for key in ("symbol", "timeframe", "digits", "live", "quote", "source", "candles", "forming"):
        assert key in data, key
    for key in ("data_status", "provider", "provider_symbol", "received_at", "provider_ts", "age_ms", "cache_age_ms"):
        assert key in data, key

    assert data["data_status"] in {"LIVE", "DELAYED", "STALE", "OFFLINE", "UNAVAILABLE"}
    if data["candles"]:
        bar = data["candles"][-1]
        assert bar["is_closed"] is True
        assert {"t", "o", "h", "l", "c"} <= set(bar)
        assert bar["t"] <= data["forming"]["t"] if data["forming"] else True
    if data["forming"]:
        assert data["forming"]["is_closed"] is False


def test_quotes_payload_reports_freshness(client, monkeypatch):
    from app.services import feed

    # Never hit a provider from a test: seed the cache with a live-shaped quote.
    stamp = int(time.time() * 1000)

    def fake_refresh(symbol: str):
        return {
            "symbol": symbol,
            "price": 3800.0,
            "change_pct": 0.1,
            "prev_close": 3790.0,
            "provider": "yahoo",
            "ticker": "GC=F",
            "note": "test",
            "ts": stamp,
            "provider_ts": stamp,
            "fetched_at": stamp,
            "received_at": stamp,
            "provider_age_ms": 0,
            "cache_age_ms": 0,
            "data_status": "LIVE",
        }

    monkeypatch.setattr(feed, "refresh_quote", fake_refresh)
    monkeypatch.setattr(feed, "quote", lambda symbol: fake_refresh(symbol))

    response = client.get("/api/v1/markets/quotes")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["quotes"], "every symbol answers, live or honestly unavailable"

    quote = data["quotes"][0]
    for key in ("symbol", "price", "change_pct", "provider", "ticker", "data_status", "provider_age_ms", "cache_age_ms"):
        assert key in quote, key
    assert quote["data_status"] in {"LIVE", "DELAYED", "STALE", "OFFLINE", "UNAVAILABLE"}


def test_diagnostics_endpoint(client):
    response = client.get("/api/v1/markets/diagnostics")
    assert response.status_code == 200
    data = response.json()["data"]

    assert data["refresh"]["quote_target_s"] == 2.0
    assert data["refresh"]["candle_target_s"] == 6.0
    assert "XAUUSD" in data["symbols"]
    symbol = data["symbols"]["XAUUSD"]
    assert symbol["provider"] in {"yahoo", "biquote", "binance"}
    assert "breaker" in symbol
    # no secrets ever leave this endpoint
    blob = response.text.lower()
    for secret_word in ("api_key", "apikey", "secret", "token", "password"):
        assert secret_word not in blob


def test_analysis_records_its_data_snapshot(client, monkeypatch):
    """A stored read must say which bars produced it — and forming bars are out."""
    from app.services import feed

    now = int(time.time() * 1000)
    bars = [{"t": now - (60 - i) * 900_000, "o": 3800.0, "h": 3802.0, "l": 3798.0, "c": 3801.0, "v": 1.0} for i in range(60)]
    monkeypatch.setattr(
        feed,
        "chart_bars",
        lambda symbol, timeframe, count: {
            "candles": bars,
            "forming": {"t": now, "o": 3801, "h": 3803, "l": 3800, "c": 3802, "is_closed": False},
            "provider": "yahoo",
            "provider_symbol": "GC=F",
            "received_at": now,
            "provider_ts": bars[-1]["t"],
            "age_ms": 0,
            "cache_age_ms": 0,
            "data_status": "LIVE",
        },
    )

    data = client.get("/api/v1/markets/analysis?symbol=XAUUSD&timeframe=15m&risk=Medium").json()["data"]
    snapshot = data["snapshot"]

    assert snapshot["provider"] == "yahoo"
    assert snapshot["provider_symbol"] == "GC=F"
    assert snapshot["forming_excluded"] is True
    assert snapshot["closed_bars"] == 60
    assert snapshot["data_status"] == "LIVE"
    assert snapshot["received_at"] <= int(time.time() * 1000)


def test_market_plan_is_the_shared_decision_and_costs_no_quota(client, account):
    """The Chart page reads the same gate-ladder plan Terminal and the Analyzer use."""
    plan_response = client.get("/api/v1/markets/plan?symbol=XAUUSD&timeframe=15m&risk=Medium")
    assert plan_response.status_code == 200
    plan = plan_response.json()["data"]
    analysis = client.get("/api/v1/markets/analysis?symbol=XAUUSD&timeframe=15m&risk=Medium").json()["data"]
    decision = analysis["decision"]
    for key in ("direction", "entry", "stop", "tp1", "tp2", "rr", "tier", "trade_ready"):
        assert plan[key] == decision.get(key), key
    assert plan["source"] == "shared structural gate ladder"
    assert "quota" not in plan


def test_gold_focus_reads_all_timeframes_without_quota(client):
    response = client.get("/api/v1/markets/gold-focus")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["symbol"] == "XAUUSD"
    assert data["engine"] and data["engine_version"] and data["engine_label"]
    assert [row["timeframe"] for row in data["rows"]] == ["5m", "15m", "30m", "1h", "4h"]
    for row in data["rows"]:
        assert "trade_ready" in row and "grade" in row and "warnings" in row
        assert isinstance(row["warnings"], list)
    if data["ready"]:
        assert data["best"] is not None
        assert data["best"]["trade_ready"] is True
        assert data["best"]["strength_score"] == max(
            row["strength_score"] or 0 for row in data["rows"] if row["trade_ready"]
        )
    else:
        assert data["best"] is None
    assert "quota" not in data
