"""The desk assistant: a general chatbot pinned to one model, with desk context."""

from __future__ import annotations

import asyncio

from app.engines.llm.router import ModelUnavailableError, StaticRouter
from app.services import agent

CONTEXT = {
    "latest_card": {
        "symbol": "XAUUSD",
        "timeframe": "15m",
        "kind": "PLAN",
        "direction": "BUY",
        "entry": 3797.08,
        "stop": 3782.81,
        "tp1": 3820.01,
        "tp2": 3832.04,
        "rr": 2.45,
        "cancel_if": "a 15m candle closes beyond 3782.81",
        "valid_until_label": "13:15 (GMT+7)",
    },
    "open_trades": [],
    "settings": {"symbol": "XAUUSD", "timeframe": "15m", "risk": "Medium"},
    "rules": {"min_rr": 1.35, "plan_ttl_minutes": 90, "rechecks_per_card_per_day": 3},
}


def _router(text: str) -> StaticRouter:
    return StaticRouter(handler=lambda request: text)


def test_grounded_answer_is_returned():
    text = "The PLAN is waiting at 3797.08 with a stop at 3782.81; R:R 2.45."
    result = asyncio.run(agent.answer_with_llm(_router(text), "What is my plan?", CONTEXT))
    assert result is not None
    assert result["source"] == "llm"
    assert result["answer"] == text


def test_general_answer_with_numbers_outside_the_desk_is_not_discarded():
    # A general assistant must be able to answer anything ("2 + 2 = 4"), not only
    # numbers that appear in the desk context.
    text = "2 + 2 = 4, and the capital of France is Paris."
    result = asyncio.run(agent.answer_with_llm(_router(text), "What is 2 + 2?", CONTEXT))
    assert result is not None
    assert result["source"] == "llm"
    assert result["answer"] == text
    assert "discarded" not in result


def test_history_is_forwarded_to_the_model():
    captured: dict = {}

    def handler(request):
        captured["history"] = list(request.history)
        captured["prompt"] = request.prompt
        return "Because the gate is closed."

    history = [
        {"role": "user", "content": "Why no trade?"},
        {"role": "assistant", "content": "The daily trend disagrees."},
    ]
    result = asyncio.run(
        agent.answer_with_llm(StaticRouter(handler=handler), "And now?", CONTEXT, history)
    )
    assert result is not None and result["source"] == "llm"
    assert captured["history"] == history
    assert "And now?" in captured["prompt"]


def test_drawings_are_parsed_and_stripped_from_the_visible_answer():
    text = (
        "Drawn support at 3790 and a rising trendline.\n"
        '[DRAWINGS]{"drawings":['
        '{"type":"hline","price":3790,"label":"Support","color":"bull"},'
        '{"type":"trendline","start":{"time":1700000000000,"price":3780},'
        '"end":{"time":1700003600000,"price":3795},"extend":true,"label":"Trend","color":"accent"},'
        '{"type":"box","start":{"price":3800,"time":1700003600000},'
        '"end":{"price":3810,"time":1700007200000},"label":"Supply","color":"bear"},'
        '{"type":"fibonacci","start":{"price":3810,"time":1700007200000},'
        '"end":{"price":3790,"time":1700003600000}},'
        '{"type":"label","time":1700003600000,"price":3795,"text":"Entry"}'
        ']}[/DRAWINGS]'
    )
    result = asyncio.run(agent.answer_with_llm(_router(text), "Draw support and trendline", CONTEXT))
    assert result is not None and result["source"] == "llm"
    assert "[DRAWINGS]" not in result["answer"]
    assert result["answer"] == "Drawn support at 3790 and a rising trendline."
    drawings = result["drawings"]
    assert [d["type"] for d in drawings] == ["hline", "trendline", "rect", "fib", "label"]
    assert drawings[0] == {"type": "hline", "price": 3790.0, "label": "Support", "color": "bull"}
    assert drawings[1]["extend"] is True
    assert drawings[2]["type"] == "rect"
    assert drawings[4]["text"] == "Entry"
    assert drawings[4]["time"] == 1700003600000


