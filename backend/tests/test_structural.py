"""The structural setup the Chart Analyzer is allowed to quote.

What has to stay true: no card without a trend, no card against the higher timeframe,
no card without a trigger, a stop that is never inside the noise, targets in order and
above the desk's reward:risk floor, and the same bars always producing the same card.
"""

from __future__ import annotations

import math

from app.services import structural


def _series(*, drift: float, n: int = 300, start: float = 3700.0, wobble: float = 0.6, seed: int = 7):
    """A deterministic OHLC series with a chosen drift per bar."""
    bars = []
    price = start
    ts = 1_700_000_000_000
    for i in range(n):
        wave = math.sin(i / 3.0) * wobble + math.sin(seed + i / 7.0) * wobble * 0.5
        open_ = price
        close = price + drift + wave * 0.15
        high = max(open_, close) + abs(wave) * 0.8 + 0.2
        low = min(open_, close) - abs(wave) * 0.8 - 0.2
        bars.append({"t": ts + i * 900_000, "o": round(open_, 2), "h": round(high, 2),
                     "l": round(low, 2), "c": round(close, 2)})
        price = close
    return bars


def _uptrend_with_breakout():
    """Steady climb, then one bar that closes above the last 20 bars."""
    bars = _series(drift=0.55, n=300)
    last = bars[-1]
    top = max(bar["h"] for bar in bars[-21:-1])
    close = round(top + 1.4, 2)
    last.update({"o": round(close - 1.0, 2), "c": close, "h": round(close + 0.3, 2), "l": round(close - 1.2, 2)})
    return bars


def _downtrend_with_breakdown():
    bars = _series(drift=-0.55, n=300)
    last = bars[-1]
    bottom = min(bar["l"] for bar in bars[-21:-1])
    close = round(bottom - 1.4, 2)
    last.update({"o": round(close + 1.0, 2), "c": close, "h": round(close + 1.2, 2), "l": round(close - 0.3, 2)})
    return bars


def _assert_ladder(card):
    entry, stop = card["entry"], card["stop"]
    risk = abs(entry - stop)
    assert risk > 0
    values = [card[f"tp{i}"] for i in range(1, 6)]
    if card["direction"] == "BUY":
        assert stop < entry < values[0] < values[1] < values[2] < values[3] < values[4]
    else:
        assert stop > entry > values[0] > values[1] > values[2] > values[3] > values[4]
    rs = [abs(value - entry) / risk for value in values]
    assert 0.5 <= rs[0] <= 1.0 + 1e-6
    assert 1.0 <= rs[1] <= 1.5 + 1e-6
    assert 1.5 < rs[2] <= 2.0 + 1e-6
    assert 2.0 < rs[3] <= 2.5 + 1e-6
    assert 2.5 < rs[4] <= 3.0 + 1e-6


def test_a_quiet_market_produces_no_card():
    setup = structural.evaluate(symbol="XAUUSD", timeframe="15m", bars=_series(drift=0.0, wobble=0.05), digits=2)
    assert setup.found is False
    assert setup.card is None
    assert "flat" in setup.reason.lower() or "trigger" in setup.reason.lower()


def test_too_few_bars_produces_no_card():
    setup = structural.evaluate(symbol="XAUUSD", timeframe="15m", bars=_series(drift=0.5, n=40), digits=2)
    assert setup.found is False
    assert "bars" in setup.reason


def test_an_uptrend_break_gives_a_long_with_levels_in_order():
    setup = structural.evaluate(symbol="XAUUSD", timeframe="15m", bars=_uptrend_with_breakout(), digits=2)
    assert setup.found is True, setup.reason
    card = setup.card
    assert card is not None
    assert card["direction"] == "BUY"
    assert card["trigger"] == "breakout"
    _assert_ladder(card)
    risk = card["entry"] - card["stop"]
    assert card["tp1"] - card["entry"] == round(risk * structural.TP1_R, 2) or abs(
        (card["tp1"] - card["entry"]) / risk - structural.TP1_R
    ) < 0.02


def test_a_downtrend_break_gives_a_short_with_levels_in_order():
    setup = structural.evaluate(symbol="XAUUSD", timeframe="15m", bars=_downtrend_with_breakdown(), digits=2)
    assert setup.found is True, setup.reason
    card = setup.card
    assert card is not None
    assert card["direction"] == "SELL"
    assert card["stop"] > card["entry"] > card["tp1"] > card["tp2"]


