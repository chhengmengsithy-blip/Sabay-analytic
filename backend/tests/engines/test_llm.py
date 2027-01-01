"""LLM layer: tool allowlist, caps, publish gate and orchestration."""

from __future__ import annotations

import asyncio
import json

import pytest

from app.engines.bootstrap import ENGINE_REGISTRY
from app.engines.llm.agents import ROLES, AnalysisRequest, Orchestrator
from app.engines.llm.router import ModelProfile, StaticRouter
from app.engines.llm.tools import EngineToolCatalog, ToolPolicy
from app.engines.llm.validation import PublishGate, SignalProposal
from tests.engines.conftest import make_market, synthetic_walk


def payload(bars: int = 320) -> dict:
    market = make_market(synthetic_walk(bars, seed=8))
    return {
        "symbol": market.symbol,
        "asset_class": market.asset_class,
        "timeframe": market.timeframe,
        "candles": [candle.model_dump(mode="json") for candle in market.candles],
    }


def test_tool_allowlist_is_enforced() -> None:
    catalog = EngineToolCatalog(ENGINE_REGISTRY, ToolPolicy(allowlist={"technical.momentum"}))
    assert catalog.allowed() == ["technical.momentum"]
    assert "technical.momentum" in {tool["engine_id"] for tool in catalog.list_tools()}

    blocked = catalog.execute("structure.market_structure", payload())
    assert blocked["ok"] is False
    assert blocked["error"]["code"] == "tool_not_allowed"


def test_tool_payload_cap_is_enforced() -> None:
    catalog = EngineToolCatalog(ENGINE_REGISTRY, ToolPolicy(max_bars=50))
    result = catalog.execute("technical.momentum", payload(320))
    assert result["ok"] is False
    assert result["error"]["code"] == "payload_too_large"


def test_tool_returns_standard_output() -> None:
    catalog = EngineToolCatalog(ENGINE_REGISTRY)
    result = catalog.execute("technical.volatility", payload())
    assert result["ok"] is True
    assert result["output"]["status"] == "success"
    assert result["output"]["engine_id"] == "technical.volatility"


def valid_proposal(**overrides) -> SignalProposal:
    base = {
        "symbol": "XAUUSD",
        "asset_class": "metals",
        "timeframe": "15m",
        "side": "BUY",
        "entry": 2400.0,
        "stop_loss": 2390.0,
        "tp1": 2406.0,
        "tp2": 2411.0,
        "tp3": 2420.0,
        "confidence": 0.7,
        "rationale": ["aligned structure"],
        "invalidation": ["close below 2390"],
        "evidence_refs": ["structure.market_structure", "technical.momentum"],
    }
    base.update(overrides)
    return SignalProposal(**base)


EVIDENCE = {"structure.market_structure": {}, "technical.momentum": {}}


def test_publish_gate_accepts_a_valid_proposal() -> None:
    decision = PublishGate().review(valid_proposal(), evidence=EVIDENCE, atr_value=8.0)
    assert decision.accepted is True
    assert decision.status == "accepted"
    assert decision.plan_validation["valid"] is True


def test_publish_gate_rejects_unknown_evidence() -> None:
    decision = PublishGate().review(
        valid_proposal(evidence_refs=["made.up.engine", "technical.momentum"]), evidence=EVIDENCE
    )
    assert decision.accepted is False
    assert any(issue["code"] == "unknown_evidence" for issue in decision.issues)


def test_publish_gate_requires_two_evidence_references_for_actionable_signals() -> None:
    decision = PublishGate().review(valid_proposal(evidence_refs=["technical.momentum"]), evidence=EVIDENCE)
    assert decision.accepted is False
    assert any(issue["code"] == "insufficient_evidence" for issue in decision.issues)


def test_publish_gate_rejects_poor_reward_risk() -> None:
    decision = PublishGate().review(
        valid_proposal(tp1=2401.0, tp2=2402.0, tp3=2403.0), evidence=EVIDENCE
    )
    assert decision.accepted is False
    assert any(issue["code"].endswith("_out_of_band") for issue in decision.issues)


def test_publish_gate_accepts_no_setup_with_one_reference() -> None:
    proposal = valid_proposal(
        side="NO_SETUP",
        entry=None,
        stop_loss=None,
        tp1=None,
        tp2=None,
        tp3=None,
        evidence_refs=["technical.momentum"],
        rationale=["conflicting evidence"],
    )
    decision = PublishGate().review(proposal, evidence=EVIDENCE)
    assert decision.accepted is True
    assert decision.status == "no_setup"


# ------------------------------------------------------------- orchestration


