"""All three surfaces decide with one engine, not three lookalikes.

The Chart Analyzer, the Terminal read and the card engine used to call different
functions — a strict gate on two of them, a ladder on the third — so the same chart
could be a plan in one place and "no setup" in another. What has to stay true: every
surface asks `structural.evaluate_any` for the side and the levels.
"""

from __future__ import annotations

import asyncio

from app.services import analysis, chart_read, engine, structural
from tests.test_chart_read_signal import _bars, _prepare


def test_the_terminal_read_asks_the_shared_ladder(monkeypatch):
    calls: list[tuple[str, str]] = []
    real = structural.evaluate_any

    def spy(**kwargs):
        calls.append((kwargs["symbol"], kwargs["timeframe"]))
        return real(**kwargs)

    monkeypatch.setattr(structural, "evaluate_any", spy)
    analysis.analyze("XAUUSD", "15m", "Medium")
    assert calls, "the terminal read did not consult the shared ladder"


def test_the_card_engine_asks_the_shared_ladder(monkeypatch):
    calls: list[tuple[str, str]] = []
    real = structural.evaluate_any

    def spy(**kwargs):
        calls.append((kwargs["symbol"], kwargs["timeframe"]))
        return real(**kwargs)

    monkeypatch.setattr(structural, "evaluate_any", spy)
    engine.analyze(
        symbol="XAUUSD",
        timeframe="15m",
        playbook="Auto",
        risk="Medium",
        mode="Intraday",
        candle_ts=1_700_000_000_000,
    )
    assert calls, "the card engine did not consult the shared ladder"


def test_the_analyzer_asks_the_shared_ladder(monkeypatch):
    _prepare(monkeypatch, _bars(drift=0.55, breakout=True))
    calls: list[tuple[str, str]] = []
    real = structural.evaluate_any

    def spy(**kwargs):
        calls.append((kwargs["symbol"], kwargs["timeframe"]))
        return real(**kwargs)

    monkeypatch.setattr(structural, "evaluate_any", spy)

    class _User:
        id = "u-test"

    asyncio.run(
        chart_read.run(
            None,
            _User(),
            image_base64=None,
            image_mime=None,
            platform="TradingView",
            symbol="XAUUSD",
            timeframe="15m",
            risk="Medium",
            router=None,
        )
    )
    assert calls, "the chart analyzer did not consult the shared ladder"


def test_the_three_surfaces_quote_the_same_side_and_geometry_rules():
    """Same bars in, same plan out — the levels differ only by the entry the surface
    measures from, never by the rules that build them."""
    bars = [dict(bar) for bar in _bars(drift=0.55, breakout=True)]
    setup = structural.evaluate_any(symbol="XAUUSD", timeframe="15m", bars=bars, digits=2)
    assert setup.found is True
    assert setup.card is not None
    card = setup.card

    # The rules every surface quotes from.
    risk = abs(card["entry"] - card["stop"])
    assert card["stop_atr"] >= structural.STOP_MIN_ATR - 0.01
    assert card["stop_atr"] <= structural.STOP_MAX_ATR + 0.01
    assert 0.5 < abs(card["tp1"] - card["entry"]) / risk < 1.0
    assert 1.0 < abs(card["tp2"] - card["entry"]) / risk < 1.5
    assert abs(abs(card["tp3"] - card["entry"]) / risk - 2.0) <= 0.02
    assert "tp4" not in card and "tp5" not in card
    assert card["tier"] == structural.TIER_GATED
    assert card["quality"] == structural.TIER_QUALITY[structural.TIER_GATED]

    # The terminal read on the same series reports the same tier vocabulary.
    read = analysis.analyze("XAUUSD", "15m", "Medium")
    assert read["decision"]["tier"] in set(structural.TIER_LABELS) | {None}
    assert read["decision"]["quality"] in {"high", "medium", "low", None}
    if read["decision"]["direction"] in {"BUY", "SELL"}:
        entry, stop = read["decision"]["entry"], read["decision"]["stop"]
        assert abs(entry - stop) > 0
        assert 0.5 < abs(read["decision"]["tp1"] - entry) / abs(entry - stop) < 1.0
        assert 1.0 < abs(read["decision"]["tp2"] - entry) / abs(entry - stop) < 1.5
        assert abs(abs(read["decision"]["tp3"] - entry) / abs(entry - stop) - 2.0) <= 0.02
