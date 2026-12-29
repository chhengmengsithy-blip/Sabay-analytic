"""The analyzer's published signal, end to end through the service.

The bug this locks down: the service used to publish the engine's card even when the
desk's own candidate audit refused it — three such cards were published on 14 Dec and
all three stopped out within 1-2 bars. What the payload may carry now is either a
gated structural setup that also survived the audit, or nothing plus a reason.
"""

from __future__ import annotations

import asyncio
import math

from app.services import chart_read


def _bars(*, drift: float, n: int = 320, start: float = 3700.0, wobble: float = 0.6, breakout: bool = False):
    bars = []
    price = start
    ts = 1_700_000_000_000
    for i in range(n):
        wave = math.sin(i / 3.0) * wobble
        open_ = price
        close = price + drift + wave * 0.15
        high = max(open_, close) + abs(wave) * 0.8 + 0.2
        low = min(open_, close) - abs(wave) * 0.8 - 0.2
        bars.append({"t": ts + i * 900_000, "o": round(open_, 2), "h": round(high, 2),
                     "l": round(low, 2), "c": round(close, 2)})
        price = close
    if breakout:
        last = bars[-1]
        top = max(bar["h"] for bar in bars[-21:-1])
        close = round(top + 1.4, 2)
        last.update({"o": round(close - 1.0, 2), "c": close, "h": round(close + 0.3, 2), "l": round(close - 1.2, 2)})
    return bars


def _prepare(monkeypatch, bars):
    """Point the whole read at one deterministic series and stub the slow parts."""
    monkeypatch.setattr(chart_read, "chart_router", None)

    async def _no_vision(*a, **k):
        return None

    async def _no_agents(*a, **k):
        return None

    monkeypatch.setattr(chart_read, "read_candles", _no_vision)
    monkeypatch.setattr(chart_read.six_agents, "analyze_six", _no_agents)

    def _candles(symbol, timeframe, count, end_ts=None):
        return [dict(bar) for bar in bars[-count:]]

    monkeypatch.setattr(chart_read.market, "candles", _candles)
    monkeypatch.setattr(chart_read.market, "quote", lambda symbol, at=None: bars[-1]["c"])
    monkeypatch.setattr(
        chart_read.usage, "snapshot", lambda *a, **k: type("Usage", (), {"as_dict": lambda self: {}})()
    )
    card = type("Card", (), {"id": "card-1", "kind": "TRADE_NOW", "direction": "BUY"})()
    monkeypatch.setattr(chart_read.plans, "create_card", lambda *a, **k: (card, False, {"x": 1}))
    monkeypatch.setattr(chart_read.plans, "serialize_card", lambda *a, **k: {"id": "card-1", "direction": "BUY"})