def test_ict_drawings_and_positions_are_normalised():
    text = (
        '[DRAWINGS]{"drawings":['
        '{"type":"liquidity","price":4010,"direction":"bull"},'
        '{"type":"break_of_structure","price":3995,"direction":"bear"},'
        '{"type":"change_of_character","price":3990},'
        '{"type":"market_structure_shift","price":3992,"direction":"bear"},'
        '{"type":"fair_value_gap","start":{"time":1700000000000,"price":3980},'
        '"end":{"time":1700003600000,"price":3992},"direction":"bull"},'
        '{"type":"order_block","high":3990,"low":3975,"from_ms":1700000000000,'
        '"to_ms":1700003600000,"direction":"bear"},'
        '{"type":"long_position","side":"long","entry":3995,"stop":3985,'
        '"tp1":4010,"target2":4020},'
        '{"type":"short","side":"sell","entry":4000,"stop":4010,"tp1":3980},'
        '{"type":"position","side":"sideways","entry":4000,"stop":3990}'
        ']}[/DRAWINGS]'
    )
    visible, drawings = agent.extract_drawings(text)
    assert visible == ""
    assert [d["type"] for d in drawings] == [
        "liq",
        "bos",
        "choch",
        "mss",
        "fvg",
        "ob",
        "position",
        "position",
    ]
    assert drawings[0] == {"type": "liq", "label": "LIQ", "color": "bull", "price": 4010.0}
    assert drawings[1]["color"] == "bear" and drawings[1]["price"] == 3995.0
    assert drawings[2] == {"type": "choch", "label": "CHoCH", "price": 3990.0}
    assert drawings[3]["color"] == "bear"
    assert drawings[4]["type"] == "fvg" and drawings[4]["color"] == "bull"
    assert drawings[4]["start"] == {"price": 3980.0, "time": 1700000000000}
    assert drawings[4]["end"] == {"price": 3992.0, "time": 1700003600000}
    assert drawings[5]["type"] == "ob" and drawings[5]["color"] == "bear"
    assert drawings[5]["start"] == {"price": 3990.0, "time": 1700000000000}
    assert drawings[5]["end"] == {"price": 3975.0, "time": 1700003600000}
    assert drawings[6] == {
        "type": "position",
        "side": "LONG",
        "entry": 3995.0,
        "stop": 3985.0,
        "tp1": 4010.0,
        "tp2": 4020.0,
    }
    assert drawings[7] == {
        "type": "position",
        "side": "SHORT",
        "entry": 4000.0,
        "stop": 4010.0,
        "tp1": 3980.0,
    }


def test_bos_choch_with_two_timestamps_become_line_segments():
    text = (
        '[DRAWINGS]{"drawings":['
        '{"type":"bos","start":{"time":1700000000000,"price":4000},"end":{"time":1700003600000,"price":4020},"label":"BOS","direction":"bull"},'
        '{"type":"choch","price":3990,"label":"CHoCH flat","direction":"bear"}'
        ']}[/DRAWINGS]'
    )
    _, drawings = agent.extract_drawings(text)
    assert drawings == [
        {
            "type": "bos",
            "label": "BOS",
            "color": "bull",
            "start": {"time": 1700000000000, "price": 4000.0},
            "end": {"time": 1700003600000, "price": 4020.0},
        },
        {"type": "choch", "label": "CHoCH flat", "color": "bear", "price": 3990.0},
    ]


def test_positions_keep_only_levels_on_the_correct_side_of_entry():
    text = (
        '[DRAWINGS]{"drawings":['
        '{"type":"position","side":"long","entry":4000,"stop":4010,"tp1":4050},'
        '{"type":"position","side":"short","entry":4000,"stop":4010,"tp1":3990,"tp2":4020}'
        ']}[/DRAWINGS]'
    )
    _, drawings = agent.extract_drawings(text)
    assert drawings == [
        {
            "type": "position",
            "side": "SHORT",
            "entry": 4000.0,
            "stop": 4010.0,
            "tp1": 3990.0,
        }
    ]


