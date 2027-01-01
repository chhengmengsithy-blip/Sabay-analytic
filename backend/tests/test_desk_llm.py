"""The LLM desk read: engines + macro + news, one gated model call.

Every model here is a fake. Nothing in this file touches a network provider.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from app.services import desk_llm


def bars(count: int = 220) -> list[dict]:
    start = datetime(2026, 1, 5, tzinfo=UTC)
    rows = []
    price = 2400.0
    for index in range(count):
        nxt = price + (0.4 if index % 3 else -0.3)
        rows.append(
            {
                "t": int((start + timedelta(minutes=15 * index)).timestamp() * 1000),
                "o": price,
                "h": max(price, nxt) + 0.6,
                "l": min(price, nxt) - 0.6,
                "c": nxt,
            }
        )
        price = nxt
    return rows


def read_payload(direction: str = "NO TRADE", confidence: int = 30) -> dict:
    return {
        "available": True,
        "symbol": "XAUUSD",
        "timeframe": "15m",
        "digits": 2,
        "spot": 2401.0,
        "decision": {
            "direction": direction,
            "confidence": confidence,
            "score": 2.0,
            "entry": 2400.0,
            "stop": 2395.0,
            "tp1": 2405.0,
            "tp2": 2410.0,
            "rr": 1.0,
            "atr": 3.3,
        },
        "main_reasons": ["ADX is directionless.", "Timeframes disagree."],
        "conflicts": ["momentum vs structure"],
        "invalidation": ["A 15m close beyond 2405 voids it."],
    }


class FakeResponse:
    def __init__(self, text: str, provider: str = "fake", model: str = "fake-1") -> None:
        self.text = text
        self.provider = provider
        self.model = model


class FakeRouter:
    def __init__(self, text: str | None = None, error: Exception | None = None) -> None:
        self.text = text
        self.error = error
        self.calls: list[object] = []

    async def complete(self, request):
        self.calls.append(request)
        if self.error is not None:
            raise self.error
        return FakeResponse(self.text or "")


def wire(monkeypatch, *, router: FakeRouter | None, news_items: list[dict] | None = None) -> None:
    monkeypatch.setattr(desk_llm.analysis, "analyze", lambda *a, **k: read_payload())
    monkeypatch.setattr(desk_llm.market, "candles", lambda *a, **k: bars())
    monkeypatch.setattr(
        desk_llm,
        "macro_context",
        lambda symbol: {
            "fear_greed": {"value": 7, "label": "Extreme Fear", "available": True},
            "regime": {"label": "Neutral", "ema_gap_pct": {"15m": 0.3}},
            "volatility": {"atr_percent": 0.35, "state": "Normal", "range_position": 60.0},
            "upcoming": [{"title": "FOMC", "country": "US", "in_minutes": 90}],
            "calendar_available": True,
        },
    )
    monkeypatch.setattr(
        desk_llm,
        "symbol_news",
        lambda symbol, limit=8: {
            "available": bool(news_items),
            "stale": False,
            "reason": None if news_items else "no headline mentioned this instrument",
            "items": news_items or [],
            "feeds_failed": [],
        },
    )
    monkeypatch.setattr(desk_llm, "_router", lambda: router)


# --------------------------------------------------------------------- levels


def test_desk_levels_are_ordered_for_both_sides() -> None:
    read = read_payload()
    buy = desk_llm.desk_levels(read, "BUY")
    assert buy is not None
    assert buy["stop"] < buy["entry"] < buy["tp1"] < buy["tp2"] < buy["tp3"]
    assert buy["rr"] == 2.0

    sell = desk_llm.desk_levels(read, "SELL")
    assert sell is not None
    assert sell["stop"] > sell["entry"] > sell["tp1"] > sell["tp2"] > sell["tp3"]
    assert desk_llm.desk_levels(read, "NO_TRADE") is None


def test_desk_levels_need_an_atr() -> None:
    read = read_payload()
    read["decision"]["atr"] = None
    assert desk_llm.desk_levels(read, "BUY") is None


# -------------------------------------------------------------------- engines


def test_engine_evidence_runs_real_engines_on_the_supplied_bars() -> None:
    payload = desk_llm.engine_evidence("XAUUSD", "15m", bars())
    assert payload["available"] is True
    assert payload["engines_run"] >= 10
    assert payload["evidence"], "every run engine must produce at least one sentence"
    assert "technical.trend" in payload["results"]


def test_engine_evidence_reports_short_history_instead_of_guessing() -> None:
    payload = desk_llm.engine_evidence("XAUUSD", "15m", bars(20))
    assert payload["available"] is False
    assert "closed bars" in payload["reason"]


# ------------------------------------------------------------------ the read


def test_a_model_side_that_disagrees_is_kept_as_a_note_only(monkeypatch) -> None:
    text = (
        '{"side": "BUY", "confidence": 0.8, "thesis": "Structure supports a bounce.",'
        ' "news_read": "Gold news is quiet.", "macro_read": "Neutral regime.",'
        ' "risks": ["thin liquidity"], "invalidations": ["close below 2395"],'
        ' "evidence_refs": ["structure.market_structure"]}'
    )
    router = FakeRouter(text=text)
    wire(monkeypatch, router=router, news_items=[{"title": "Gold steady", "source": "Reuters", "age_minutes": 20}])
    result = asyncio.run(desk_llm.ai_read("XAUUSD", "15m"))

    assert result["engine"] == "llm", result.get("error")
    assert result["side"] == "NO_SETUP", "the deterministic NO_SETUP must win"
    assert result["model_side"] == "BUY"
    assert "differs" in (result["gate"] or "")
    assert result["levels"] is None
    request = router.calls[0]
    assert request.json_mode is True
    assert "NEWS (real headlines" in request.prompt


def test_a_failing_model_falls_back_and_says_why(monkeypatch) -> None:
    from app.engines.llm.router import ModelUnavailableError

    wire(monkeypatch, router=FakeRouter(error=ModelUnavailableError("all providers failed")))
    result = asyncio.run(desk_llm.ai_read("XAUUSD", "15m"))
    assert result["engine"] == "fallback"
    assert result["side"] == "NO_SETUP"
    assert "ModelUnavailableError" in (result["error"] or "")
    assert result["context"]["engines_run"] >= 10


def test_no_router_is_reported_as_fallback_not_as_a_model(monkeypatch) -> None:
    wire(monkeypatch, router=None)
    result = asyncio.run(desk_llm.ai_read("XAUUSD", "15m"))
    assert result["engine"] == "fallback"
    assert "no model provider" in (result["error"] or "")


def test_malformed_json_falls_back(monkeypatch) -> None:
    wire(monkeypatch, router=FakeRouter(text="I could not answer, sorry."))
    result = asyncio.run(desk_llm.ai_read("XAUUSD", "15m"))
    assert result["engine"] == "fallback"
    assert "JSON" in (result["error"] or "") or "json" in (result["error"] or "")


def test_news_block_refuses_to_invent_when_empty(monkeypatch) -> None:
    wire(monkeypatch, router=FakeRouter(text="{}"), news_items=[])
    context = asyncio.run(desk_llm.build_context_async("XAUUSD", "15m", "Medium"))
    block = desk_llm._news_block("XAUUSD", context["news"])
    assert "unavailable" in block.lower()
    assert "do not" in block.lower()


# --------------------------------------------------------------- best setup


def test_best_setup_fallback_ranks_by_score(monkeypatch) -> None:
    monkeypatch.setattr(desk_llm, "_router", lambda: None)
    reads = {
        "5m": read_payload("BUY", 60),
        "15m": read_payload("NO TRADE", 30),
        "1h": read_payload("SELL", 55),
    }
    reads["5m"]["decision"]["score"] = 4.0
    reads["1h"]["decision"]["score"] = -6.0

    def fake_analyze(**kwargs):
        return reads[kwargs["timeframe"]]

    monkeypatch.setattr(desk_llm.analysis, "analyze", fake_analyze)
    monkeypatch.setattr(desk_llm.market, "candles", lambda *a, **k: bars())
    monkeypatch.setattr(desk_llm, "engine_evidence", lambda *a, **k: {"available": True, "engines_run": 3, "evidence": ["x"], "results": {}, "errors": {}})

    result = asyncio.run(desk_llm.best_setup("XAUUSD"))
    assert result["engine"] == "fallback"
    assert result["best"]["timeframe"] == "1h"
    assert result["best"]["side"] == "SELL"
    assert len(result["candidates"]) == 3


def test_best_setup_rejects_a_timeframe_the_model_invented(monkeypatch) -> None:
    monkeypatch.setattr(desk_llm.analysis, "analyze", lambda **_: read_payload("BUY", 60))
    monkeypatch.setattr(desk_llm.market, "candles", lambda *a, **k: bars())
    monkeypatch.setattr(desk_llm, "engine_evidence", lambda *a, **k: {"available": True, "engines_run": 3, "evidence": ["x"], "results": {}, "errors": {}})
    router = FakeRouter(
        text='{"best_timeframe": "3h", "side": "BUY", "confidence": 0.7, "why": "best", "runner_up": null, "risks": []}'
    )
    monkeypatch.setattr(desk_llm, "_router", lambda: router)

    result = asyncio.run(desk_llm.best_setup("XAUUSD"))
    assert result["engine"] == "fallback"
    assert "not among the candidates" in (result["llm"]["error"] or "")
    assert result["best"]["timeframe"] in {"5m", "15m", "1h"}


# --------------------------------------------------------------------- parser


def test_parser_keeps_the_last_complete_object() -> None:
    text = 'note {"a": 1} then {"side": "BUY", "confidence": 0.5}'
    parsed = desk_llm._parse(text)
    assert parsed == {"side": "BUY", "confidence": 0.5}
    assert desk_llm._parse("no json") is None


def test_a_bad_bar_series_degrades_instead_of_raising() -> None:
    rows = bars(120)
    rows[10] = dict(rows[9])  # duplicate timestamp
    payload = desk_llm.engine_evidence("XAUUSD", "15m", rows)
    assert payload["available"] is False
    assert "engine contract" in payload["reason"]


def test_a_compound_timeframe_answer_still_matches_a_real_candidate() -> None:
    """Measured with groq: the model answered "15m|1h" instead of one value."""
    candidates = [{"timeframe": "5m"}, {"timeframe": "15m"}, {"timeframe": "1h"}]
    assert desk_llm._pick_candidate(candidates, "15m|1h")["timeframe"] == "15m"
    assert desk_llm._pick_candidate(candidates, "the 1h")["timeframe"] == "1h"
    assert desk_llm._pick_candidate(candidates, "1H")["timeframe"] == "1h"
    # A timeframe that was never analysed is never invented.
    assert desk_llm._pick_candidate(candidates, "4h") is None
    assert desk_llm._pick_candidate(candidates, "nonsense") is None


def test_google_provider_is_read_from_the_environment() -> None:
    from app.engines.llm.providers import providers_from_env

    providers = providers_from_env(
        {
            "LLM_GOOGLE_API_KEY": "g-test",
            "LLM_GOOGLE_MODEL": "gemini-3.1-flash-lite",
            "LLM_GOOGLE_FAST_MODEL": "gemini-3.1-flash-lite",
        }
    )
    google = next(p for p in providers if p.id == "google")
    assert google.base_url.endswith("/v1beta/openai")
    assert google.reasoning_model == "gemini-3.1-flash-lite"
    assert google.configured is True


def test_the_panel_is_skipped_when_every_provider_is_cooling_down(monkeypatch) -> None:
    """Nine calls against cooling providers bought 45 s of nothing."""
    from app.services import desk_llm

    class Cooling:
        def describe(self):
            return {
                "order": ["groq", "google"],
                "providers": [{"id": "groq"}, {"id": "google"}],
                "cooling_down": {"groq": 20.0, "google": 40.0},
                "latency_ms": {},
                "last_error": {"groq": "429 rate limited", "google": "429 rate limited"},
            }

        async def complete(self, request):  # pragma: no cover - must not be called
            raise AssertionError("the panel should not call a cooling provider")

    monkeypatch.setattr(desk_llm, "_router", lambda: Cooling())
    result = asyncio.run(desk_llm.ai_read("XAUUSD", "15m", "Medium", deep=True))
    assert result["engine"] == "fallback"
    assert "429" in (result.get("error") or "")
    assert result["panel"] is None


def test_a_second_press_inside_the_same_bar_does_not_spend_the_panel_again(monkeypatch) -> None:
    """A panel is a full six-agent run; the same closed bar must not cost it twice."""
    from app.services import desk_llm

    calls: list[str] = []

    class Router:
        def describe(self):
            return {"order": ["groq"], "providers": [{"id": "groq"}], "cooling_down": {}, "latency_ms": {}, "last_error": {}}

        async def complete(self, request):
            calls.append(request.role)
            from app.engines.llm.router import ModelResponse

            if request.role == "decision_maker":
                return ModelResponse(
                    text='{"side": "NO_TRADE", "confidence": 0.3, "rationale": ["x"], "invalidation": ["y"], '
                         '"evidence_refs": ["technical.trend"]}',
                    provider="groq",
                    model="fake",
                    usage={},
                )
            return ModelResponse(
                text='{"direction": "neutral", "confidence": 0.4, "summary": "flat"}',
                provider="groq",
                model="fake",
                usage={},
            )

    desk_llm._PANEL_CACHE.clear()
    # Pin the clock *and the bar source*: the cache is keyed by the closed bar, so a
    # feed that refreshes into the next bucket between the two calls is a new read by
    # design. Memoising the read for this test removes that race without stubbing the
    # panel itself, which is what is under test here.
    from app.services import analysis as analysis_service

    real_analyze = analysis_service.analyze
    pinned_read: dict = {}

    def pinned_analyze(*args, **kwargs):
        if "read" not in pinned_read:
            pinned_read["read"] = real_analyze(*args, **kwargs)
        return pinned_read["read"]

    monkeypatch.setattr(analysis_service, "analyze", pinned_analyze)
    # Freeze inside the current 15m bucket, not at some fixed instant: the read now
    # drops any bar whose bucket has not closed, so a clock in the past would filter
    # the whole feed and leave nothing to analyse.
    from app.core.timeutil import now_ms as _now

    frozen = (_now() // 900_000) * 900_000 + 60_000
    monkeypatch.setattr("app.services.market.now_ms", lambda: frozen)
    monkeypatch.setattr(desk_llm, "_router", lambda: Router())
    first = asyncio.run(desk_llm.ai_read("XAUUSD", "15m", "Medium", deep=True))
    spent = len(calls)
    second = asyncio.run(desk_llm.ai_read("XAUUSD", "15m", "Medium", deep=True))
    assert len(calls) == spent, "the cached read made model calls"
    assert second.get("cached") is True
    assert second["panel"] is not None
    assert first.get("cached") is None


def test_prompt_states_data_quality_engine_diagnostics_and_skills():
    payload = read_payload("BUY", 60)
    payload["decision"].update(
        {
            "tier": "gated",
            "strength": 0.82,
            "grade": "A",
            "trade_ready": False,
            "extension_atr": 2.6,
            "rsi14": 78.0,
            "adx14": 27.0,
            "htf_strength": 1.2,
            "atr_ratio": 1.1,
            "fresh_cross": True,
            "structure_aligned": True,
            "warnings": ["Entry is 2.6xATR from the 20 EMA"],
        }
    )
    context = {
        "read": payload,
        "engines": {"available": False, "reason": "short history"},
        "macro": {
            "fear_greed": {"value": 50, "label": "Neutral", "available": True},
            "regime": {"label": "Neutral", "ema_gap_pct": {"15m": 0.1}},
            "volatility": {"atr_percent": 0.4, "state": "Normal", "range_position": 50.0},
            "upcoming": [],
            "calendar_available": False,
        },
        "news": {"available": False, "stale": False, "reason": "none", "items": [], "feeds_failed": []},
        "data_quality": {
            "usable": True,
            "stale": False,
            "bars": 300,
            "provider": "yahoo",
            "data_status": "LIVE",
            "age_bars": 0.2,
        },
        "strategy": None,
    }
    text = desk_llm._prompt(context, "XAUUSD", "15m", 2)
    assert "DATA QUALITY: usable=True stale=False bars=300 provider=yahoo" in text
    assert "trade_ready=False" in text and "fresh_cross=True" in text
    assert "ENTRY WARNINGS" not in text
    assert "ENGINE WARNINGS: Entry is 2.6xATR" in text
    system = desk_llm.augment_system("chart_analyst", desk_llm.SYSTEM)
    assert "Entry timing" in system and "Data quality and freshness" in system
    assert "Multi-timeframe hierarchy" in system and "Liquidity and execution" in system