def test_the_stop_always_clears_the_noise():
    for bars in (_uptrend_with_breakout(), _downtrend_with_breakdown()):
        setup = structural.evaluate(symbol="XAUUSD", timeframe="15m", bars=bars, digits=2)
        assert setup.found is True, setup.reason
        card = setup.card
        assert card is not None
        assert card["stop_atr"] >= structural.STOP_MIN_ATR - 0.01
        assert card["stop_atr"] <= structural.STOP_MAX_ATR + 0.01


def test_the_higher_timeframe_vetoes_a_counter_trend_signal():
    # A series that climbs on the chart but whose folded higher timeframe is falling:
    # chop upward inside a long slide.
    bars = _series(drift=-0.8, n=260)
    tail = bars[200:]
    price = tail[-1]["c"]
    for i, bar in enumerate(tail):
        price += 0.9
        bar.update({"o": round(price - 0.7, 2), "c": round(price, 2),
                    "h": round(price + 0.4, 2), "l": round(price - 0.9, 2),
                    "t": bars[200 + i]["t"]})
    setup = structural.evaluate(symbol="XAUUSD", timeframe="15m", bars=bars, digits=2)
    if setup.found:  # the veto may also show up as "flat"; either way it is not a long
        assert setup.card is not None
        assert setup.card["direction"] == "SELL"


def test_same_bars_give_the_same_card():
    bars = _uptrend_with_breakout()
    first = structural.evaluate(symbol="XAUUSD", timeframe="15m", bars=bars, digits=2).card
    second = structural.evaluate(symbol="XAUUSD", timeframe="15m", bars=list(bars), digits=2).card
    assert first == second


def test_htf_trend_reads_the_folded_series():
    up = _series(drift=0.8, n=320)
    down = _series(drift=-0.8, n=320)
    assert structural.htf_trend(up) == 1
    assert structural.htf_trend(down) == -1
    assert structural.htf_trend(_series(drift=0.0, wobble=0.02, n=320)) == 0


def test_reasoning_mentions_the_parts_a_trader_can_check():
    setup = structural.evaluate(symbol="XAUUSD", timeframe="15m", bars=_uptrend_with_breakout(), digits=2)
    assert setup.card is not None
    text = structural.reasoning(setup.card, symbol="XAUUSD", timeframe="15m", label="Gold")
    assert "Gold 15m" in text
    assert "stop" in text.lower()
    assert "TP1" in text


# ---------------------------------------------------------------- the ladder
# The analyzer publishes a plan on every readable series. These lock the rungs in
# order: the gated card wins when it can, and every weaker rung still names itself.


def test_the_ladder_prefers_the_gated_card():
    setup = structural.evaluate_any(symbol="XAUUSD", timeframe="15m", bars=_uptrend_with_breakout(), digits=2)
    assert setup.found is True
    assert setup.tier == structural.TIER_GATED
    assert setup.card is not None
    assert setup.card["quality"] == "high"
    assert setup.card["order_type"] == "MARKET"
    assert setup.card["entry"] == structural.evaluate(
        symbol="XAUUSD", timeframe="15m", bars=_uptrend_with_breakout(), digits=2
    ).card["entry"]


def test_a_trend_without_a_trigger_publishes_a_labelled_pullback_limit():
    bars = _series(drift=0.55, n=300)
    setup = structural.evaluate_any(symbol="XAUUSD", timeframe="15m", bars=bars, digits=2)
    assert setup.found is True, setup.reason
    card = setup.card
    assert card is not None
    assert setup.tier == structural.TIER_PULLBACK
    assert card["order_type"] == "LIMIT"
    assert card["direction"] == "BUY"
    # A limit below the price and never more than 0.9xATR away, so it stays
    # reachable, and honestly a different order from a market entry.
    price = bars[-1]["c"]
    assert card["entry"] <= price
    assert price - card["entry"] <= 0.9 * card["atr"] + 1e-6
    assert price - card["entry"] >= structural.MIN_LIMIT_DISTANCE_ATR * card["atr"] - 1e-6
    assert "limit" in card["trigger_note"]
    assert card["stop"] < card["entry"] < card["tp1"] < card["tp2"]
    assert card["quality"] == "medium"


