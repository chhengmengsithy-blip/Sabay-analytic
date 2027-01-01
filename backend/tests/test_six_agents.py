"""The six-agent panel: contracts, decision gate and failure isolation.

These tests are about what the desk is allowed to *say*, which is the part that
can quietly go wrong: a decision outside the five official ones, a NO_SETUP that
still carries prices, a rejected plan published as a trade, or a failed agent
silently turned into a neutral opinion.
"""

from __future__ import annotations

import asyncio

import pytest

from app.services import six_agents as sa


def plan(side: str = "BUY", entry: float = 100.0) -> dict[str, float | str]:
    if side == "BUY":
        return {"side": "BUY", "entry": entry, "stop_loss": entry - 1.0, "tp1": entry + 0.7,
                "tp2": entry + 1.3, "tp3": entry + 2.0}
    return {"side": "SELL", "entry": entry, "stop_loss": entry + 1.0, "tp1": entry - 0.7,
            "tp2": entry - 1.3, "tp3": entry - 2.0}


# --------------------------------------------------------------- decision set


def test_exactly_five_decisions_are_allowed() -> None:
    assert sa.DECISIONS == ("BUY", "SELL", "BUY_LIMIT", "SELL_LIMIT", "NO_SETUP")
    assert {"BUY", "SELL", "BUY_LIMIT", "SELL_LIMIT"} == sa.PRICED_DECISIONS


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("NO_TRADE", "NO_SETUP"),
        ("no_trade", "NO_SETUP"),
        ("NO TRADE", "NO_SETUP"),
        ("", "NO_SETUP"),
        (None, "NO_SETUP"),
        ("garbage", "NO_SETUP"),
        ("BUY", "BUY"),
        ("sell_limit", "SELL_LIMIT"),
    ],
)
def test_legacy_decisions_map_onto_the_official_five(given: str | None, expected: str) -> None:
    assert sa.normalize_decision(given) == expected


# ------------------------------------------------------------- decision gate


def test_a_clean_buy_is_accepted_with_its_plan_numbers() -> None:
    decision, reasons = sa.validate_final_decision(
        "BUY", plan=plan(), risk_status="APPROVED", price=100.0, data_status="LIVE"
    )
    assert decision == "BUY"
    assert reasons == []


def test_a_rejected_plan_can_never_become_a_trade() -> None:
    decision, reasons = sa.validate_final_decision(
        "BUY", plan=plan(), risk_status="REJECTED", price=100.0, data_status="LIVE"
    )
    assert decision == "NO_SETUP"
    assert "risk analyst rejected" in reasons[0]


@pytest.mark.parametrize("status", ["STALE", "OFFLINE", "UNAVAILABLE"])
def test_stale_or_missing_data_can_never_publish_a_trade(status: str) -> None:
    decision, _ = sa.validate_final_decision("BUY", plan=plan(), risk_status="APPROVED", price=100.0, data_status=status)
    assert decision == "NO_SETUP"


def test_a_decision_without_a_plan_has_no_prices() -> None:
    decision, reasons = sa.validate_final_decision(
        "BUY", plan=None, risk_status="APPROVED", price=100.0, data_status="LIVE"
    )
    assert decision == "NO_SETUP"
    assert "no deterministic plan" in reasons[0]


def test_a_direction_that_contradicts_the_plan_is_refused() -> None:
    decision, reasons = sa.validate_final_decision(
        "SELL", plan=plan("BUY"), risk_status="APPROVED", price=100.0, data_status="LIVE"
    )
    assert decision == "NO_SETUP"
    assert "contradicts" in reasons[0]


def test_limit_entries_must_be_on_the_correct_side_of_the_market() -> None:
    below, _ = sa.validate_final_decision(
        "BUY_LIMIT", plan=plan("BUY", 99.0), risk_status="APPROVED", price=100.0, data_status="LIVE"
    )
    assert below == "BUY_LIMIT"
    above, reasons = sa.validate_final_decision(
        "BUY_LIMIT", plan=plan("BUY", 101.0), risk_status="APPROVED", price=100.0, data_status="LIVE"
    )
    assert above == "NO_SETUP"
    assert "below the market" in reasons[0]


def test_a_target_inside_the_risk_distance_is_refused() -> None:
    thin = {"side": "BUY", "entry": 100.0, "stop_loss": 99.0, "tp1": 100.5, "tp2": 101.0, "tp3": 102.0}
    decision, reasons = sa.validate_final_decision(
        "BUY", plan=thin, risk_status="APPROVED", price=100.0, data_status="LIVE"
    )
    assert decision == "NO_SETUP"
    assert any("TP1" in reason for reason in reasons)


