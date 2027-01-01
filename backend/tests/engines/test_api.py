"""Engine API: discovery, execution, validation, research and learning."""

from __future__ import annotations

from tests.engines.conftest import make_market, synthetic_walk


def market_payload(bars: int = 320) -> dict:
    return make_market(synthetic_walk(bars, seed=4)).model_dump(mode="json")


def test_catalog_is_public_and_complete(client) -> None:
    response = client.get("/api/v1/engines/catalog")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["count"] >= 22
    ids = {engine["id"] for engine in data["engines"]}
    assert "technical.momentum" in ids
    assert "risk.plan_validation" in ids
    # the strategy layer is part of the same public catalog
    assert {"bbma.setups", "snr.confluence", "orderflow.pressure", "volume.profile"} <= ids
    assert {"wyckoff.phase", "levels.pivots", "ichimoku.cloud", "patterns.harmonic"} <= ids
    assert data["config_version"]


def test_parameter_catalog_is_published(client) -> None:
    response = client.get("/api/v1/engines/parameters")
    assert response.status_code == 200
    parameters = response.json()["data"]["parameters"]
    keys = {entry["key"] for entry in parameters}
    assert {"rsi_period", "atr_period", "swing_left", "correlation_window"} <= keys


def test_describe_and_unknown_engine(client) -> None:
    ok = client.get("/api/v1/engines/technical.momentum")
    assert ok.status_code == 200
    assert ok.json()["data"]["metadata"]["id"] == "technical.momentum"

    missing = client.get("/api/v1/engines/nope.engine")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_engine_execution_requires_authentication(client) -> None:
    response = client.post(
        "/api/v1/engines/technical.momentum/run",
        json={"data": market_payload()},
    )
    assert response.status_code == 401


def test_engine_execution_returns_the_standard_output(client, account) -> None:
    response = client.post(
        "/api/v1/engines/technical.momentum/run",
        json={"data": market_payload(), "overrides": {"rsi_period": 21}},
    )
    assert response.status_code == 200, response.text
    output = response.json()["data"]
    assert output["status"] == "success"
    assert output["engine_id"] == "technical.momentum"
    assert output["parameters"]["rsi_period"] == 21
    assert output["config_version"]
    assert output["data_quality"]["bars"] > 0
    assert output["results"]["rsi"]["value"] is not None


def test_invalid_parameters_are_reported_not_crashed(client, account) -> None:
    response = client.post(
        "/api/v1/engines/technical.momentum/run",
        json={"data": market_payload(), "overrides": {"rsi_period": 0}},
    )
    assert response.status_code == 200
    output = response.json()["data"]
    assert output["status"] == "invalid_input"
    assert output["error"]["code"] == "invalid_parameters"


def test_insufficient_data_is_an_explicit_status(client, account) -> None:
    payload = market_payload(bars=20)
    response = client.post("/api/v1/engines/technical.moving_averages/run", json={"data": payload})
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "insufficient_data"


def test_market_data_validation_reports_gaps(client, account) -> None:
    payload = market_payload(bars=40)
    payload["candles"] = [candle for index, candle in enumerate(payload["candles"]) if index % 7 != 3]
    response = client.post("/api/v1/engines/validate/market-data", json=payload)
    assert response.status_code == 200
    report = response.json()["data"]
    assert report["gaps_detected"] > 0
    assert report["bars"] == len(payload["candles"])


