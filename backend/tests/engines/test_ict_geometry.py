"""The chart geometry is computed from the bars, not from the model's guess."""

from __future__ import annotations

from app.services import ict_geometry as geo


def _bars(count: int = 60, start: float = 4000.0) -> list[dict[str, float]]:
    """A zigzag tape with varied wicks, so fractals actually form."""
    bars: list[dict[str, float]] = []
    price = start
    seed = 7
    for i in range(count):
        seed = (seed * 1103515245 + 12345) % 2147483648
        noise = (seed % 1000) / 1000.0
        drift = 8.0 if i % 2 == 0 else -8.0
        o = price
        c = price + drift
        bars.append(
            {
                "t": 1_700_000_000_000 + i * 900_000,
                "o": o,
                "h": max(o, c) + 1.0 + noise * 2.0,
                "l": min(o, c) - 1.0 - (1.0 - noise) * 2.0,
                "c": c,
            }
        )
        price = c
    return bars


def _chart(bars: list[dict[str, float]], **extra) -> dict:
    return {"symbol": "XAUUSD", "timeframe": "15m", "recent_bars": bars, **extra}


def test_bars_accept_compact_arrays_and_objects() -> None:
    compact = [[1700000000000, 1.0, 2.0, 0.5, 1.5]]
    objects = [{"t": 1700000000000, "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5}]
    assert geo._bars({"recent_bars": compact}) == geo._bars({"recent_bars": objects})


def test_structure_segments_connect_two_candles() -> None:
    bars = _bars(40)
    break_at = bars[-6]["t"]
    lines = [{"kind": "bos", "price": bars[-8]["h"], "at_ms": break_at, "label": "BOS", "side": "bearish"}]
    geometry = geo.compute_ict(_chart(bars, ict_lines=lines))
    assert geometry["structure"], "a BOS in ict_lines must produce a segment"
    segment = geometry["structure"][0]
    assert segment["start"]["time"] != segment["end"]["time"]
    assert segment["start"]["time"] <= break_at <= segment["end"]["time"]
    assert segment["end"]["price"] == bars[-8]["h"]


def test_choch_keeps_its_own_label() -> None:
    bars = _bars(40)
    lines = [{"kind": "choch", "price": bars[-8]["l"], "at_ms": bars[-5]["t"], "label": "CHoCH", "side": "bullish"}]
    geometry = geo.compute_ict(_chart(bars, ict_lines=lines))
    assert geometry["structure"][0]["type"] == "choch"
    assert geometry["structure"][0]["label"] == "CHoCH"


def test_fvg_zones_come_from_real_gaps() -> None:
    bars = _bars(60)
    # Force a real gap so there is something to find.
    bars[10]["l"] = bars[10]["h"] + 5.0
    geometry = geo.compute_ict(_chart(bars))
    fvgs = [z for z in geometry["zones"] if z["type"] == "fvg"]
    assert fvgs
    for zone in fvgs:
        assert zone["start"]["price"] > 0
        assert zone["end"]["time"] >= zone["start"]["time"]


def test_position_levels_sit_on_the_correct_side() -> None:
    geometry = geo.compute_ict(_chart(_bars(40)))
    for side in ("LONG", "SHORT"):
        position = geometry["positions"][side]
        if side == "LONG":
            assert position["stop"] < position["entry"]
            assert position["tp1"] > position["entry"]
        else:
            assert position["stop"] > position["entry"]
            assert position["tp1"] < position["entry"]


def test_bos_without_timestamps_is_replaced_by_the_real_segment() -> None:
    bars = _bars(40)
    lines = [{"kind": "bos", "price": bars[-8]["h"], "at_ms": bars[-6]["t"], "label": "BOS", "side": "bearish"}]
    geometry = geo.compute_ict(_chart(bars, ict_lines=lines))
    repaired = geo.apply_geometry([{"type": "bos", "label": "BOS", "price": bars[-8]["h"]}], _chart(bars, ict_lines=lines))
    assert repaired[0]["start"]["time"] != repaired[0]["end"]["time"]
    assert repaired[0]["end"]["price"] == geometry["structure"][0]["end"]["price"]
    assert "price" not in repaired[0]


def test_position_with_inverted_stop_is_replaced() -> None:
    bars = _bars(40)
    repaired = geo.apply_geometry(
        [{"type": "position", "side": "LONG", "entry": 4000.0, "stop": 4010.0, "tp1": 3900.0}],
        _chart(bars),
    )
    assert repaired[0]["stop"] < repaired[0]["entry"]
    assert repaired[0]["tp1"] > repaired[0]["entry"]


def test_short_position_keeps_the_short_side_levels() -> None:
    bars = _bars(40)
    repaired = geo.apply_geometry(
        [{"type": "position", "side": "SHORT", "entry": 4000.0, "stop": 3990.0, "tp1": 4100.0}],
        _chart(bars),
    )
    assert repaired[0]["side"] == "SHORT"
    assert repaired[0]["stop"] > repaired[0]["entry"]
    assert repaired[0]["tp1"] < repaired[0]["entry"]


def _trending_bars(count: int = 80) -> list[dict[str, float]]:
    """A tape with real swings and breaks: an impulse, a pullback, an impulse.

    Each leg is long enough for the fractal window to find a swing, so the
    structure engine has levels to break.
    """
    closes = [4000, 4004, 4008, 4012, 4008, 4004, 4010, 4016, 4022, 4018, 4014, 4028]
    bars: list[dict[str, float]] = []
    for i, close in enumerate(closes):
        open_ = closes[i - 1] if i else close
        bars.append(
            {
                "t": 1_700_000_000_000 + i * 900_000,
                "o": open_,
                "h": max(open_, close) + 1.0,
                "l": min(open_, close) - 1.0,
                "c": close,
            }
        )
    return bars


def test_a_side_request_does_not_dump_the_whole_layout() -> None:
    bars = _trending_bars()
    chart = _chart(bars)
    for side, expected in (("long", "LONG"), ("short", "SHORT")):
        drawings = geo.build_ict_drawings(f"Give me a {side} setup", chart, force=True)
        assert drawings, f"a {side} setup must draw something"
        position = drawings[0]
        assert position["type"] == "position"
        assert position["side"] == expected
        # No wall of unrelated zones on top of the trade.
        assert len([d for d in drawings if d["type"] in ("fvg", "ob")]) == 0


def test_the_full_layout_is_only_for_an_unsided_request() -> None:
    bars = _trending_bars()
    chart = _chart(bars)
    drawings = geo.build_ict_drawings("Draw the ICT setup", chart, force=True)
    kinds = {d["type"] for d in drawings}
    assert "position" in kinds
    assert kinds & {"fvg", "ob", "bos", "choch"}


def test_fvg_without_times_gets_the_real_box() -> None:
    bars = _bars(60)
    bars[10]["l"] = bars[10]["h"] + 5.0
    chart = _chart(bars)
    geometry = geo.compute_ict(chart)
    zone = next(z for z in geometry["zones"] if z["type"] == "fvg")
    repaired = geo.apply_geometry(
        [{"type": "fvg", "label": "Bull FVG", "price": zone["start"]["price"]}], chart
    )
    assert repaired[0]["start"]["time"] is not None
    assert repaired[0]["end"]["time"] is not None


def test_liquidity_levels_are_derived_from_real_bars() -> None:
    bars = _bars(60)
    chart = _chart(bars)
    geometry = geo.compute_ict(chart)
    # Bars produce liquidity even with no engine lines.
    assert geometry["liquidity"], "the bars must contribute liquidity levels"
    for item in geometry["liquidity"]:
        assert item["type"] == "liq"
        assert item["price"] > 0
        assert item["label"] in ("BSL", "SSL", "EQH", "EQL", "LIQ")


def test_levels_trendlines_fib_and_range_are_computed() -> None:
    bars = _trending_bars()
    geometry = geo.compute_ict(_chart(bars))
    assert geometry["levels"], "support/resistance levels are computed from swings"
    assert geometry["trendlines"], "swings join into trendlines"
    assert geometry["fib"] is not None
    assert geometry["fib"]["start"]["price"] != geometry["fib"]["end"]["price"]
    assert any(item["label"] == "Premium" for item in geometry["range"])
    assert any(item["label"] == "EQ 50%" for item in geometry["range"])


def test_intents_draw_the_new_concepts() -> None:
    chart = _chart(_trending_bars())
    fib = geo.build_ict_drawings("Draw the fibonacci retracement", chart, force=True)
    assert [d["type"] for d in fib] == ["fib"]
    range_items = geo.build_ict_drawings("Show premium and discount range", chart, force=True)
    assert any(d.get("label") == "Premium" for d in range_items)
    levels = geo.build_ict_drawings("Draw key support and resistance levels", chart, force=True)
    assert any(d["type"] == "hline" for d in levels)
    trends = geo.build_ict_drawings("Draw trendlines", chart, force=True)
    assert any(d["type"] == "trendline" for d in trends)


def test_trendline_request_does_not_draw_bos() -> None:
    chart = _chart(_trending_bars())
    drawings = geo.build_ict_drawings("Draw the trendlines and channel", chart, force=True)
    kinds = {d["type"] for d in drawings}
    assert "trendline" in kinds
    assert "bos" not in kinds


def test_key_levels_request_draws_only_levels() -> None:
    chart = _chart(_trending_bars())
    drawings = geo.build_ict_drawings("Draw the key support and resistance levels", chart, force=True)
    assert drawings, "key levels must produce at least one level"
    assert {d["type"] for d in drawings} == {"hline"}


def test_model_intents_cannot_override_the_users_words() -> None:
    # A model that answers "key levels" with liquidity/fvg intents must not
    # paint those onto a levels request.
    import asyncio

    from app.engines.llm.router import StaticRouter
    from app.services import agent

    chart = _chart(_trending_bars())
    text = 'Here are the key levels.\n[DRAWINGS]{"intent":["liq","fvg"]}[/DRAWINGS]'
    result = asyncio.run(
        agent.answer_with_llm(
            StaticRouter(handler=lambda request: text),
            "Draw the key support and resistance levels",
            {"chart": chart},
        )
    )
    assert result is not None
    assert {d["type"] for d in result["drawings"]} == {"hline"}


def test_mentions_of_chart_are_not_drawing_requests() -> None:
    assert not geo.wants_drawings("Why is the chart red?")
    assert not geo.wants_drawings("What is an FVG on this chart?")


def test_named_concept_with_no_geometry_does_not_show_the_full_layout() -> None:
    chart = _chart(_trending_bars())
    # No swing high above the last close => no resistance level can exist.
    bars = list(chart["recent_bars"])
    bars[-1]["c"] = max(b["h"] for b in bars) + 50.0
    bars[-1]["h"] = bars[-1]["c"] + 1.0
    out = geo.desk_drawings("Draw key support and resistance levels", {"chart": chart})
    assert all(item["type"] == "hline" for item in out)


def test_tiny_chart_does_not_crash_any_concept() -> None:
    chart = _chart(_trending_bars()[:4])
    for question in (
        "Draw a long setup",
        "Draw key levels",
        "Draw fib retracement",
        "Draw the range",
        "Draw trendlines",
        "Draw the ICT setup",
    ):
        assert isinstance(geo.build_ict_drawings(question, chart, force=True), list)


def test_ict_layout_includes_all_sections_even_with_extra_terms() -> None:
    chart = _chart(_trending_bars())
    drawings = geo.build_ict_drawings(
        "Analyze this chart: full ICT/SMC read and draw the key levels, structure and zones",
        chart,
        force=True,
    )
    kinds = {d["type"] for d in drawings}
    assert kinds & {"fvg", "ob", "bos", "hline", "trendline"}
    assert len(kinds) >= 4