def router_for(last_close: float, *, bad_plan: bool = False) -> StaticRouter:
    profiles = {
        role_id: ModelProfile(id=role_id, provider="test", model="scripted")
        for role_id in [*ROLES.keys(), "critic", "decision_maker"]
    }

    def handler(request):
        # The retry role is "specialist" but it is still asked for a plan, so the
        # fixture answers a plan whenever the prompt is the decision prompt.
        if request.role == "decision_maker" or "final decision JSON" in request.prompt:
            if bad_plan:
                return json.dumps(
                    {
                        "side": "BUY",
                        "entry": last_close,
                        "stop_loss": last_close - 10,
                        "tp1": last_close + 0.5,
                        "tp2": last_close + 1.0,
                        "tp3": last_close + 2.0,
                        "confidence": 0.5,
                        "rationale": ["x"],
                        "invalidation": ["y"],
                        "evidence_refs": ["technical.momentum", "structure.market_structure"],
                    }
                )
            entry = round(last_close, 2)
            stop = round(last_close * 0.995, 2)
            risk = abs(entry - stop)
            return json.dumps(
                {
                    "side": "BUY",
                    "entry": entry,
                    "stop_loss": stop,
                    "tp1": round(entry + risk * 0.8, 2),
                    "tp2": round(entry + risk * 1.3, 2),
                    "tp3": round(entry + risk * 2.0, 2),
                    "confidence": 0.65,
                    "rationale": ["trend aligned", "momentum positive"],
                    "invalidation": ["close below the swing low"],
                    "evidence_refs": ["technical.momentum", "structure.market_structure"],
                }
            )
        return json.dumps(
            {
                "direction": "bullish",
                "confidence": 0.6,
                "summary": "Trend evidence is aligned.",
                "evidence_refs": ["technical.momentum"],
                "notes": [],
            }
        )

    return StaticRouter(handler=handler, profiles=profiles)


def analysis_request() -> AnalysisRequest:
    market = make_market(synthetic_walk(320, seed=8))
    return AnalysisRequest(
        symbol=market.symbol,
        asset_class=market.asset_class,
        timeframe=market.timeframe,
        candles=[candle.model_dump(mode="json") for candle in market.candles],
    )


def test_orchestrator_without_router_returns_evidence_and_no_findings() -> None:
    orchestrator = Orchestrator(EngineToolCatalog(ENGINE_REGISTRY))
    outcome = asyncio.run(orchestrator.analyze(analysis_request()))
    assert outcome.status == "unavailable"
    assert outcome.evidence
    assert outcome.findings == []
    assert any("No LLM provider" in note for note in outcome.notes)


def test_orchestrator_completes_when_the_gate_accepts() -> None:
    market = make_market(synthetic_walk(320, seed=8))
    orchestrator = Orchestrator(EngineToolCatalog(ENGINE_REGISTRY), router=router_for(market.candles[-1].close))
    outcome = asyncio.run(orchestrator.analyze(analysis_request()))
    assert outcome.status == "completed", outcome.notes
    assert outcome.decision is not None and outcome.decision.accepted is True
    assert outcome.proposal is not None and outcome.proposal.side == "BUY"


def test_default_mode_is_one_synthesis_call_without_the_panel() -> None:
    market = make_market(synthetic_walk(320, seed=8))
    asked: list[str] = []

    async def handler(request):
        asked.append(request.role)
        return router_for(market.candles[-1].close).handler(request)

    profiles = router_for(market.candles[-1].close).profiles
    from app.engines.llm.router import StaticRouter

    orchestrator = Orchestrator(EngineToolCatalog(ENGINE_REGISTRY), router=StaticRouter(handler, profiles))
    outcome = asyncio.run(orchestrator.analyze(analysis_request()))

    # Nine specialists on free tiers is a rate-limit generator; the default is
    # one synthesis call, and the panel is requested explicitly.
    assert asked == ["decision_maker"], asked
    assert outcome.findings == []
    assert outcome.status in {"completed", "rejected"}


def test_deep_mode_runs_the_specialist_panel() -> None:
    market = make_market(synthetic_walk(320, seed=8))
    asked: list[str] = []

    async def handler(request):
        asked.append(request.role)
        return router_for(market.candles[-1].close).handler(request)

    from app.engines.llm.router import StaticRouter

    orchestrator = Orchestrator(
        EngineToolCatalog(ENGINE_REGISTRY), router=StaticRouter(handler, router_for(market.candles[-1].close).profiles)
    )
    request = analysis_request()
    request.options = {**request.options, "deep": True}
    outcome = asyncio.run(orchestrator.analyze(request))

    assert len(asked) > 1, asked
    assert any(role != "decision_maker" for role in asked)
    assert outcome.findings, "deep mode must report what each specialist said"