def test_unclosed_draw_block_is_stripped_and_recovered():
    text = 'Here you go.\n[DRAWINGS]{"drawings":[{"type":"hline","price":3790}]}'
    visible, drawings = agent.extract_drawings(text)
    assert visible == "Here you go."
    assert drawings == [{"type": "hline", "price": 3790.0}]


def test_invalid_drawings_are_dropped_and_empty_reply_confirms_the_drawing():
    text = '[DRAWINGS]{"drawings":[{"type":"hline","price":-5},{"type":"nonsense","price":10}]}[/DRAWINGS]'
    result = asyncio.run(agent.answer_with_llm(_router(text), "Draw", CONTEXT))
    assert result is not None
    assert result["answer"]  # never blank
    assert result["drawings"] == []

    text = '[DRAWINGS]{"drawings":[{"type":"hline","price":3790}]}[/DRAWINGS]'
    result = asyncio.run(agent.answer_with_llm(_router(text), "Draw support", CONTEXT))
    assert result is not None
    assert result["answer"].startswith("Drawn on the chart")
    assert len(result["drawings"]) == 1


def test_intent_block_is_parsed_into_intent_keywords():
    text = 'Here is the layout.\n[DRAWINGS]{"intent":["bos","fvg","long"]}[/DRAWINGS]'
    visible, drawings = agent.extract_drawings(text)
    assert visible == "Here is the layout."
    assert [d["keyword"] for d in drawings] == ["bos", "fvg", "long"]
    assert all(d["type"] == "_intent" for d in drawings)


def test_intent_block_drives_the_computed_geometry():
    chart = {
        "symbol": "XAUUSD",
        "timeframe": "15m",
        "recent_bars": [
            {
                "t": 1_700_000_000_000 + i * 900_000,
                "o": 4000.0 + (8.0 if i % 2 == 0 else -8.0),
                "h": 4005.0,
                "l": 3995.0,
                "c": 4000.0 + (8.0 if i % 2 == 0 else -8.0),
            }
            for i in range(40)
        ],
    }
    text = 'Long setup on the chart.\n[DRAWINGS]{"intent":["long"]}[/DRAWINGS]'
    result = asyncio.run(
        agent.answer_with_llm(_router(text), "What's the plan?", {**CONTEXT, "chart": chart})
    )
    assert result is not None
    kinds = [d["type"] for d in result["drawings"]]
    assert "position" in kinds
    position = next(d for d in result["drawings"] if d["type"] == "position")
    assert position["side"] == "LONG"
    assert position["stop"] < position["entry"] < position["tp1"]


_CHART = {
    "symbol": "XAUUSD",
    "timeframe": "15m",
    "recent_bars": [
        {
            "t": 1_700_000_000_000 + i * 900_000,
            "o": 4000.0 + (8.0 if i % 2 == 0 else -8.0),
            "h": 4005.0,
            "l": 3995.0,
            "c": 4000.0 + (8.0 if i % 2 == 0 else -8.0),
        }
        for i in range(40)
    ],
}


def test_prompt_context_shrinks_the_chart_to_what_the_model_can_read():
    context = agent._prompt_context({"chart": {**_CHART, "recent_bars": _CHART["recent_bars"] * 10}})
    assert context["chart"]["bar_count"] == 60
    assert "bars" in context["chart"]
    # The desk keeps the full history; only the model's copy is trimmed.
    assert len(context["chart"]["bars"]) == 60
    assert context["chart"]["bars"][0][1] == 4008.0