def test_a_flat_series_publishes_a_momentum_plan_that_admits_it():
    setup = structural.evaluate_any(symbol="XAUUSD", timeframe="15m", bars=_series(drift=0.0, wobble=0.05), digits=2)
    assert setup.found is True, setup.reason
    card = setup.card
    assert card is not None
    assert setup.tier == structural.TIER_MOMENTUM
    assert card["quality"] == "low"
    assert card["trigger"] in {"momentum", "breakout"}
    assert card["stop"] != card["entry"]
    _assert_ladder(card)


def test_the_ladder_needs_far_fewer_bars_than_the_strict_gate():
    short = _series(drift=0.55, n=structural.MIN_BARS - 10)
    assert structural.evaluate(symbol="XAUUSD", timeframe="15m", bars=short, digits=2).found is False
    assert structural.evaluate_any(symbol="XAUUSD", timeframe="15m", bars=short, digits=2).found is True


def test_a_series_too_short_for_even_the_ladder_says_so():
    setup = structural.evaluate_any(symbol="XAUUSD", timeframe="15m", bars=_series(drift=0.5, n=8), digits=2)
    assert setup.found is False
    assert "bars" in setup.reason


def test_twenty_bars_are_enough_for_the_weakest_rung():
    setup = structural.evaluate_any(symbol="XAUUSD", timeframe="15m", bars=_series(drift=0.5, n=20), digits=2)
    assert setup.found is True, setup.reason
    assert setup.card is not None
    assert setup.tier != structural.TIER_GATED


def test_a_series_with_no_volatility_still_gets_a_sized_plan():
    """A dead-flat series has ATR 0. The floor must still size a stop, not go silent."""
    bars = [
        {"t": 1_700_000_000_000 + i * 900_000, "o": 100.0, "h": 100.0, "l": 100.0, "c": 100.0}
        for i in range(40)
    ]
    setup = structural.evaluate_any(symbol="XAUUSD", timeframe="15m", bars=bars, digits=2)
    assert setup.found is True, setup.reason
    card = setup.card
    assert card is not None
    assert card["entry"] == 100.0
    assert card["stop"] != card["entry"]
    risk = abs(card["entry"] - card["stop"])
    assert risk > 0
    _assert_ladder(card)


def test_the_floor_quotes_from_a_price_and_a_volatility_alone():
    setup = structural.evaluate_at(price=3710.4, atr=2.0, digits=2)
    assert setup.found is True, setup.reason
    card = setup.card
    assert card is not None
    assert card["order_type"] == "MARKET"
    assert card["stop"] == round(3710.4 - 1.8 * 2.0, 2)
    assert card["tp1"] > card["entry"] > card["stop"]
    assert card["quality"] == "low"
    # No price, no plan: the floor never invents a number.
    assert structural.evaluate_at(price=0.0, atr=2.0, digits=2).found is False


def test_repair_moves_the_entry_to_the_price_and_keeps_the_risk():
    card = structural.evaluate(symbol="XAUUSD", timeframe="15m", bars=_uptrend_with_breakout(), digits=2).card
    assert card is not None
    moved = structural.repair(card, price=card["entry"] + 12.0, atr=2.0, digits=2)
    assert moved["repaired"] is True
    assert abs(moved["entry"] - (card["entry"] + 12.0)) <= 1e-9
    risk = abs(moved["entry"] - moved["stop"])
    assert risk >= 0.8 * 2.0 - 1e-9
    _assert_ladder(moved)


def test_every_rung_has_a_label_and_a_quality():
    for tier in (
        structural.TIER_GATED,
        structural.TIER_ALIGNED_TRIGGER,
        structural.TIER_PULLBACK,
        structural.TIER_COUNTER,
        structural.TIER_MOMENTUM,
    ):
        assert structural.TIER_LABELS[tier]
        assert structural.TIER_QUALITY[tier] in {"high", "medium", "low"}

# ------------------------------------------------------- engine strength layer