def _read():
    class _User:
        id = "u-test"

    return asyncio.run(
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


def test_a_gated_setup_is_published_with_audited_levels(monkeypatch):
    _prepare(monkeypatch, _bars(drift=0.55, breakout=True))
    data = _read()

    signal = data["signal"]
    assert signal is not None, data.get("signal_withheld")
    assert signal["strategy"] == "structural"
    assert signal["direction"] == "BUY"
    assert signal["order_type"] == "MARKET"
    assert signal["stop"] < signal["entry"] < signal["tp1"] < signal["tp2"] < signal["tp3"] < signal["tp4"] < signal["tp5"]
    assert signal["stop_atr"] >= 1.8
    risk = abs(signal["entry"] - signal["stop"])
    assert 0.5 <= abs(signal["tp1"] - signal["entry"]) / risk <= 1.0
    # The audit ran on the published setup and did not object.
    assert data["candidates"] is not None
    assert data["candidates"].get("enforced") is not False
    assert signal["signal_type"] is not None
    assert data["signal_withheld"] is None


def test_a_choppy_series_still_publishes_a_plan_and_names_its_rung(monkeypatch):
    """The analyzer answers every read with a plan; a weak plan says it is weak.

    The old contract was silence: no trend, no higher-timeframe fold or no trigger
    meant no card at all, which is what a trader saw on most screenshots. The card
    still refuses to pretend — it carries the rung and the quality it was built at.
    """
    _prepare(monkeypatch, _bars(drift=0.0, wobble=0.04))
    data = _read()

    signal = data["signal"]
    assert signal is not None
    assert signal["tier"] != "gated"
    assert signal["quality"] == "low"
    assert signal["tier_label"]
    assert signal["reasoning"]
    # The levels are always in order for the side the card was built on.
    if signal["direction"] == "BUY":
        assert signal["stop"] < signal["entry"] < signal["tp1"] < signal["tp2"] < signal["tp3"] < signal["tp4"] < signal["tp5"]
    else:
        assert signal["stop"] > signal["entry"] > signal["tp1"] > signal["tp2"] > signal["tp3"] > signal["tp4"] > signal["tp5"]
    assert signal["rr_tp1"] is not None and 0.5 <= signal["rr_tp1"] <= 1.0
    assert data["signal_withheld"] is None
    stages = {stage["name"]: stage["status"] for stage in data["stages"]}
    assert any(name.startswith("Desk signal") and status == "done" for name, status in stages.items())
    # The level audit still ran on the published plan.
    assert data["candidates"] is not None
    assert data["candidates"].get("enforced") is not False


def test_the_history_backfill_covers_what_the_structural_gate_reads():
    """A screenshot read used to stop at 90 bars: the gate needs 120, the fold 240."""
    from app.services import chart_read, structural

    assert chart_read.MIN_SERIES_BARS >= structural.MIN_BARS
    assert chart_read.MIN_SERIES_BARS >= structural.HTF_FACTOR * 60


def test_the_engine_card_is_kept_as_labelled_context_only(monkeypatch):
    _prepare(monkeypatch, _bars(drift=0.0, wobble=0.04))
    data = _read()
    claims = [row.get("claim", "") for row in data["evidence"]]
    assert any("context only" in claim for claim in claims)


def test_the_analyzer_never_answers_without_a_plan(monkeypatch):
    """Every series shape gets a priced plan; `signal_withheld` is never the answer.

    The ladder exists because the analyzer used to answer a real screenshot with
    nothing. This locks the guarantee at the service boundary: if the read has bars,
    it has levels — the quality of those levels is a separate, labelled field.
    """
    cases = {
        "flat": _bars(drift=0.0, wobble=0.0),
        "chop": _bars(drift=0.0, wobble=0.04),
        "climb": _bars(drift=0.55),
        "breakout": _bars(drift=0.55, breakout=True),
        "slide": _bars(drift=-0.55),
    }
    for name, series in cases.items():
        _prepare(monkeypatch, series)
        data = _read()
        signal = data["signal"]
        assert signal is not None, f"{name}: {data['signal_withheld']}"
        assert data["signal_withheld"] is None, name
        assert signal["quality"] in {"high", "medium", "low"}
        assert signal["tier"]
        assert signal["stop"] != signal["entry"]
        risk = abs(signal["entry"] - signal["stop"])
        assert risk > 0
        assert 0.5 <= abs(signal["tp1"] - signal["entry"]) / risk <= 1.0
        assert 2.5 < abs(signal["tp5"] - signal["entry"]) / risk <= 3.0
        stages = {stage["name"]: stage["status"] for stage in data["stages"]}
        assert any(name_.startswith("Desk signal") and status == "done" for name_, status in stages.items()), name


def test_a_second_provider_series_is_adopted_when_the_first_fails_the_audit(monkeypatch):
    """A screenshot must not be thrown away because one provider misread the candles."""
    from types import SimpleNamespace

    from app.engines.llm.vision import ChartReading, VisionCandles

    bars = _bars(drift=0.2, n=120)
    _prepare(monkeypatch, bars)
    monkeypatch.setattr(chart_read.market, "candles", lambda *a, **k: [dict(b) for b in bars[-120:]])
    monkeypatch.setattr(chart_read.market, "quote", lambda symbol, at=None: 3657.33)
    card = SimpleNamespace(
        id="card-vision",
        kind="PLAN",
        direction="SELL",
        entry=3657.0,
        stop=3675.0,
        tp1=3619.0,
        tp2=3590.0,
        cautions_json="[]",
        read=None,
    )
    monkeypatch.setattr(chart_read.plans, "create_card", lambda *a, **k: (card, False, {"x": 1}))
    monkeypatch.setattr(
        chart_read.plans,
        "serialize_card",
        lambda *a, **k: {
            "id": "card-vision",
            "symbol": "XAUUSD",
            "timeframe": "15m",
            "kind": "PLAN",
            "direction": "SELL",
            "entry": 3657.0,
            "stop": 3675.0,
            "tp1": 3619.0,
            "tp2": 3590.0,
            "rr": 2.0,
            "cautions": [],
            "refused": False,
        },
    )
    bad = VisionCandles(
        reading=ChartReading(symbol="XAUUSD", timeframe="15m", last_price=3657.33, confidence=0.8),
        candles=[{"o": 3560.0, "h": 3562.0, "l": 3558.0, "c": 3560.0}] * 19,
        price_min=3550.0,
        price_max=3740.0,
        provider="cloudflare",
        model="first-vision",
    )
    good_rows = [
        {"o": 3650.0 + i * 0.3, "h": 3653.0 + i * 0.3, "l": 3648.0 + i * 0.3, "c": 3651.0 + i * 0.3}
        for i in range(30)
    ]
    good = VisionCandles(
        reading=ChartReading(symbol="XAUUSD", timeframe="15m", last_price=3657.33, confidence=0.8),
        candles=good_rows,
        price_min=3550.0,
        price_max=3740.0,
        provider="nvidia",
        model="second-vision",
    )

    async def _sequence(*args, **kwargs):
        sequence = getattr(_sequence, "calls", 0)
        _sequence.calls = sequence + 1
        return bad if sequence == 0 else good

    monkeypatch.setattr(chart_read, "read_candles", _sequence)
    chart_read._VISION_CACHE.clear()

    class _User:
        id = "u-vision"

    data = asyncio.run(
        chart_read.run(
            None,
            _User(),
            image_base64="aGVsbG8=",
            image_mime="image/png",
            platform="MT5",
            symbol="XAUUSD",
            timeframe="15m",
            risk="Medium",
            router=object(),
        )
    )
    image = data["image"]
    assert image["series_adopted_from"] == "nvidia"
    assert image["provider"] == "nvidia"
    assert image["candles_read"] == 30
    assert image["quality"]["usable_series"] is True


def test_gold_precision_v17_only_allows_gated_grade_a_or_aligned_trigger() -> None:
    from app.services import chart_read, structural

    base = {"trade_ready": True, "grade": "A", "strength_score": 75}
    assert chart_read.gold_precision_verdict("XAUUSD", structural.TIER_GATED, base)["trade_ready"] is True
    for grade in ("A+", "B", "C"):
        verdict = chart_read.gold_precision_verdict(
            "XAUUSD", structural.TIER_GATED, {**base, "grade": grade}
        )
        assert verdict is not None and verdict["trade_ready"] is False
        assert "grade A" in (verdict["reason"] or "")
    aligned = chart_read.gold_precision_verdict(
        "XAUUSD", structural.TIER_ALIGNED_TRIGGER, {**base, "grade": "B", "strength_score": 65}
    )
    assert aligned is not None and aligned["trade_ready"] is False
    assert "gated grade-A" in (aligned["reason"] or "")
    pullback = chart_read.gold_precision_verdict(
        "XAUUSD", structural.TIER_PULLBACK, {**base, "grade": "A"}
    )
    assert pullback is not None and pullback["trade_ready"] is False
    not_ready = chart_read.gold_precision_verdict(
        "XAUUSD", structural.TIER_GATED, {**base, "trade_ready": False}
    )
    assert not_ready is not None and not_ready["trade_ready"] is False
    assert chart_read.gold_precision_verdict("BTCUSDT", structural.TIER_GATED, base) is None

    breakout_1h = chart_read.gold_precision_verdict(
        "XAUUSD", structural.TIER_GATED, {**base, "trigger": "breakout"}, "1h"
    )
    assert breakout_1h is not None and breakout_1h["trade_ready"] is False
    assert "1h gold breakouts" in (breakout_1h["reason"] or "")
    rejection_1h = chart_read.gold_precision_verdict(
        "XAUUSD", structural.TIER_GATED, {**base, "trigger": "rejection"}, "1h"
    )
    assert rejection_1h is not None and rejection_1h["trade_ready"] is True



def test_gold_precision_v19_live_guard_only_vetoes_opposite_or_rejected_reads() -> None:
    from types import SimpleNamespace

    from app.services import chart_read

    signal = {"direction": "BUY"}

    class _Final:
        def __init__(self, decision: str) -> None:
            self.decision = decision

    def outcome(decision: str, status: str = "APPROVED"):
        return SimpleNamespace(final=_Final(decision), risk=SimpleNamespace(status=status))

    assert chart_read.gold_precision_live_checks(signal, outcome("BUY"), "confirms")["passed"] is True
    assert chart_read.gold_precision_live_checks(signal, outcome("NO_SETUP"), "neutral")["passed"] is True
    assert chart_read.gold_precision_live_checks(signal, None, "unknown")["passed"] is True
    opposite = chart_read.gold_precision_live_checks(signal, outcome("SELL"), "confirms")
    assert opposite["passed"] is False and "opposes" in opposite["reasons"][0]
    rejected = chart_read.gold_precision_live_checks(signal, outcome("BUY", "REJECTED"), "confirms")
    assert rejected["passed"] is False and "risk" in rejected["reasons"][0]
    htf = chart_read.gold_precision_live_checks(signal, outcome("BUY"), "conflicts")
    assert htf["passed"] is False and "higher timeframe" in htf["reasons"][0]
    bad_data = chart_read.gold_precision_live_checks(
        signal, outcome("BUY"), "confirms", data_usable=False
    )
    assert bad_data["passed"] is False and "data quality" in bad_data["reasons"][0]
    bad_audit = chart_read.gold_precision_live_checks(
        signal, outcome("BUY"), "confirms", audit_ok=False
    )
    assert bad_audit["passed"] is False and "level audit" in bad_audit["reasons"][0]
    bad_vision = chart_read.gold_precision_live_checks(
        signal, outcome("BUY"), "confirms", vision_agrees=False
    )
    assert bad_vision["passed"] is False and "vision" in bad_vision["reasons"][0]

def test_gold_precision_v24_blocks_unaligned_or_tight_5m_stops() -> None:
    from app.services import chart_read, structural

    card = {
        "trade_ready": True,
        "grade": "A",
        "strength_score": 78,
        "direction": "SELL",
        "htf_trend": "down",
        "stop_atr": 1.3,
    }
    ok = chart_read.gold_precision_verdict("XAUUSD", structural.TIER_GATED, card, "5m")
    assert ok is not None and ok["trade_ready"] is True

    bad_htf = chart_read.gold_precision_verdict(
        "XAUUSD", structural.TIER_GATED, {**card, "htf_trend": "undecided"}, "5m"
    )
    assert bad_htf is not None and bad_htf["trade_ready"] is False
    assert "15m trend down" in (bad_htf["reason"] or "")

    tight = chart_read.gold_precision_verdict(
        "XAUUSD", structural.TIER_GATED, {**card, "stop_atr": 0.9}, "5m"
    )
    assert tight is not None and tight["trade_ready"] is False
    assert "1.2x ATR" in (tight["reason"] or "")

    # The v24 guard covers every timeframe, not only 5m.
    for tf, htf_name in (("15m", "1h"), ("1h", "4h"), ("4h", "1d")):
        blocked = chart_read.gold_precision_verdict(
            "XAUUSD", structural.TIER_GATED, {**card, "htf_trend": "undecided"}, tf
        )
        assert blocked is not None and blocked["trade_ready"] is False
        assert f"{htf_name} trend down" in (blocked["reason"] or "")


def test_v25_symbol_guard_covers_non_gold_symbols_and_timeframes() -> None:
    from app.services import chart_read

    card = {"direction": "BUY", "htf_trend": "up", "stop_atr": 1.9}
    assert chart_read.symbol_alignment_guard("BTCUSDT", card, "15m")["passed"] is True
    bad = chart_read.symbol_alignment_guard("BTCUSDT", {**card, "htf_trend": "down"}, "15m")
    assert bad["passed"] is False and "1h trend up" in bad["reasons"][0]
    tight = chart_read.symbol_alignment_guard("EURUSD", {**card, "stop_atr": 0.9}, "1h")
    assert tight["passed"] is False and "1.2x ATR" in tight["reasons"][0]


def test_gold_quality_v26_blocks_lower_rungs_and_grades_on_every_timeframe() -> None:
    from app.services import chart_read, structural

    card = {
        "trade_ready": True,
        "grade": "B",
        "strength_score": 65,
        "direction": "SELL",
        "htf_trend": "down",
        "stop_atr": 1.9,
    }
    for tf in ("5m", "15m", "30m", "1h", "4h"):
        verdict = chart_read.gold_precision_verdict("XAUUSD", structural.TIER_GATED, card, tf)
        assert verdict is not None and verdict["trade_ready"] is False
        assert "grade A" in (verdict["reason"] or "")
    gated_a = chart_read.gold_precision_verdict(
        "XAUUSD", structural.TIER_GATED, {**card, "grade": "A", "strength_score": 80}, "1h"
    )
    assert gated_a is not None and gated_a["trade_ready"] is True
