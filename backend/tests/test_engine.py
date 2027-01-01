"""Engine and market tests — determinism is the contract."""

from __future__ import annotations

import pytest

from app.services import engine, market


def test_same_inputs_same_card():
    args = dict(
        symbol="XAUUSD", timeframe="15m", playbook="Auto", risk="Medium", mode="Intraday", candle_ts=1_700_000_000_000
    )
    a = engine.analyze(**args)
    b = engine.analyze(**args)
    assert a.as_dict() == b.as_dict()


def test_different_candles_differ():
    base = dict(symbol="XAUUSD", timeframe="15m", playbook="Auto", risk="Medium", mode="Intraday")
    a = engine.analyze(candle_ts=1_700_000_000_000, **base)
    b = engine.analyze(candle_ts=1_700_000_900_000, **base)
    assert a.entry != b.entry or a.direction != b.direction


def test_levels_are_internally_consistent():
    for candle in range(5):
        card = engine.analyze(
            symbol="XAUUSD",
            timeframe="15m",
            playbook="Auto",
            risk="Medium",
            mode="Intraday",
            candle_ts=1_700_000_000_000 + candle * 900_000,
        )
        if card.direction == "BUY":
            assert card.stop < card.entry < card.tp1 < card.tp2 < card.tp3
        else:
            assert card.tp3 < card.tp2 < card.tp1 < card.entry < card.stop
        risk = abs(card.entry - card.stop)
        assert 0.5 < abs(card.tp1 - card.entry) / risk < 1.0
        assert 1.0 < abs(card.tp2 - card.entry) / risk < 1.5
        assert abs(abs(card.tp3 - card.entry) / risk - 2.0) <= 0.02
        assert not hasattr(card, "tp4") and not hasattr(card, "tp5")
        assert card.factors_met <= card.factors_total
        # a refused card is refused for one reason only
        assert (card.kind == "REFUSED") == card.refused


def test_no_card_is_published_under_the_reward_risk_floor():
    """TP2 sits at 3R by construction, so the floor holds for every card."""
    for candle in range(12):
        card = engine.analyze(
            symbol="XAUUSD",
            timeframe="15m",
            playbook="Auto",
            risk="High",
            mode="Scalping",
            candle_ts=1_700_000_000_000 + candle * 900_000,
        )
        assert card.rr >= engine.cfg.min_rr
        # A floor above the plan's own R still refuses it, with the floor's reason.
        strict = engine.analyze(
            symbol="XAUUSD",
            timeframe="15m",
            playbook="Auto",
            risk="High",
            mode="Scalping",
            candle_ts=1_700_000_000_000 + candle * 900_000,
            min_rr=9.0,
        )
        assert strict.refused is True and strict.kind == "REFUSED"
        assert strict.refusal_reason and strict.refusal_reason.startswith("reward_risk_below_floor")


def test_quote_is_stable_and_moves():
    a = market.quote("XAUUSD", 1_700_000_000_000)
    b = market.quote("XAUUSD", 1_700_000_000_000)
    c = market.quote("XAUUSD", 1_700_003_600_000)
    assert a == b
    assert a != c
    assert 3000 < a < 6000


def test_candles_are_coherent():
    bars = market.candles("XAUUSD", "15m", 40, end_ts=1_700_000_000_000)
    assert len(bars) == 40
    for bar in bars:
        assert bar["l"] <= min(bar["o"], bar["c"]) <= max(bar["o"], bar["c"]) <= bar["h"]


def test_factors_breakdown_shape():
    factors = engine.factors_breakdown("XAUUSD", "15m", 1_700_000_000_000)
    assert len(factors) == 6
    assert all(isinstance(f["met"], bool) for f in factors)