def _healthy_rejection_series(*, drift: float = 0.05):
    """A calm uptrend that pulls back to the mean and rejects: a tradeable setup."""
    bars = []
    price = 3700.0
    ts = 1_700_000_000_000
    for index in range(300):
        wave = math.sin(index / 2.3) * 1.8 + math.sin(7 + index / 5.0) * 0.54
        open_ = price
        close = price + drift + wave * 0.3
        high = max(open_, close) + abs(wave) * 0.4 + 0.2
        low = min(open_, close) - abs(wave) * 0.4 - 0.2
        bars.append(
            {"t": ts + index * 900_000, "o": round(open_, 2), "h": round(high, 2), "l": round(low, 2), "c": round(close, 2)}
        )
        price = close
    import numpy as np

    closes = np.array([b["c"] for b in bars])
    highs = np.array([b["h"] for b in bars])
    lows = np.array([b["l"] for b in bars])
    e20 = float(structural.ema_series(closes, 20)[-1])
    atr = structural._safe_atr(highs, lows, closes)
    bars[-1].update(
        {
            "o": round(e20, 2),
            "c": round(e20 + 0.35 * atr, 2),
            "h": round(e20 + 0.45 * atr, 2),
            "l": round(e20 - 0.5 * atr, 2),
        }
    )
    # A gentle, realistic higher-timeframe uptrend: its EMA20/50 gap stays well
    # inside the v3 1.5xATR stretch limit (a near-linear 0.7/bar ramp was ~35xATR,
    # which v3 correctly refuses as a late chase).
    htf = [
        {
            "t": 1_700_000_000_000 + i * 3_600_000,
            "o": 2000 + i * 0.02,
            "h": 2000 + i * 0.02 + 0.3,
            "l": 2000 + i * 0.02 - 0.3,
            "c": 2000 + i * 0.02,
        }
        for i in range(140)
    ]
    return bars, htf


def test_an_overextended_breakout_is_priced_but_not_trade_ready():
    setup = structural.evaluate_any(symbol="XAUUSD", timeframe="15m", bars=_uptrend_with_breakout(), digits=2)
    assert setup.found is True and setup.tier == structural.TIER_GATED
    card = setup.card
    assert card is not None
    # The structural setup still exists and is fully priced...
    assert card["entry"] > 0 and card["stop"] < card["entry"] < card["tp1"] < card["tp2"]
    # ...but the measured filter blocks it from publication as a trade.
    assert card["trade_ready"] is False
    assert card["extension_atr"] > structural.MAX_EXTENSION_ATR
    assert any("chase" in warning.lower() or "exhaustion" in warning.lower() for warning in card["warnings"])
    assert card["strength"] is not None and 0.0 <= card["strength"] <= 1.0
    assert card["grade"] in {"A+", "A", "B", "C", "D"}
    assert card["strength_factors"]
    for factor in card["strength_factors"]:
        assert factor["name"] and factor["max"] > 0 and 0 <= factor["score"] <= factor["max"]


def test_a_clean_pullback_rejection_is_trade_ready_and_scored():
    bars, htf = _healthy_rejection_series()
    setup = structural.evaluate_any(
        symbol="XAUUSD", timeframe="15m", bars=bars, digits=2, htf_bars=htf
    )
    assert setup.found is True and setup.tier == structural.TIER_GATED, setup.reason
    card = setup.card
    assert card is not None
    assert card["trigger"] == "rejection"
    assert card["trade_ready"] is True
    assert card["extension_atr"] <= structural.MAX_EXTENSION_ATR
    assert structural.RSI_EXHAUSTION_LOW <= card["rsi14"] <= structural.RSI_EXHAUSTION_HIGH
    assert 0 < card["strength_score"] <= 100
    assert card["warnings"] == []
    text = structural.reasoning(card, symbol="XAUUSD", timeframe="15m", label="Gold")
    assert "Setup strength" in text
    assert "grade" in text


def _calm_pullback_series():
    """A calm uptrend that sits near the mean without firing a trigger."""
    bars = []
    price = 3700.0
    ts = 1_700_000_000_000
    for index in range(300):
        wave = math.sin(index / 2.3) * 1.5 + math.sin(7 + index / 5.0) * 0.54
        open_ = price
        close = price + 0.04 + wave * 0.3
        high = max(open_, close) + abs(wave) * 0.3 + 0.2
        low = min(open_, close) - abs(wave) * 0.3 - 0.2
        bars.append(
            {"t": ts + index * 900_000, "o": round(open_, 2), "h": round(high, 2), "l": round(low, 2), "c": round(close, 2)}
        )
        price = close
    _, htf = _healthy_rejection_series()
    return bars, htf


