"""A model may propose a pending level. The desk decides whether it earned it.

The desk's rule used to be "models never name a price", so a limit order was only
ever the deterministic entry wearing a different label. These tests hold the new
contract: the model can ask to rest at a level, and the level is judged on the
correct side of the price, on being reachable, and on the arithmetic that results.
"""

from __future__ import annotations

from app.services import six_agents as sa


def plan(side: str = "BUY") -> dict:
    if side == "BUY":
        return {"side": "BUY", "entry": 100.0, "stop_loss": 96.0, "tp1": 102.4, "tp2": 104.4, "tp3": 108.0}
    return {"side": "SELL", "entry": 100.0, "stop_loss": 104.0, "tp1": 97.6, "tp2": 95.6, "tp3": 92.0}


def resolve(**overrides):
    base = {
        "decision": "BUY_LIMIT",
        "plan": plan(),
        "price": 100.0,
        "atr": 2.0,
        "digits": 2,
        "proposed": 98.5,
        "wanted": "LIMIT",
    }
    base.update(overrides)
    return sa.resolve_entry(**base)


# ---------------------------------------------------------------- the level itself


def test_a_pullback_level_below_price_is_accepted():
    level, order_type, notes = resolve()
    assert level == 98.5
    assert order_type == "LIMIT"
    assert notes == []


def test_a_sell_limit_above_price_is_accepted():
    level, order_type, notes = resolve(
        decision="SELL_LIMIT", plan=plan("SELL"), price=100.0, proposed=101.5
    )
    assert level == 101.5
    assert order_type == "LIMIT"
    assert notes == []


def test_a_buy_level_above_the_market_is_not_a_pullback():
    level, order_type, notes = resolve(proposed=101.0)
    assert level == 100.0, "the plan's entry stands"
    assert order_type == "MARKET"
    assert "not below the price" in notes[0]


def test_a_sell_level_below_the_market_is_not_a_pullback():
    level, order_type, notes = resolve(decision="SELL_LIMIT", plan=plan("SELL"), proposed=99.0)
    assert level == 100.0
    assert order_type == "MARKET"
    assert "not above the price" in notes[0]


def test_a_level_further_than_the_reach_limit_is_a_wish():
    # 3.5x ATR away: reachable in theory, never filled on this bar.
    level, order_type, notes = resolve(proposed=93.0)
    assert level == 100.0
    assert order_type == "MARKET"
    assert "ATR away" in notes[0]


def test_a_level_that_breaks_the_geometry_is_refused():
    # Reachable (0.1 ATR away) but the stop sits inside the noise band.
    tight = {"side": "BUY", "entry": 100.0, "stop_loss": 99.7, "tp1": 100.6, "tp2": 101.3, "tp3": 102.0}
    level, order_type, notes = resolve(plan=tight, proposed=99.8)
    assert level == 100.0
    assert order_type == "MARKET"
    assert "failed the desk's own arithmetic" in notes[0]


def test_no_proposal_means_the_desk_entry_and_no_note():
    level, order_type, notes = resolve(proposed=None, wanted=None)
    assert level == 100.0
    assert order_type == "MARKET"
    assert notes == []


def test_a_refused_read_has_no_level_at_all():
    level, order_type, _notes = resolve(decision="NO_SETUP")
    assert level is None
    assert order_type == "NONE"


# ------------------------------------------------------------------- the gate


def test_a_limit_decision_is_judged_on_the_proposed_level():
    # The plan entry (100.0) is not below the price (101.0), but the model's own
    # level is: the gate must look at the level the order would actually fill at.
    decision, reasons = sa.validate_final_decision(
        "BUY_LIMIT",
        plan={**plan(), "side": "BUY"},
        risk_status="APPROVED",
        price=101.0,
        data_status="OK",
        proposed_entry=98.5,
    )
    assert decision == "BUY_LIMIT"
    assert reasons == []