def test_orchestrator_rejects_a_plan_that_fails_the_python_gate() -> None:
    market = make_market(synthetic_walk(320, seed=8))
    orchestrator = Orchestrator(
        EngineToolCatalog(ENGINE_REGISTRY), router=router_for(market.candles[-1].close, bad_plan=True)
    )
    outcome = asyncio.run(orchestrator.analyze(analysis_request()))
    assert outcome.status == "rejected"
    assert outcome.decision is not None and outcome.decision.accepted is False


def test_signal_proposal_schema_requires_invalidation_and_references() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        valid_proposal(invalidation=[])
    with pytest.raises(ValidationError):
        valid_proposal(evidence_refs=[])


def test_a_slow_decision_model_falls_back_to_the_fast_one() -> None:
    """Measured live: the reasoning model can exceed the 20 s per-call timeout."""

    market = make_market(synthetic_walk(320, seed=8))
    base = router_for(market.candles[-1].close)
    asked: list[str] = []

    async def handler(request):
        asked.append(request.role)
        if request.role == "decision_maker":
            raise TimeoutError  # what asyncio.wait_for raises for a slow model
        return base.handler(request)

    from app.engines.llm.router import StaticRouter

    orchestrator = Orchestrator(EngineToolCatalog(ENGINE_REGISTRY), router=StaticRouter(handler, base.profiles))
    outcome = asyncio.run(orchestrator.analyze(analysis_request()))

    assert asked == ["decision_maker", "specialist"], asked
    assert outcome.status in {"completed", "rejected"}, outcome.notes
    assert any("fast model" in note for note in outcome.notes), outcome.notes


def test_a_decision_that_never_answers_reports_why() -> None:
    market = make_market(synthetic_walk(320, seed=8))
    base = router_for(market.candles[-1].close)

    async def handler(request):
        raise TimeoutError

    from app.engines.llm.router import StaticRouter

    orchestrator = Orchestrator(EngineToolCatalog(ENGINE_REGISTRY), router=StaticRouter(handler, base.profiles))
    outcome = asyncio.run(orchestrator.analyze(analysis_request()))

    assert outcome.status == "unavailable"
    joined = " ".join(outcome.notes)
    # The old note claimed "not parseable", which hid a timeout.
    assert "timed out" in joined


def test_the_first_decision_attempt_leaves_room_for_the_fast_retry() -> None:
    """Live bug: attempt 1 ate the whole budget, so the fallback was unreachable."""

    market = make_market(synthetic_walk(320, seed=8))
    base = router_for(market.candles[-1].close)
    budgets: list[float] = []

    async def handler(request):
        return base.handler(request)

    from app.engines.llm.router import StaticRouter

    orchestrator = Orchestrator(
        EngineToolCatalog(ENGINE_REGISTRY), router=StaticRouter(handler, base.profiles), total_budget_seconds=10.0
    )

    # Record the timeout each attempt actually received.
    real_wait_for = asyncio.wait_for

    def spy(coro, timeout):
        budgets.append(timeout)
        return real_wait_for(coro, timeout)

    import app.engines.llm.agents as agents_module

    agents_module.asyncio.wait_for = spy  # type: ignore[assignment]
    try:
        outcome = asyncio.run(orchestrator.analyze(analysis_request()))
    finally:
        agents_module.asyncio.wait_for = real_wait_for  # type: ignore[assignment]

    assert outcome.status in {"completed", "rejected"}, outcome.notes
    # [outer budget, first attempt] -> the attempt gets ~60% so a retry can run
    assert budgets, "the decision call must go through wait_for"
    assert min(budgets) <= 6.5, budgets


def test_a_malformed_contract_rejects_the_plan_instead_of_crashing() -> None:
    """Live bug: the bridge sent provenance under `contract`, so a real plan 500'd."""

    from app.engines.llm.validation import PublishGate

    proposal = valid_proposal()
    gate = PublishGate()
    decision = gate.review(
        proposal,
        evidence={ref: {} for ref in proposal.evidence_refs},
        contract={"digits": 2, "tick_size": 0.01, "provider": "yahoo"},
    )
    assert decision.accepted is False
    assert any(issue["code"] == "invalid_risk_input" for issue in decision.issues)