def test_a_strong_htf_aligned_pullback_limit_is_trade_ready():
    """v11: a B+ pullback limit waiting at the 20 EMA is trade-ready when the HTF agrees."""
    bars, htf = _calm_pullback_series()
    setup = structural.evaluate_any(symbol="XAUUSD", timeframe="15m", bars=bars, digits=2, htf_bars=htf)
    assert setup.found is True and setup.tier == structural.TIER_PULLBACK, setup.reason
    card = setup.card
    assert card is not None
    assert card["order_type"] == "LIMIT"
    assert card["strength_score"] >= structural.MIN_TRADE_READY_STRENGTH
    assert card["trade_ready"] is True
    assert card["pullback_ready"] is True
    assert card["gated_ready"] is False
    assert card["stop"] < card["entry"] < card["tp1"] < card["tp2"]


def test_a_pullback_limit_without_higher_timeframe_agreement_stays_a_plan():
    bars, _ = _calm_pullback_series()
    setup = structural.evaluate_any(symbol="XAUUSD", timeframe="15m", bars=bars, digits=2, htf_bars=[])
    assert setup.found is True and setup.tier == structural.TIER_PULLBACK, setup.reason
    card = setup.card
    assert card is not None
    assert card["pullback_ready"] is False
    assert card["trade_ready"] is False


def test_a_breakout_is_trade_ready_only_at_grade_b_or_better():
    """v11: a breakout continuation is trade-ready when the read grades B+ (60)."""
    import copy

    bars, htf = _healthy_rejection_series()
    breakout = copy.deepcopy(bars)
    level = max(bar["h"] for bar in breakout[-21:-1])
    close = round(level + 0.05, 2)
    breakout[-1].update(
        {
            "o": round(close - 0.2, 2),
            "c": close,
            "h": round(close + 0.1, 2),
            "l": round(close - 0.3, 2),
        }
    )
    setup = structural.evaluate_any(
        symbol="XAUUSD", timeframe="15m", bars=breakout, digits=2, htf_bars=htf
    )
    assert setup.found is True and setup.tier == structural.TIER_GATED, setup.reason
    card = setup.card
    assert card is not None
    assert card["trigger"] == "breakout"
    assert card["trigger_ready"] is False
    strong = card["strength_score"] >= structural.MIN_TRADE_READY_STRENGTH
    assert card["trade_ready"] is strong
    assert card["entry"] > 0 and card["stop"] < card["entry"] < card["tp1"] < card["tp2"]
    if not strong:
        assert any("breakout continuation entry" in warning.lower() for warning in card["warnings"])


def test_contracting_volatility_is_a_caution_not_a_blocker():
    """v11: a contracting ATR is warned about, no longer a hard veto on trade_ready."""
    import copy

    bars, htf = _healthy_rejection_series()
    quiet = copy.deepcopy(bars)
    for bar in quiet[-8:]:
        mid = (bar["h"] + bar["l"]) / 2.0
        half = (bar["h"] - bar["l"]) * 0.25 / 2.0
        bar["h"] = round(mid + half, 2)
        bar["l"] = round(mid - half, 2)
    setup = structural.evaluate_any(
        symbol="XAUUSD", timeframe="15m", bars=quiet, digits=2, htf_bars=htf
    )
    assert setup.found is True and setup.tier == structural.TIER_GATED, setup.reason
    card = setup.card
    assert card is not None
    assert card["atr_ratio"] < structural.MIN_VOLATILITY_RATIO
    assert card["volatility_expanding"] is False
    assert any("contracting" in warning.lower() for warning in card["warnings"])
    assert card["entry"] > 0 and card["stop"] < card["entry"] < card["tp1"] < card["tp2"]
    # The rejection rule and the safety bands still decide trade_ready.
    assert card["trade_ready"] is True


def test_a_mature_trend_above_the_adx_cap_is_priced_but_not_trade_ready():
    bars, htf = _healthy_rejection_series(drift=0.11)
    setup = structural.evaluate_any(
        symbol="XAUUSD", timeframe="15m", bars=bars, digits=2, htf_bars=htf
    )
    assert setup.found is True and setup.tier == structural.TIER_GATED, setup.reason
    card = setup.card
    assert card is not None
    assert card["adx14"] > structural.MAX_ADX
    assert card["adx_ready"] is False
    assert card["trade_ready"] is False
    assert card["entry"] > 0 and card["stop"] < card["entry"] < card["tp1"] < card["tp2"]
    assert any("trend-maturity cap" in warning.lower() for warning in card["warnings"])


