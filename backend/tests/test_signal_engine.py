"""The signal engine's own discipline: freshness, confirmation, checklist, audit.

These tests hold the line the Chart Analyzer already held — a read has to survive
arithmetic and a higher timeframe before it becomes a card. Nothing here calls a
provider or a model: bars are constructed, the clock is pinned, and every verdict
is traceable to a number in the fixture.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.services import analysis, engine_checks, market

DAY = 86_400_000


# --------------------------------------------------------------------- fixtures


def bars(*, count: int = 150, start: datetime | None = None, minutes: int = 15) -> list[dict[str, Any]]:
    """A clean mark-up with a pullback and a bounce — a textbook long."""
    moment = start or datetime(2026, 5, 4, tzinfo=UTC)  # a Monday
    price = 2400.0
    rows: list[dict[str, Any]] = []
    for index in range(count):
        # Mark-up, a shallow retracement, then a bounce: the shape the checklist is
        # meant to let through. Found by sweeping bar shapes, not by loosening the
        # gates — see the tradeable-read test below.
        if index < count - 40:
            drift = 0.9
        elif index < count - 4:
            drift = -0.2
        else:
            drift = 0.6
        nxt = price + drift
        rows.append(
            {
                "t": int((moment + timedelta(minutes=minutes * index)).timestamp() * 1000),
                "o": price,
                "h": max(price, nxt) + 0.25,
                "l": min(price, nxt) - 0.25,
                "c": nxt,
                "v": 0.0,
            }
        )
        price = nxt
    return rows


def flat_bars(*, count: int = 150, start: datetime | None = None) -> list[dict[str, Any]]:
    moment = start or datetime(2026, 5, 4, tzinfo=UTC)
    return [
        {
            "t": int((moment + timedelta(minutes=15 * index)).timestamp() * 1000),
            "o": 2400.0,
            "h": 2401.0,
            "l": 2399.0,
            "c": 2400.0,
            "v": 0.0,
        }
        for index in range(count)
    ]


@pytest.fixture()
def pinned(monkeypatch):
    """Pin the clock and the feed so every read is reproducible."""
    series = bars()
    now = series[-1]["t"] + 16 * 60_000
    monkeypatch.setattr(market, "candles", lambda *a, **k: series)
    monkeypatch.setattr(market, "now_ms", lambda: now)
    monkeypatch.setattr(
        market,
        "symbol_info",
        lambda symbol: type(
            "Info",
            (),
            {"id": symbol, "digits": 2, "label": symbol, "session": "24/5", "base": 2400.0, "pip": 0.1},
        )(),
    )
    return series


# -------------------------------------------------------------------- freshness


def test_a_bar_inside_its_own_timeframe_is_fresh():
    series = bars()
    check = engine_checks.freshness(series, "15m", now=series[-1]["t"] + 15 * 60_000, symbol="XAUUSD")
    assert check["stale"] is False
    assert check["age_minutes"] == 0.0


def test_a_dead_feed_midweek_is_a_veto():
    series = bars()
    # Wednesday close, fifty bars later: the provider is not publishing.
    check = engine_checks.freshness(series, "15m", now=series[-1]["t"] + 50 * 15 * 60_000, symbol="XAUUSD")
    assert check["stale"] is True
    assert check["market_closed"] is False
    assert check["age_bars"] == 49.0


def test_a_closed_session_is_reported_but_not_called_stale():
    series = bars()
    friday_late = series[-1]["t"] + 20 * 15 * 60_000
    saturday = friday_late + ((5 - datetime.fromtimestamp(friday_late / 1000, tz=UTC).weekday()) % 7) * DAY
    check = engine_checks.freshness(series, "15m", now=saturday, symbol="XAUUSD")
    assert check["market_closed"] is True
    assert check["stale"] is False, "a weekend is not a dead feed"
    assert "session is closed" in (check["note"] or "")


def test_crypto_never_gets_the_weekend_excuse(monkeypatch):
    series = bars()
    saturday = series[-1]["t"] + 2 * DAY
    monkeypatch.setattr(
        market,
        "symbol_info",
        lambda symbol: type("Info", (), {"id": symbol, "session": "24/7", "digits": 2, "base": 1.0})(),
    )
    check = engine_checks.freshness(series, "15m", now=saturday, symbol="BTCUSDT")
    assert check["market_closed"] is False
    assert check["stale"] is True


# -------------------------------------------------------------------- the audit


def test_the_audit_catches_a_stop_on_the_winning_side():
    audit = engine_checks.audit_levels(
        direction="BUY", entry=2400.0, stop=2410.0, tp1=2440.0, tp2=2460.0, price=2400.0, atr=8.0
    )
    assert audit["ok"] is False
    assert "stop is on the losing side" in audit["failed"]


def test_the_audit_catches_targets_in_the_wrong_order():
    audit = engine_checks.audit_levels(
        direction="SELL", entry=2400.0, stop=2410.0, tp1=2370.0, tp2=2380.0, price=2400.0, atr=8.0
    )
    assert audit["ok"] is False
    assert "targets are on the winning side" in audit["failed"]


def test_the_audit_enforces_the_reward_risk_floor():
    audit = engine_checks.audit_levels(
        direction="BUY", entry=2400.0, stop=2390.0, tp1=2405.0, tp2=2410.0, tp3=2420.0, price=2400.0, atr=8.0
    )
    assert audit["ok"] is False
    assert "three-target R-band ladder" in audit["failed"]
    assert audit["rr_tp1"] == 0.5


def test_the_audit_allows_a_limit_up_to_the_max_reach():
    audit = engine_checks.audit_levels(
        direction="BUY", entry=2390.4, stop=2380.0, tp1=2399.76, tp2=2403.92, tp3=2411.2,
        price=2400.0, atr=8.0,
    )
    assert audit["ok"] is True, audit["failed"]


def test_the_audit_refuses_an_entry_the_market_never_reaches():
    audit = engine_checks.audit_levels(
        direction="BUY", entry=2380.0, stop=2360.0, tp1=2412.0, tp2=2426.0, tp3=2440.0, price=2400.0, atr=8.0
    )
    assert audit["ok"] is False
    assert "entry is reachable" in audit["failed"]


def test_a_sane_long_passes_every_check():
    audit = engine_checks.audit_levels(
        direction="BUY", entry=2400.0, stop=2388.0, tp1=2410.0, tp2=2416.0, tp3=2424.0, price=2400.5, atr=8.0
    )
    assert audit["ok"] is True
    assert audit["failed"] == []
    assert audit["rr_tp1"] == round(10 / 12, 2)


# ----------------------------------------------------------------- the checklist


def _inputs(**overrides):
    base = {
        "direction": "BUY",
        "close": 2400.0,
        "ema20": 2395.0,
        "ema50": 2385.0,
        "rsi": 61.0,
        "hist": 0.42,
        "ict": {
            "bos": "bullish BOS",
            "choch": "higher highs and higher lows",
            "zone": "discount",
            "fvgs": [],
            "order_block": None,
        },
        "htf": {
            "available": True,
            "timeframe": "1h",
            "bias": "BULLISH",
            "decision": "BUY",
            "levels": {"resistance": 2460.0, "support": 2350.0},
        },
        "atr_pct": 0.0012,
    }
    base.update(overrides)
    return base


def _checklist(**overrides):
    return engine_checks.confluence(**_inputs(**overrides))


def test_an_aligned_read_meets_every_condition():
    check = _checklist()
    assert check["passed"] is True
    assert check["met"] == check["total"] == 8


def test_missing_conditions_are_named_not_averaged():
    # Six of eight still passes; the floor bites at five, and the refusal has to
    # say which conditions are missing rather than "score too low".
    thin = _checklist(
        rsi=74.0,
        ict={**_inputs()["ict"], "zone": "premium", "bos": "bearish BOS", "choch": "lower highs and lower lows"},
    )
    assert thin["met"] == 5
    assert thin["passed"] is False
    assert set(thin["failed"]) == {"Momentum", "Structure", "Location"}


def test_an_unreadable_higher_timeframe_is_excluded_not_failed():
    check = _checklist(htf={"available": False, "timeframe": "1h", "bias": "NEUTRAL", "decision": "NEUTRAL"})
    assert check["total"] == 7, "a check that does not apply is counted out of the total"
    assert "Higher timeframe" not in check["failed"]
    assert check["met"] == 7


def test_a_conflicting_higher_timeframe_fails_the_check():
    check = _checklist(htf={"available": True, "timeframe": "1h", "bias": "BEARISH", "decision": "SELL"})
    assert "Higher timeframe" in check["failed"]


# ------------------------------------------------------------------- zone entry


def test_a_bullish_imbalance_below_price_becomes_a_limit_entry():
    ict = {
        "fvgs": [{"kind": "bullish FVG", "top": 2394.0, "bottom": 2392.0, "index": 10}],
        "order_block": None,
    }
    plan = engine_checks.zone_entry(direction="BUY", close=2400.0, atr=8.0, ict=ict, digits=2)
    assert plan["order_type"] == "LIMIT"
    assert plan["entry"] == 2394.0
    assert plan["zone"]["kind"] == "FVG"


def test_an_imbalance_out_of_reach_is_not_chased():
    ict = {
        "fvgs": [{"kind": "bullish FVG", "top": 2300.0, "bottom": 2290.0, "index": 10}],
        "order_block": None,
    }
    plan = engine_checks.zone_entry(direction="BUY", close=2400.0, atr=8.0, ict=ict, digits=2)
    assert plan["order_type"] == "MARKET"
    assert plan["entry"] == 2400.0
    assert plan["zone"] is None


def test_a_bearish_zone_above_price_is_used_for_a_short():
    ict = {
        "fvgs": [{"kind": "bearish FVG", "top": 2406.0, "bottom": 2403.0, "index": 10}],
        "order_block": None,
    }
    plan = engine_checks.zone_entry(direction="SELL", close=2400.0, atr=8.0, ict=ict, digits=2)
    assert plan["order_type"] == "LIMIT"
    assert plan["entry"] == 2403.0


# ------------------------------------------------------------------- confidence


def test_confidence_is_earned_from_the_checks_not_the_vote_sum():
    full = _checklist()
    thin = _checklist(rsi=74.0, ict={**_inputs()["ict"], "zone": "premium"})
    strong = engine_checks.confidence(total=3.0, confluence_block=full, htf_state="confirms", conflicts=0)
    weak = engine_checks.confidence(total=3.0, confluence_block=thin, htf_state="conflicts", conflicts=3)
    assert strong > weak
    assert 20 <= weak <= strong <= 96


# ------------------------------------------------------------ the read itself


def test_the_read_carries_the_new_blocks_and_a_version(pinned):
    read = analysis.analyze("XAUUSD", "15m", "Medium")
    assert read["available"] is True
    assert read["sources"]["engine"] == "sabay-reasoning/2.0"
    assert set(read["confluence"]) >= {"met", "total", "required", "passed", "checks", "failed"}
    assert "agreement" in read["htf"]
    assert "freshness" in read and read["freshness"]["stale"] is False
    assert "audit" in read


def test_the_read_is_reproducible_on_the_same_bars(pinned):
    first = analysis.analyze("XAUUSD", "15m", "Medium")
    second = analysis.analyze("XAUUSD", "15m", "Medium")
    assert first["decision"] == second["decision"]
    assert first["confluence"] == second["confluence"]
    assert first["main_reasons"] == second["main_reasons"]


def test_a_stale_feed_is_published_at_low_quality_by_name(monkeypatch, pinned):
    """A dead provider no longer blanks the card: it downgrades and says why.

    Every surface answers with a plan, so a stale series is published as a low
    quality plan with the age named in the conflicts rather than withheld.
    """
    series = bars()
    # Two days later: same bars, dead provider.
    monkeypatch.setattr(market, "now_ms", lambda: series[-1]["t"] + 2 * DAY)
    read = analysis.analyze("XAUUSD", "15m", "Medium")
    assert read["decision"]["direction"] in {"BUY", "SELL"}
    assert read["decision"]["quality"] == "low"
    assert read["freshness"]["stale"] is True
    assert any("bars old" in conflict for conflict in read["conflicts"])


def test_a_stale_read_still_carries_audited_levels(monkeypatch, pinned):
    series = bars()
    monkeypatch.setattr(market, "now_ms", lambda: series[-1]["t"] + 2 * DAY)
    read = analysis.analyze("XAUUSD", "15m", "Medium")
    decision = read["decision"]
    # The level audit ran on real levels, not on a blank card.
    assert read["audit"]["ok"] is True, read["audit"]["failed"]
    risk = abs(decision["entry"] - decision["stop"])
    assert risk > 0
    assert 0.5 < abs(decision["tp1"] - decision["entry"]) / risk < 1.0
    assert 1.0 < abs(decision["tp2"] - decision["entry"]) / risk < 1.5
    assert abs(abs(decision["tp3"] - decision["entry"]) / risk - 2.0) <= 0.02
    assert decision["order_type"] in {"MARKET", "LIMIT"}


def _trending_bars(n: int = 320, drift: float = 0.55, start: float = 3700.0, wobble: float = 0.6):
    """A series with a real trend and a closing breakout, so the gate has something
    to publish. The pinned fixture is deliberately choppy, and a choppy market must
    produce no trade rather than a coin flip."""
    import math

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
    last = bars[-1]
    top = max(bar["h"] for bar in bars[-21:-1])
    close = round(top + 1.4, 2)
    last.update({"o": round(close - 1.0, 2), "c": close, "h": round(close + 0.3, 2), "l": round(close - 1.2, 2)})
    return bars


def test_a_tradeable_read_passes_its_own_geometry(monkeypatch):
    bars = _trending_bars()
    monkeypatch.setattr(market, "candles", lambda *a, **k: [dict(b) for b in bars])
    monkeypatch.setattr(market, "now_ms", lambda: bars[-1]["t"] + 15 * 60_000)
    read = analysis.analyze("XAUUSD", "15m", "Medium")
    assert read["decision"]["direction"] in {"BUY", "SELL"}, read["main_reasons"]
    decision = read["decision"]
    assert read["audit"]["ok"] is True
    assert decision["stop"] < decision["entry"] < decision["tp1"] < decision["tp2"]
    assert decision["rr"] >= 1.5
    assert decision["order_type"] in {"MARKET", "LIMIT"}
    assert decision["entry_zone"] is None or decision["order_type"] == "LIMIT"


def test_the_read_exposes_the_setup_behind_the_decision(monkeypatch):
    """The terminal's "why this trade" strip reads this block: the trigger that
    fired, the higher timeframe that agreed, and the stop in ATR terms."""
    bars = _trending_bars()
    monkeypatch.setattr(market, "candles", lambda *a, **k: [dict(b) for b in bars])
    monkeypatch.setattr(market, "now_ms", lambda: bars[-1]["t"] + 15 * 60_000)
    read = analysis.analyze("XAUUSD", "15m", "Medium")
    setup = read["setup"]
    assert setup["available"] is True
    assert setup["trigger"] in {"breakout", "rejection"}
    assert setup["trigger_note"]
    assert setup["htf_trend"] in {"up", "down"}
    assert setup["stop_atr"] >= 1.8
    assert setup["kind"] == "TRADE_NOW"


def test_a_choppy_read_publishes_a_plan_and_names_its_rung(monkeypatch):
    flat = flat_bars()
    monkeypatch.setattr(market, "candles", lambda *a, **k: [dict(b) for b in flat])
    monkeypatch.setattr(market, "now_ms", lambda: flat[-1]["t"] + 15 * 60_000)
    read = analysis.analyze("XAUUSD", "15m", "Medium")
    assert read["decision"]["direction"] in {"BUY", "SELL"}
    # A flat chart still gets a plan, from the weakest rung, and says so.
    assert read["decision"]["tier"] != "gated"
    assert read["decision"]["quality"] in {"medium", "low"}
    setup = read["setup"]
    assert setup["available"] is True
    assert setup["tier_label"]
    risk = abs(read["decision"]["entry"] - read["decision"]["stop"])
    assert risk > 0


def test_confidence_stays_inside_its_bounds_on_flat_bars(monkeypatch, pinned):
    flat = flat_bars()
    monkeypatch.setattr(market, "candles", lambda *a, **k: flat)
    monkeypatch.setattr(market, "now_ms", lambda: flat[-1]["t"] + 15 * 60_000)
    read = analysis.analyze("XAUUSD", "15m", "Medium")
    assert 20 <= read["decision"]["confidence"] <= 96


def test_the_desk_refusal_is_named_no_setup_not_no_trade(monkeypatch):
    """The trader is told there is no *setup*, never that there is no "trade".

    "NO TRADE" reads as an instruction from a system that places orders. This desk
    places none: a refusal says the chart has no setup, and the legacy spelling is
    still accepted on the way in so stored reads keep working.
    """
    flat = flat_bars()
    monkeypatch.setattr(market, "candles", lambda *a, **k: [dict(b) for b in flat])
    monkeypatch.setattr(market, "now_ms", lambda: flat[-1]["t"] + 15 * 60_000)
    read = analysis.analyze("XAUUSD", "15m", "Medium")

    # The read publishes a plan; the refusal vocabulary is what the *value* is called
    # wherever a surface has nothing (a dead series with no price at all).
    assert read["decision"]["direction"] in {"BUY", "SELL"}
    assert analysis.NO_SETUP == "NO_SETUP"
    assert analysis.is_refused("NO_SETUP") is True
    assert analysis.is_refused("NO_TRADE") is True  # legacy spelling still refuses
    assert analysis.is_refused("NO TRADE") is True  # legacy display spelling
    assert analysis.is_refused("BUY") is False
    assert analysis.is_refused(None) is False