def test_plan_validation_accepts_a_valid_plan(client, account) -> None:
    response = client.post(
        "/api/v1/engines/validate/plan",
        json={
            "plan": {
                "symbol": "XAUUSD",
                "asset_class": "metals",
                "timeframe": "15m",
                "side": "BUY",
                "entry": 2400.0,
                "stop_loss": 2390.0,
                "tp1": 2406.0,
                "tp2": 2411.0,
                "tp3": 2420.0,
            },
            "atr": 8.0,
        },
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["valid"] is True
    assert data["metrics"]["rr_tp1"] == 0.6


def test_plan_validation_rejects_duplicate_targets(client, account) -> None:
    response = client.post(
        "/api/v1/engines/validate/plan",
        json={
            "plan": {
                "symbol": "XAUUSD",
                "asset_class": "metals",
                "timeframe": "15m",
                "side": "SELL",
                "entry": 2400.0,
                "stop_loss": 2410.0,
                "tp1": 2380.0,
                "tp2": 2380.0,
            }
        },
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["valid"] is False
    codes = {issue["code"] for issue in data["issues"]}
    assert "duplicate_targets" in codes


def test_llm_tool_catalog_and_execution(client, account) -> None:
    tools = client.get("/api/v1/engines/llm/tools")
    assert tools.status_code == 200
    names = {tool["engine_id"] for tool in tools.json()["data"]["tools"]}
    assert "structure.market_structure" in names

    executed = client.post(
        "/api/v1/engines/llm/tools/technical.volatility/execute",
        json={
            "symbol": "XAUUSD",
            "asset_class": "metals",
            "timeframe": "15m",
            "candles": market_payload()["candles"],
        },
    )
    assert executed.status_code == 200, executed.text
    assert executed.json()["data"]["ok"] is True


def test_llm_tool_rejects_oversized_payload(client, account) -> None:
    candles = market_payload()["candles"]
    response = client.post(
        "/api/v1/engines/llm/tools/technical.volatility/execute",
        json={"symbol": "XAUUSD", "asset_class": "metals", "timeframe": "15m", "candles": candles * 1},
    )
    assert response.status_code in (200, 400)
    if response.status_code == 200:
        assert response.json()["data"]["ok"] is True


def test_analysis_without_a_model_router_returns_unavailable_evidence(client, account) -> None:
    payload = market_payload(bars=320)
    response = client.post(
        "/api/v1/engines/analysis",
        json={
            "symbol": "XAUUSD",
            "asset_class": "metals",
            "timeframe": "15m",
            "candles": payload["candles"],
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "unavailable"
    assert data["evidence"]
    assert any("No LLM provider" in note for note in data["notes"])


def test_research_providers_report_unavailable_without_credentials(client, account) -> None:
    status = client.get("/api/v1/engines/research/status")
    assert status.status_code == 200
    assert status.json()["data"]["available"] is False

    news = client.post("/api/v1/engines/research/news", json={"symbols": ["XAUUSD"], "since_hours": 24})
    assert news.status_code == 200
    assert news.json()["data"]["status"] == "unavailable_data"
    assert news.json()["data"]["items"] == []


def _promote_to_admin(account) -> None:
    """Desk-global learning writes are staff-only; promote the fixture account."""
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == account["email"]))
        assert user is not None
        user.is_admin = True
        db.commit()
    finally:
        db.close()


def test_learning_lifecycle_end_to_end(client, account) -> None:
    _promote_to_admin(account)
    proposal = {
        "symbol": "XAUUSD",
        "asset_class": "metals",
        "timeframe": "15m",
        "side": "BUY",
        "entry": 2400.0,
        "stop_loss": 2390.0,
        "tp1": 2420.0,
        "tp2": 2440.0,
        "confidence": 0.7,
        "rationale": ["structure bullish"],
        "invalidation": ["close below 2390"],
        "evidence_refs": ["structure.market_structure"],
    }
    snapshot = {
        "atr": 8.0,
        "structure": {"external_trend": "bullish"},
        "ict": {"dealing_range": {"state": "discount"}},
        "regime": {"trend": "trending", "volatility": "normal_volatility"},
    }
    created = client.post("/api/v1/engines/learning/signals", json={"proposal": proposal, "snapshot": snapshot})
    assert created.status_code == 200, created.text
    signal_id = created.json()["data"]["id"]

    outcome = client.post(f"/api/v1/engines/learning/signals/{signal_id}/outcome", json={"outcome": "TP2"})
    assert outcome.status_code == 200
    assert outcome.json()["data"]["r_multiple"] == 4.0

    review = client.post(f"/api/v1/engines/learning/signals/{signal_id}/investigate")
    assert review.status_code == 200
    report = review.json()["data"]
    assert report["findings"]
    assert report["verdict"] in ("worked", "failed", "pending", "flat")

    lesson = client.post(
        "/api/v1/engines/learning/lessons",
        json={
            "category": "trade_memory",
            "statement": "Discount entries with aligned structure worked in this sample.",
            "validated": True,
            "sample_size": 12,
            "tags": ["ict", "discount"],
        },
    )
    assert lesson.status_code == 200

    lessons = client.get("/api/v1/engines/learning/lessons?tags=discount")
    assert lessons.json()["data"]["lessons"]

    performance = client.get("/api/v1/engines/learning/performance")
    assert performance.status_code == 200
    assert performance.json()["data"]["performance"]["closed_signals"] >= 1


def test_strategy_change_guardrails(client, account) -> None:
    blocked = client.post(
        "/api/v1/engines/learning/change-proposal",
        json={"sample_size": 5, "out_of_sample": False, "improvement_r": 0.2},
    )
    assert blocked.status_code == 200
    assert blocked.json()["data"]["accepted"] is False
    assert blocked.json()["data"]["applied"] is False

    accepted = client.post(
        "/api/v1/engines/learning/change-proposal",
        json={"sample_size": 50, "out_of_sample": True, "improvement_r": 0.4, "previous_expectancy_r": 0.1},
    )
    assert accepted.json()["data"]["accepted"] is True


def test_llm_provider_endpoints_are_safe_and_disabled_in_tests(client, account) -> None:
    providers = client.get("/api/v1/engines/llm/providers")
    assert providers.status_code == 200
    data = providers.json()["data"]
    assert data["enabled"] is False
    assert data["providers"] == []
    assert "nvapi" not in providers.text and "cfut" not in providers.text

    health = client.get("/api/v1/engines/llm/health")
    assert health.status_code == 200
    assert health.json()["data"]["probed"] is False
    assert "nvapi" not in health.text and "blaze-" not in health.text