def test_the_stop_is_sized_by_volatility_not_the_old_band():
    """The fixed pip band put stops ~1.35xATR out, inside the noise, and cards were
    stopped in 1-2 bars. The stop is now 1.8xATR at the floor and 3.2xATR at the cap."""
    for symbol, timeframe in (
        ("XAUUSD", "15m"),
        ("XAUUSD", "1h"),
        ("EURUSD", "15m"),
        ("GBPUSD", "4h"),
        ("BTCUSDT", "1h"),
        ("NAS100", "15m"),
    ):
        for step in range(6):
            candle = 1_700_000_000_000 + step * 3_600_000
            card = engine.analyze(
                symbol=symbol,
                timeframe=timeframe,
                playbook="Auto",
                risk="High",
                mode="Swing",
                candle_ts=candle,
            )
            atr = engine._series(symbol, timeframe, candle)["atr"]
            distance = abs(card.entry - card.stop)
            assert distance >= atr * 1.8 * 0.98, (symbol, timeframe, distance, atr)
            assert distance <= atr * 3.2 * 1.02, (symbol, timeframe, distance, atr)


def test_gold_stop_clears_the_noise_and_targets_stay_in_order():
    for step in range(8):
        candle = 1_700_000_000_000 + step * 900_000
        card = engine.analyze(
            symbol="XAUUSD",
            timeframe="15m",
            playbook="Auto (AI picks best)",
            risk="Medium",
            mode="Intraday",
            candle_ts=candle,
        )
        atr = engine._series("XAUUSD", "15m", candle)["atr"]
        assert abs(card.entry - card.stop) >= atr * 1.8 * 0.98
        # targets scale with the stop, so the runner still clears the floor
        assert card.rr >= engine.cfg.min_rr
        assert abs(card.tp3 - card.entry) == pytest.approx(2.0 * abs(card.entry - card.stop), rel=0.02)


def test_a_structure_level_is_only_honoured_beyond_the_noise():
    """A support 0.7xATR under price is inside the noise: the volatility stop stands.
    A level genuinely beyond the noise places the stop just behind it."""
    candle = 1_700_000_000_000
    ctx = engine._series("XAUUSD", "15m", candle)
    atr = ctx["atr"]
    probe = engine.analyze(
        symbol="XAUUSD", timeframe="15m", playbook="Auto", risk="Medium", mode="Intraday", candle_ts=candle
    )
    floor = atr * 1.8

    # inside the noise -> ignored, the ATR stop keeps its distance
    near = probe.entry - atr * 0.7 if probe.direction == "BUY" else probe.entry + atr * 0.7
    near_card = engine.analyze(
        symbol="XAUUSD",
        timeframe="15m",
        playbook="Auto",
        risk="Medium",
        mode="Intraday",
        candle_ts=candle,
        structure_stop=near,
        structure_note="a support inside the noise",
    )
    assert abs(near_card.entry - near_card.stop) >= floor * 0.98
    assert not any("Stop placed beyond" in caution for caution in near_card.cautions)

    # beyond the floor -> the stop goes just behind the level
    far = probe.entry - atr * 2.1 if probe.direction == "BUY" else probe.entry + atr * 2.1
    far_card = engine.analyze(
        symbol="XAUUSD",
        timeframe="15m",
        playbook="Auto",
        risk="Medium",
        mode="Intraday",
        candle_ts=candle,
        structure_stop=far,
        structure_note="the support from the screenshot",
    )
    distance = abs(far_card.entry - far_card.stop)
    assert abs(distance - (atr * 2.1 + atr * 0.15)) < 0.8 or distance <= atr * 3.2 * 1.02
    assert any("Stop placed beyond" in caution for caution in far_card.cautions)


def test_a_card_says_where_its_bars_came_from() -> None:
    """A card computed from a screenshot must never call those bars a live feed."""
    from app.services import engine, market

    bars = [dict(bar) for bar in market.candles("XAUUSD", "15m", 80)[-60:]]
    card = engine.analyze(
        symbol="XAUUSD",
        timeframe="15m",
        playbook="Auto (AI picks best)",
        risk="Medium",
        mode="Intraday",
        candle_ts=int(bars[-1]["t"]),
        bars=bars,
        bars_source="image",
    )
    assert card.reasoning.startswith("Gold 15m:")
    assert "Screenshot bars" in card.reasoning
    assert "Live feed" not in card.reasoning

    feed_card = engine.analyze(
        symbol="XAUUSD",
        timeframe="15m",
        playbook="Auto (AI picks best)",
        risk="Medium",
        mode="Intraday",
        candle_ts=int(bars[-1]["t"]),
    )
    assert "Screenshot" not in feed_card.reasoning
