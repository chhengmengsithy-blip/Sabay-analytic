"""Agent jobs pass caller-supplied account/contract specs into the risk agent."""

from __future__ import annotations

import asyncio

from app.api import agents as agents_api


def test_agents_job_forwards_sizing_inputs(monkeypatch):
    captured: dict = {}

    class DummyOutcome:
        def model_dump(self, **kwargs):
            return {"symbol": "XAUUSD", "timeframe": "15m", "status": "completed"}

    async def fake_analyze_six(symbol, timeframe, **kwargs):
        captured.update({"symbol": symbol, "timeframe": timeframe, **kwargs})
        return DummyOutcome()

    monkeypatch.setattr(agents_api.six_agents, "analyze_six", fake_analyze_six)
    agents_api._AGENT_JOBS["job-test"] = {
        "status": "running",
        "started": 0,
        "user_id": None,
        "symbol": "XAUUSD",
        "timeframe": "15m",
        "events": [],
        "data": None,
        "error": None,
    }
    account = {"balance": 10000.0, "risk_percent": 0.75}
    contract = {
        "symbol": "XAUUSD",
        "asset_class": "metals",
        "contract_size": 100.0,
        "tick_size": 0.01,
        "tick_value": 1.0,
        "min_lot": 0.01,
        "lot_step": 0.01,
    }
    try:
        asyncio.run(
            agents_api._run_agents_job(
                "job-test",
                symbol="XAUUSD",
                timeframe="15m",
                risk="Medium",
                profile="medium",
                style="intraday",
                include_strategy_cycle=False,
                memory=None,
                user_id=None,
                account=account,
                contract=contract,
                spread=0.25,
            )
        )
        job = agents_api._AGENT_JOBS["job-test"]
    finally:
        agents_api._AGENT_JOBS.pop("job-test", None)

    assert captured["account"] == account
    assert captured["contract"] == contract
    assert captured["spread"] == 0.25
    assert job["status"] == "done"