def test_inverted_targets_are_refused() -> None:
    inverted = {"side": "BUY", "entry": 100.0, "stop_loss": 99.0, "tp1": 102.0, "tp2": 101.0, "tp3": 103.0}
    decision, _ = sa.validate_final_decision(
        "BUY", plan=inverted, risk_status="APPROVED", price=100.0, data_status="LIVE"
    )
    assert decision == "NO_SETUP"


# ------------------------------------------------------------- agent outputs


def test_technical_agent_reports_every_registered_strategy() -> None:
    from app.engines.bootstrap import ENGINE_REGISTRY

    report, _card = sa.technical_agent("XAUUSD", "15m")
    catalog = {meta.id for meta in ENGINE_REGISTRY.catalog()}
    assert report.agent.status == "ok"
    assert {row.id for row in report.strategies} == catalog
    allowed = {"DETECTED", "CONFIRMED", "DEVELOPING", "INVALIDATED", "NO_SETUP", "NOT_APPLICABLE", "INSUFFICIENT_DATA"}
    assert {row.status for row in report.strategies} <= allowed
    assert report.agreement["BUY"] or report.agreement["SELL"] or report.agreement["NEUTRAL"]


def test_volume_strategies_are_not_applicable_when_the_feed_has_no_volume() -> None:
    ctx = {
        "symbol": "XAUUSD",
        "timeframe": "15m",
        "bars": [{"t": 1_700_000_000_000 + i * 900_000, "o": 1, "h": 1, "l": 1, "c": 1, "v": 0} for i in range(120)],
    }
    reports, agreement, _conflicts, _outputs = sa._strategy_reports(ctx, has_volume=False, timeframe="15m")
    by_id = {row.id: row for row in reports}
    assert by_id["volume.profile"].status == "NOT_APPLICABLE"
    assert by_id["orderflow.pressure"].status == "NOT_APPLICABLE"
    assert "Volume Profile" in agreement["NOT_APPLICABLE"]


def test_risk_agent_refuses_to_evaluate_a_card_that_does_not_exist() -> None:
    report = sa.risk_agent("XAUUSD", "15m", None)
    assert report.status == "NOT_EVALUATED"
    assert report.entry is None and report.tp1 is None


def test_risk_agent_certifies_a_real_card_with_real_numbers() -> None:
    from app.services import engine, market

    bars = market.candles("XAUUSD", "15m", 60)
    card = engine.analyze(
        symbol="XAUUSD", timeframe="15m", playbook="auto", risk="Medium", mode="Intraday", candle_ts=int(bars[-1]["t"])
    )
    report = sa.risk_agent("XAUUSD", "15m", card)
    assert report.status in {"APPROVED", "CONDITIONAL", "REJECTED"}
    assert report.entry == card.entry
    assert report.tp1 == card.tp1
    if report.status != "REJECTED":
        assert report.rr_tp1 is not None and 0.5 <= report.rr_tp1 <= 1.0
        ladder = [report.tp1, report.tp2, report.tp3]
        assert all(v is not None for v in ladder)
        assert ladder == sorted(ladder) if card.direction == "BUY" else ladder == sorted(ladder, reverse=True)


# ----------------------------------------------------------- orchestration