def test_a_limit_with_no_level_on_the_right_side_is_still_refused():
    decision, reasons = sa.validate_final_decision(
        "BUY_LIMIT",
        plan=plan(),
        risk_status="APPROVED",
        price=100.0,
        data_status="OK",
        proposed_entry=100.0,
    )
    assert decision == "NO_SETUP"
    assert "below the market price" in reasons[0]


def test_a_market_decision_ignores_a_proposed_level_side():
    decision, reasons = sa.validate_final_decision(
        "BUY",
        plan=plan(),
        risk_status="APPROVED",
        price=100.0,
        data_status="OK",
        proposed_entry=99.0,
    )
    assert decision == "BUY"
    assert reasons == []


# ------------------------------------------------------------------ the prompt


def test_the_prompt_permits_a_level_and_states_the_limits():
    prompt = sa.FINAL_SYSTEM
    assert '"entry_level"' in prompt
    assert "BELOW the market price" in prompt
    assert "one ATR" in prompt
    assert "may not change" in prompt, "the plan's stop and targets are still protected"


# ----------------------------------------------------- through the decision agent


class _Router:
    """A fake model that answers with a pending level."""

    def __init__(self, payload: str) -> None:
        self.payload = payload

    async def complete(self, request):
        class _Response:
            text = self.payload
            provider = "fake"
            model = "fake-model"

        return _Response


def _run_final(monkeypatch, payload: str, price: float = 100.0):
    from types import SimpleNamespace

    from app.services import six_agents as sa

    status = sa.AgentStatus(agent="x", name="X", status="ok", direction="BULLISH", confidence=0.6, summary="fine")
    technical = SimpleNamespace(agent=status, strategies=[], trend="up", momentum="up")
    simple = SimpleNamespace(agent=status, summary="ok")
    risk = SimpleNamespace(
        agent=status,
        status="APPROVED",
        rr_tp1=0.8,
        rr_tp2=1.3,
        rejection_reasons=[],
        warnings=[],
    )

    monkeypatch.setattr(sa.desk_llm, "router", lambda: _Router(payload))
    # The prompt is not what this test is about: the reports are stubs, so the
    # compaction is stubbed too rather than fed a fake report shape.
    monkeypatch.setattr(sa, "_compact_reports", lambda *a, **k: "reports")
    monkeypatch.setattr(sa, "_atr_for_entry", lambda symbol, timeframe: 2.0)
    monkeypatch.setattr(
        sa.market,
        "symbol_info",
        lambda symbol: SimpleNamespace(digits=2, label=symbol, base=1.0),
    )
    import asyncio

    return asyncio.run(
        sa.final_agent(
            symbol="XAUUSD",
            timeframe="15m",
            technical=technical,
            fundamental=simple,
            sentiment_report=simple,
            news_report=simple,
            risk=risk,
            plan=plan(),
            price=price,
            digits=2,
            data_status="OK",
        )
    )


def test_the_agent_proposing_a_sound_level_produces_a_limit(monkeypatch):
    payload = (
        '{"decision":"BUY_LIMIT","confidence":0.7,"entry_type":"LIMIT","entry_level":98.5,'
        '"technical_summary":"pullback into demand","invalidation":["below 96"]}'
    )
    final = _run_final(monkeypatch, payload)
    assert final.decision == "BUY_LIMIT"
    assert final.entry == 98.5
    assert final.entry_type == "LIMIT"
    assert final.entry_source == "model level, validated by the desk"
    assert final.entry_validation == []
    assert final.stop == 96.0, "the plan's stop is untouched"


def test_an_unsound_level_falls_back_to_the_plan_and_says_why(monkeypatch):
    payload = (
        '{"decision":"BUY_LIMIT","confidence":0.7,"entry_type":"LIMIT","entry_level":93.0,'
        '"technical_summary":"deep discount","invalidation":["below 96"]}'
    )
    final = _run_final(monkeypatch, payload)
    assert final.entry == 100.0
    assert final.entry_type == "MARKET"
    assert final.entry_source == "desk plan"
    assert "ATR away" in final.entry_validation[0]