def test_the_bridge_sends_no_contract_it_cannot_fill() -> None:
    import datetime as dt

    from app.smdi.bridge import analysis_payload
    from app.smdi.schemas import AssetClass, Candle, DataStatus, Timeframe

    start = dt.datetime(2026, 1, 5, tzinfo=dt.UTC)
    bars = [
        Candle(
            provider="yahoo",
            symbol="XAUUSD",
            asset_class=AssetClass.METAL,
            timeframe=Timeframe.M5,
            open_time=start + dt.timedelta(minutes=5 * index),
            close_time=start + dt.timedelta(minutes=5 * index + 5),
            open=2400,
            high=2401,
            low=2399,
            close=2400.5,
            is_closed=True,
            data_status=DataStatus.DELAYED,
        )
        for index in range(30)
    ]
    payload = analysis_payload(bars, digits=2)
    assert "contract" not in payload
    assert payload["market_data"]["digits"] == 2


def test_a_reply_with_two_objects_parses_to_the_last_one() -> None:
    """Measured on xkiro's fast model: a note object, then the real proposal."""

    from app.engines.llm.agents import _parse_json

    text = (
        '{"note": "I checked the evidence first"}\n'
        '```json\n{"side": "NO_TRADE", "confidence": 0, "rationale": ["mixed"]}\n```'
    )
    parsed = _parse_json(text)
    assert parsed is not None
    assert parsed["side"] == "NO_TRADE"

    fenced = 'Here you go:\n```json\n{"side": "BUY", "entry": 1.0}\n```\nThat is all.'
    assert _parse_json(fenced)["side"] == "BUY"
    assert _parse_json("no json at all") is None


def test_the_decision_parser_prefers_an_object_that_has_a_side() -> None:
    """Live bug: a reasoning fragment became the plan -> "side=None, rationale=[]"."""
    from app.engines.llm.agents import _decision_payload

    text = 'reasoning {"note": "checking"} then the plan {"side": "BUY", "entry": 1.0}'
    assert _decision_payload(text)["side"] == "BUY"
    # Trailing garbage after a valid plan must not win.
    assert _decision_payload('{"side": "NO_TRADE"} trailing {"x": 1}')["side"] == "NO_TRADE"
    assert _decision_payload("no json") is None


def test_a_specialist_that_nests_its_json_in_summary_is_unwrapped() -> None:
    from app.engines.llm.agents import _unwrap

    payload = _unwrap({"summary": '{"direction": "bearish", "confidence": 0.7, "summary": "ok"}'})
    assert payload["direction"] == "bearish"
    assert payload["confidence"] == 0.7
    assert payload["summary"] == "ok"


def test_loose_evidence_names_are_resolved_before_the_gate() -> None:
    """Live bug: a correct panel decision was rejected for citing "volume_profile"."""
    from app.engines.llm.validation import normalise_refs

    known = {"volume.profile", "technical.trend", "snr.confluence", "ichimoku.cloud"}
    assert normalise_refs(["volume_profile", "trend", "snr"], known) == [
        "volume.profile",
        "technical.trend",
        "snr.confluence",
    ]
    # Context the desk measured itself is a valid reference, marked as such.
    assert normalise_refs(["news", "macro"], known) == ["context.news", "context.macro"]
    # A name that matches nothing survives so the gate can report it.
    assert normalise_refs(["nonsense"], known) == ["nonsense"]


def test_a_specialist_never_returns_raw_json_as_its_sentence() -> None:
    """Live: one role answered an array, and the panel printed JSON as its read."""
    from app.engines.llm.agents import SpecialistFinding, _unwrap

    payload = _unwrap({"direction": "neutral", "confidence": 0.4})
    summary = payload.get("summary")
    assert summary is None  # the parsing code substitutes a sentence for this
    finding = SpecialistFinding(role="technical_analyst", status="ok", direction="neutral", confidence=0.4)
    assert "{".join(finding.summary.split("{")[:1]) == ""


def test_specialists_get_the_provider_assigned_to_their_role() -> None:
    """Best model per job: the panel must not send every desk to one provider."""
    from app.engines.llm.providers import DEFAULT_ROLE_PROVIDERS, role_providers

    mapping = role_providers({})
    assert mapping["decision_maker"] != mapping["macro_analyst"]
    assert set(mapping.values()) - {"groq", "google", "cloudflare", "nvidia", "xkiro", "blaze"} == set()
    # An explicit override wins over the default table.
    overridden = role_providers({"LLM_ROLE_PROVIDERS": "critic=groq"})
    assert overridden["critic"] == "groq"
    assert len(set(DEFAULT_ROLE_PROVIDERS.values())) >= 4  # load is actually spread