def test_a_slow_timeframe_is_priced_but_not_trade_ready():
    bars, htf = _healthy_rejection_series()
    setup = structural.evaluate_any(
        symbol="XAUUSD", timeframe="1d", bars=bars, digits=2, htf_bars=htf
    )
    assert setup.found is True and setup.tier == structural.TIER_GATED, setup.reason
    card = setup.card
    assert card is not None
    assert card["timeframe_ready"] is False
    assert card["trade_ready"] is False
    assert card["entry"] > 0 and card["stop"] < card["entry"] < card["tp1"] < card["tp2"]
    assert any("measured trade-ready timeframes" in warning.lower() for warning in card["warnings"])


def test_a_4h_gated_setup_is_trade_ready():
    """v12: 4h gated B+ setups measured in line with 1h, so 4h is published."""
    bars, htf = _healthy_rejection_series()
    setup = structural.evaluate_any(
        symbol="XAUUSD", timeframe="4h", bars=bars, digits=2, htf_bars=htf
    )
    assert setup.found is True and setup.tier == structural.TIER_GATED, setup.reason
    card = setup.card
    assert card is not None
    assert card["timeframe_ready"] is True
    assert card["strength_score"] >= structural.MIN_TRADE_READY_STRENGTH
    assert card["trade_ready"] is True
    assert card["gated_ready"] is True


def test_a_30m_pullback_and_gated_are_trade_ready():
    """v14: all three ready rungs publish on 30m."""
    bars, htf = _calm_pullback_series()
    setup = structural.evaluate_any(
        symbol="XAUUSD", timeframe="30m", bars=bars, digits=2, htf_bars=htf
    )
    assert setup.found is True and setup.tier == structural.TIER_PULLBACK, setup.reason
    card = setup.card
    assert card is not None
    assert card["timeframe_ready"] is True
    assert card["pullback_ready"] is True
    assert card["trade_ready"] is True

    gated_bars, gated_htf = _healthy_rejection_series()
    gated = structural.evaluate_any(
        symbol="XAUUSD", timeframe="30m", bars=gated_bars, digits=2, htf_bars=gated_htf
    )
    assert gated.found is True and gated.tier == structural.TIER_GATED, gated.reason
    assert gated.card is not None
    assert gated.card["timeframe_ready"] is True
    assert gated.card["gated_ready"] is True
    assert gated.card["trade_ready"] is True


def _flat_htf() -> list[dict[str, float | int]]:
    """A readable higher timeframe with a flat EMA20/50 stack (undecided trend)."""
    return [
        {
            "t": 1_700_000_000_000 + index * 3_600_000,
            "o": 2000.0,
            "h": 2000.2,
            "l": 1999.8,
            "c": 2000.0 + (0.05 if index % 2 else -0.05),
        }
        for index in range(140)
    ]


def test_a_readable_undecided_htf_allows_an_aligned_trigger():
    """v12: aligned trigger is trade-ready at B+ only when HTF is readable and flat."""
    bars, _ = _healthy_rejection_series()
    setup = structural.evaluate_any(
        symbol="XAUUSD", timeframe="15m", bars=bars, digits=2, htf_bars=_flat_htf()
    )
    assert setup.found is True and setup.tier == structural.TIER_ALIGNED_TRIGGER, setup.reason
    card = setup.card
    assert card is not None
    assert card["htf_readable"] is True
    assert card["htf_trend"] == "undecided"
    assert card["strength_score"] >= structural.MIN_TRADE_READY_STRENGTH
    assert card["aligned_ready"] is True
    assert card["trade_ready"] is True

    unavailable = structural.evaluate_any(
        symbol="XAUUSD", timeframe="15m", bars=bars, digits=2, htf_bars=[]
    )
    assert unavailable.card is not None
    assert unavailable.card["htf_readable"] is False
    assert unavailable.card["aligned_ready"] is False
    assert unavailable.card["trade_ready"] is False