def test_a_failing_agent_is_reported_not_turned_neutral(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("calendar feed down")

    monkeypatch.setattr(sa, "fundamental_agent", boom)
    outcome = asyncio.run(sa.analyze_six("XAUUSD", "15m"))
    assert outcome.fundamental.agent.status == "error"
    assert "calendar feed down" in (outcome.fundamental.agent.summary + (outcome.fundamental.agent.error or ""))
    assert outcome.final.missing_agents  # the final agent is told a report is missing
    assert outcome.final.decision in sa.DECISIONS


def test_no_setup_never_carries_prices_or_a_made_up_plan() -> None:
    outcome = asyncio.run(sa.analyze_six("XAUUSD", "15m"))
    final = outcome.final
    if final.decision == "NO_SETUP":
        assert final.entry is None and final.stop is None and final.tp1 is None and final.tp2 is None
        assert final.no_setup_reason


def test_outcome_serializes_to_the_api_shape() -> None:
    outcome = asyncio.run(sa.analyze_six("XAUUSD", "15m"))
    payload = outcome.model_dump()
    assert set(payload) == {"symbol", "timeframe", "status", "technical", "fundamental", "sentiment", "news", "risk", "final", "notes"}
    assert payload["status"] in {"completed", "partial", "unavailable"}
    assert payload["final"]["decision"] in sa.DECISIONS


# ------------------------------------------------- chart analyzer / vision


def test_market_entry_only_refuses_limit_orders() -> None:
    plan = {"side": "BUY", "entry": 99.0, "stop_loss": 98.0, "tp1": 99.7, "tp2": 100.3, "tp3": 101.0}
    decision, reasons = sa.validate_final_decision(
        "BUY_LIMIT",
        plan=plan,
        risk_status="APPROVED",
        price=100.0,
        data_status="IMAGE",
        market_entry_only=True,
    )
    assert decision == "NO_SETUP"
    assert "market entries" in reasons[0]
    market, _ = sa.validate_final_decision(
        "BUY", plan=plan, risk_status="APPROVED", price=100.0, data_status="IMAGE", market_entry_only=True
    )
    assert market == "BUY"


def test_image_series_is_analysed_and_labelled_as_such() -> None:
    """A transcribed series must run through the same engines, and say where it came from."""
    from app.services import market

    live = market.candles("XAUUSD", "15m", 80)
    bars = [dict(bar) for bar in live[-60:]]
    report, card = sa.technical_agent("XAUUSD", "15m", bars=bars)
    assert report.agent.status in {"ok", "unavailable"}
    assert any("transcribed from the uploaded screenshot" in item for item in report.agent.missing)
    assert card is not None
    assert card.entry > 0 and card.stop > 0
    # the card's levels still respect the desk's own ordering rules
    if card.direction == "BUY":
        assert card.stop < card.entry < card.tp1 < card.tp2
    else:
        assert card.tp2 < card.tp1 < card.entry < card.stop


def test_vision_candles_are_normalised_or_dropped() -> None:
    from app.engines.llm.vision import _clean_candles

    clean = _clean_candles([{"o": 500, "h": 600, "l": 400, "c": 550}], 3000.0, 4000.0)
    assert len(clean) == 1
    assert 3400 <= clean[0]["o"] <= 3600 and 3400 <= clean[0]["h"] <= 3600
    # a body outside its own wick is impossible and must be dropped
    assert _clean_candles([{"o": 500, "h": 400, "l": 600, "c": 450}], 3000.0, 4000.0) == []
    # unknown span + non-positive price is dropped
    assert _clean_candles([{"o": 0, "h": 0, "l": 0, "c": 0}]) == []


def test_decision_gate_refuses_a_market_trade_when_engine_is_not_trade_ready():
    plan = {
        "side": "BUY",
        "entry": 100.0,
        "stop_loss": 98.0,
        "tp1": 101.5,
        "tp2": 102.5,
        "tp3": 104.0,
        "rr": 2.0,
        "engine": {"trade_ready": False},
    }
    decision, reasons = sa.validate_final_decision(
        "BUY", plan=plan, risk_status="APPROVED", price=100.0, data_status="LIVE"
    )
    assert decision == "NO_SETUP"
    assert any("trade-ready" in reason for reason in reasons)
    plan["engine"]["trade_ready"] = True
    decision, _ = sa.validate_final_decision(
        "BUY", plan=plan, risk_status="APPROVED", price=100.0, data_status="LIVE"
    )
    assert decision == "BUY"


def test_chart_read_block_feeds_visible_evidence_to_the_decision_prompt() -> None:
    block = sa._chart_read_block(
        {
            "trend": "up",
            "bias": "bullish",
            "structure": "HH/HL, BOS above 4015",
            "zones": [{"type": "FVG", "low": 4008.0, "high": 4012.0}],
            "indicators": ["RSI"],
        }
    )
    assert "SCREENSHOT READ" in block
    assert "BOS above 4015" in block
    assert "FVG" in block
    assert sa._chart_read_block(None) == ""


def test_technical_agent_absorbs_screenshot_evidence_and_flags_a_conflict() -> None:
    bars = [
        {"t": 1_700_000_000_000 + i * 900_000, "o": 4000.0 + i * 0.5, "h": 4001.0 + i * 0.5,
         "l": 3999.0 + i * 0.5, "c": 4000.5 + i * 0.5, "v": 0.0}
        for i in range(120)
    ]
    chart_read = {
        "bias": "bearish",
        "structure": "HH/HL uptrend, recent BOS above 4010",
        "patterns": ["bullish flag"],
        "candle_notes": "bullish engulfing",
        "key_levels": [4015.0],
        "zones": [{"type": "FVG", "low": 4008.0, "high": 4012.0, "direction": "bull"}],
        "indicators": ["RSI"],
        "indicator_reads": {"RSI": "62 rising"},
        "confidence": 0.8,
    }
    report, _card = sa.technical_agent("XAUUSD", "15m", bars=bars, chart_read=chart_read)
    assert any("picture" in item for item in report.structure + report.indicators + report.levels)
    assert any("FVG" in item for item in report.ict)
    # The picture bias contradicts the rising series -> the technical report says so.
    assert any("screenshot read is bearish" in item for item in report.contradictions)