def test_the_desk_draws_the_chart_even_when_the_model_is_unavailable():
    """A rate-limited provider must not leave the user with a blank chart."""
    from app.engines.llm.router import ModelUnavailableError

    class FailingRouter:
        async def complete(self, request):
            raise ModelUnavailableError("All LLM providers failed (groq:429).")

    class FakeDB:
        def scalar(self, *args, **kwargs):
            return None

        def scalars(self, *args, **kwargs):
            return _EmptyResult()

        def get(self, *args, **kwargs):
            return None

    class _EmptyResult:
        def all(self):
            return []

    class FakeUser:
        id = "usr_test"

    result = asyncio.run(
        agent.answer(FakeDB(), FakeUser(), "Draw the ICT setup", FailingRouter(), {"chart": _CHART})
    )
    assert result["source"] == "rules"
    assert result["drawings"], "the desk must still draw the layout"
    assert any(d["type"] == "position" for d in result["drawings"])
    assert "fallback_reason" in result


def test_the_answer_quotes_the_desk_levels_not_the_model_guesses():
    text = (
        "The long looks good around 3999 with a stop at 3990.\n"
        '[DRAWINGS]{"intent":["long"]}[/DRAWINGS]'
    )
    result = asyncio.run(
        agent.answer_with_llm(_router(text), "Draw a long", {**CONTEXT, "chart": _CHART})
    )
    assert result is not None
    position = next(d for d in result["drawings"] if d["type"] == "position")
    assert position["stop"] < position["entry"] < position["tp1"]
    # The desk's own numbers lead the answer, so the text cannot disagree with
    # the chart.
    assert f"entry {position['entry']}" in result["answer"]
    assert f"stop {position['stop']}" in result["answer"]


def test_answer_with_llm_pins_the_single_chat_model():
    captured: dict = {}

    def handler(request):
        captured["provider"] = request.provider
        captured["model"] = request.model
        return "There is no card yet."

    result = asyncio.run(agent.answer_with_llm(StaticRouter(handler=handler), "What is my plan?", CONTEXT))
    assert result is not None and result["source"] == "llm"
    assert captured == {"provider": "groq", "model": "qwen/qwen3.8-27b"}


def test_answer_with_llm_honours_the_trader_model_pick():
    captured: dict = {}

    def handler(request):
        captured["provider"] = request.provider
        captured["model"] = request.model
        return "There is no card yet."

    result = asyncio.run(
        agent.answer_with_llm(
            StaticRouter(handler=handler),
            "What is my plan?",
            CONTEXT,
            provider="xkiro",
            model="qwen/qwen3.8-max:free",
        )
    )
    assert result is not None and result["source"] == "llm"
    assert captured == {"provider": "xkiro", "model": "qwen/qwen3.8-max:free"}


def test_no_provider_falls_back_to_rules():
    class Unavailable:
        def select(self, role, *, require=()):
            return None

        async def complete(self, request):
            raise ModelUnavailableError("none")

    result = asyncio.run(agent.answer_with_llm(Unavailable(), "What is my plan?", CONTEXT))
    assert result is not None and result["discarded"] is True
    assert "none" in result["reason"]


class _DB:
    """The smallest thing `answer()` needs: no rows, so the context is empty."""

    def scalar(self, *args, **kwargs):
        return None

    def scalars(self, *args, **kwargs):
        class _Rows:
            def all(self):
                return []

        return _Rows()

    def get(self, *args, **kwargs):
        return None


def test_answer_prefers_the_llm_and_falls_back_cleanly():
    class User:
        id = "usr_test"
        plan = "vip"

    db = _DB()
    answered = asyncio.run(agent.answer(db, User(), "What is my plan?", _router("There is no card yet.")))
    assert answered["source"] == "llm"

    # Even a general reply with arbitrary numbers is a valid LLM answer now.
    general = asyncio.run(agent.answer(db, User(), "What is 2 + 2?", _router("2 + 2 = 4.")))
    assert general["source"] == "llm"
    assert general["answer"] == "2 + 2 = 4."