def test_chart_analyzer_signal_kind_respects_trade_ready():
    from app.services import chart_read

    ready_bars, htf = _healthy_rejection_series()
    ready = structural.evaluate_any(
        symbol="XAUUSD", timeframe="15m", bars=ready_bars, digits=2, htf_bars=htf
    )
    signal = chart_read.signal_from_setup(ready, symbol="XAUUSD", timeframe="15m", live_now=ready.card["entry"], source="test")
    assert signal["kind"] == "TRADE_NOW"
    assert signal["trade_ready"] is True
    assert signal["strength"] is not None and signal["grade"]

    weak = structural.evaluate_any(symbol="XAUUSD", timeframe="15m", bars=_uptrend_with_breakout(), digits=2)
    assert weak.card["trade_ready"] is False
    weak_signal = chart_read.signal_from_setup(
        weak, symbol="XAUUSD", timeframe="15m", live_now=weak.card["entry"], source="test"
    )
    assert weak_signal["kind"] == "PLAN"
    assert weak_signal["trade_ready"] is False
    assert weak_signal["warnings"]

def test_a_brand_new_ema_cross_is_flagged_and_not_trade_ready():
    bars = []
    price = 3700.0
    ts = 1_700_000_000_000
    for i in range(260):
        open_ = price
        close = price - 0.25
        bars.append(
            {"t": ts + i * 900_000, "o": round(open_, 2), "h": round(open_ + 0.3, 2), "l": round(close - 0.3, 2), "c": round(close, 2)}
        )
        price = close
    # Rally for 14 bars so the EMA20/50 stack crosses within the last 3 bars.
    for k in range(14):
        bars.append(
            {
                "t": ts + (260 + k) * 900_000,
                "o": round(price, 2),
                "h": round(price + 1.1, 2),
                "l": round(price - 0.2, 2),
                "c": round(price + 0.9, 2),
            }
        )
        price += 0.9
    setup = structural.evaluate_any(symbol="XAUUSD", timeframe="15m", bars=bars, digits=2)
    card = setup.card
    assert card is not None
    assert card["fresh_cross"] is True
    assert card["trade_ready"] is False
    assert any("crossed within the last 3 bars" in warning for warning in card["warnings"])


def test_a_stretched_higher_timeframe_is_priced_but_not_trade_ready():
    bars, _ = _healthy_rejection_series()
    stretched = [
        {
            "t": 1_700_000_000_000 + i * 3_600_000,
            "o": 2000 + i * 0.7,
            "h": 2000 + i * 0.7 + 0.3,
            "l": 2000 + i * 0.7 - 0.3,
            "c": 2000 + i * 0.7,
        }
        for i in range(140)
    ]
    setup = structural.evaluate_any(
        symbol="XAUUSD", timeframe="15m", bars=bars, digits=2, htf_bars=stretched
    )
    assert setup.found is True and setup.tier == structural.TIER_GATED
    card = setup.card
    assert card is not None
    assert card["htf_strength"] > structural.MAX_HTF_STRETCH_ATR
    assert card["htf_stretched"] is True
    assert card["trade_ready"] is False
    assert any("stretched" in warning for warning in card["warnings"])


def test_an_entry_not_holding_the_trend_side_of_the_mean_is_not_trade_ready():
    import numpy as np

    bars, htf = _healthy_rejection_series()
    closes = np.array([b["c"] for b in bars], dtype=float)
    e20 = float(structural.ema_series(closes, 20)[-1])
    atr = structural._safe_atr(
        np.array([b["h"] for b in bars]), np.array([b["l"] for b in bars]), closes
    )
    close = round(e20 + 0.05 * atr, 2)
    bars[-1].update(
        {
            "c": close,
            "l": round(min(bars[-1]["l"], close - 0.10), 2),
            "h": round(max(bars[-1]["h"], close + 0.20), 2),
        }
    )
    setup = structural.evaluate_any(
        symbol="XAUUSD", timeframe="15m", bars=bars, digits=2, htf_bars=htf
    )
    assert setup.found is True and setup.tier == structural.TIER_GATED
    card = setup.card
    assert card is not None
    assert card["extension_atr"] < structural.MIN_EXTENSION_ATR
    assert card["trade_ready"] is False
    assert any("trend side of the mean" in warning for warning in card["warnings"])