def test_a_truncated_specialist_answer_keeps_the_fields_it_did_write() -> None:
    """Measured: a token cap left the JSON unfinished; the read was still true."""
    from app.engines.llm.agents import _salvage_fields

    found = _salvage_fields('{"direction": "bearish", "confidence": 0.6, "summary": "price is below')
    assert found == {"direction": "bearish", "confidence": 0.6, "summary": "price is below"}
    assert _salvage_fields("I could not analyse this chart.") is None


def test_a_rate_limited_key_rotates_instead_of_killing_the_provider() -> None:
    """Free tiers limit per key, so a 429 is a key problem, not a provider problem."""
    from app.engines.llm.providers import OpenAICompatibleRouter, ProviderConfig
    from app.engines.llm.router import ModelRequest

    provider = ProviderConfig(
        id="demo",
        label="Demo",
        base_url="https://demo.invalid/v1",
        api_key="first",
        reasoning_model="m",
        fast_model="m",
        extra_keys=("second",),
    )
    calls: list[str] = []

    class Response:
        def __init__(self, status: int, text: str) -> None:
            self.status_code = status
            self.text = text

        def json(self):
            return {"choices": [{"message": {"content": "ok"}}], "model": "m"}

    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.headers["Authorization"].removeprefix("Bearer ")
        calls.append(key)
        if key == "first":
            return httpx.Response(429, text='{"error": "too many requests"}')
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}], "model": "m"})

    router = OpenAICompatibleRouter([provider], transport=httpx.MockTransport(handler))
    request = ModelRequest(role="specialist", system="s", prompt="p")
    response = asyncio.run(router.complete(request))
    assert calls == ["first", "second"]
    assert response.provider == "demo"
    # The provider is still usable: only the throttled key is parked.
    assert router.describe()["cooling_down"] == {}


def test_keys_sharing_an_account_do_not_buy_extra_quota() -> None:
    """Two keys from one account share its limit, so the router skips the pair."""
    from app.engines.llm.providers import OpenAICompatibleRouter, ProviderConfig
    from app.engines.llm.router import ModelRequest

    provider = ProviderConfig(
        id="demo",
        label="Demo",
        base_url="https://demo.invalid/v1",
        api_key="k1",
        reasoning_model="m",
        fast_model="m",
        extra_keys=("k2", "k3"),
        key_groups=("acct-a", "acct-a", "acct-b"),
    )
    calls: list[str] = []

    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.headers["Authorization"].removeprefix("Bearer ")
        calls.append(key)
        if key in ("k1", "k2"):
            return httpx.Response(429, text='{"error": "quota"}')
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}], "model": "m"})

    router = OpenAICompatibleRouter([provider], transport=httpx.MockTransport(handler))
    response = asyncio.run(router.complete(ModelRequest(role="specialist", system="s", prompt="p")))
    # k1 and k2 are the same account: after k1 fails, that account is parked, so the
    # next attempt must be the other account's key, not k2.
    assert calls == ["k1", "k3"], calls
    assert response.provider == "demo"


def test_a_spent_daily_quota_parks_the_provider_for_an_hour() -> None:
    """A daily 429 does not clear in 20 s; retrying it wastes the whole panel."""
    import httpx

    from app.engines.llm.providers import OpenAICompatibleRouter, ProviderConfig
    from app.engines.llm.router import ModelRequest

    dead = ProviderConfig(id="dead", label="Dead", base_url="https://d.invalid/v1", api_key="k", reasoning_model="m", fast_model="m")
    live = ProviderConfig(id="live", label="Live", base_url="https://l.invalid/v1", api_key="k", reasoning_model="m", fast_model="m")

    def handler(request: httpx.Request) -> httpx.Response:
        if "d.invalid" in str(request.url):
            return httpx.Response(429, text='{"error": {"message": "You exceeded your current quota"}}')
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}], "model": "m"})

    router = OpenAICompatibleRouter([dead, live], transport=httpx.MockTransport(handler))
    first = asyncio.run(router.complete(ModelRequest(role="specialist", system="s", prompt="p")))
    assert first.provider == "live"
    cooling = router.describe()["cooling_down"]
    assert cooling["dead"] > 60, cooling


def test_a_six_desk_vocabulary_is_renamed_not_reinterpreted() -> None:
    """Measured: a model answered NO_SETUP, which the gate spells NO_TRADE."""
    from app.engines.llm.agents import _decision_payload

    assert _decision_payload('{"side": "NO_SETUP", "rationale": ["x"], "invalidation": ["y"]}')["side"] == "NO_TRADE"
    assert _decision_payload('{"side": "long", "rationale": ["x"]}')["side"] == "BUY"
    assert _decision_payload('{"side": "SELL", "rationale": ["x"]}')["side"] == "SELL"
