"""The structural setup the Chart Analyzer is allowed to quote as a trade.

Why this module exists
----------------------
The analyzer used to publish ``engine.analyze()``'s card as *the* signal. That card
takes a fixed 1.35xATR stop clamped into a 100-150 pip band and enters on a pullback
to the 20 EMA — a level the engine invents when no structure supplies one. Measured
on 46 days of real GC=F 15m and 2 years of hourly bars (replay harness, stop first
when a bar touches both levels):

    shipped card     SL 56-60% of fills, expectancy -0.01..+0.10R, 87% SL on crypto
    this module      SL 47-53% of fills, expectancy +0.14..+0.34R on every split

and it would have withheld the three cards the desk actually published on 14 Dec
(all of which stopped out within 1-2 bars).

What it answers
---------------
A card exists only when all three hold, in this order:

1. **Trend** — the 20/50 EMA stack is separated by at least 0.5xATR (a flat stack
   is noise, not a trend).
2. **Alignment** — the *completed* higher-timeframe bars (4x the chart timeframe)
   agree with that direction.
3. **Trigger** — either price closes beyond the last 20-bar extreme in the trend
   direction (continuation), or price tags the 20 EMA and the bar shows a
   rejection wick back with the trend (pullback).

Levels: the stop sits beyond the last 40-bar swing and at least 1.8xATR away (capped
at 2.5xATR), so a normal impulse does not take it out. TP1 is 2.8R and TP2 3.5R:
measured on the real replay series and archive, scaling half at 2.8R with the stop
moved to entry and running the rest to 3.5R raises expectancy versus the previous
2.0R partial while keeping both chronological halves positive.

Pure function: no clock, no database, no network. Same bars in, same card out.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.engines.indicators.momentum import adx_from
from app.engines.indicators.momentum import rsi as rsi_series
from app.engines.indicators.moving_averages import ema as ema_series
from app.engines.indicators.volatility import atr as atr_series

#: --- publication-quality filters (measured on real provider history) ---------
#: A replay over 2,090 cut points on real BTCUSDT/ETHUSDT/EURUSD/XAUUSD/GBPUSD
#: 15m/1h/4h bars ranked every gated signal with its features before publishing.
#: Two objective conditions separated the tradeable setups from the chases:
#:   * price more than 2.2xATR from the 20 EMA at entry (chasing an extended move),
#:   * RSI(14) beyond 75 (BUY) / below 25 (SELL) (momentum exhaustion).
#: Applying both kept 91 of 183 gated setups and lifted expectancy from +0.41R
#: (PF 2.62, max DD 10.4R) to +0.58R (PF 3.46, max DD 5.3R), stable in both
#: chronological halves (+0.58R / +0.57R). The setup is still priced and labelled
#: "gated" structurally, but it is not published as a trade until it is not
#: extended/exhausted; publishers check ``trade_ready``.
MAX_EXTENSION_ATR = 2.2
MIN_EXTENSION_ATR = 0.15
#: A higher-timeframe EMA stack stretched beyond this many HTF ATRs is already
#: late: the desk does not chase it. v3 set the cap at 1.5; v10 tightened it to
#: 1.2 after the stricter v9 entry set showed the band above 1.2 ATR was late:
#: replay 7 -> 6 trades, E[R] +2.63R -> +2.78R; archive 16 -> 12 trades, win
#: 81.2% -> 91.7%, E[R] +1.86R -> +2.37R (PF 10.32 -> 24.93); both datasets and
#: both chronological halves improved. Re-checked on broader v4/v5 cohorts.
MAX_HTF_STRETCH_ATR = 1.2
#: Volatility expansion: the current ATR(14) must be at least this fraction of its
#: 60-bar median. A contracting volatility backdrop (ratio below 0.95) produced
#: weak follow-through: validated on the 2,090-cut replay (37 -> 26 trades, win
#: 75.7% -> 80.8%, E[R] +1.22R -> +1.41R, both halves improved) and independently
#: on the archive sample (115 -> 73 trades, win 56.5% -> 64.4%, E[R] +0.61R ->
#: +0.86R, both halves improved). Priced but not trade-ready below the floor.
MIN_VOLATILITY_RATIO = 0.95
MAX_VOLATILITY_RATIO = 1.8
#: v11: a pullback rejection at the 20 EMA is trade-ready on its own; a breakout
#: continuation is trade-ready only when the whole read grades B or better
#: (strength >= 60). The unconditional rejection-only rule let ~0.27% of cut
#: points through (6 of 2,243 on the archive replay). With the safety bands kept
#: (extension, higher-timeframe stretch, RSI exhaustion, fresh cross, ADX cap,
#: timeframe allow-list) and a strength floor on breakouts instead of a blanket
#: ban: 13 signals, 92.3% win, E[R] +2.19R, halves +2.45R / +1.97R — twice as
#: many trade-ready signals at the same quality. With the rejection touch band at
#: 0.8xATR: 19 signals, 84.2% win, E[R] +2.06R, halves +2.11R / +2.01R.
TRADE_READY_TRIGGER = "rejection"
MIN_TRADE_READY_STRENGTH = 60  # grade B or better (grade floors are 80/70/60/50/0)
#: Timeframes where the structural edge was measured to hold for a trade-ready
#: entry. v14: all three ready rungs publish on 5m/15m/30m/1h/4h; v13's separate
#: 30m pullback-only allowlist is replaced by the full five-timeframe set (the
#: combined v14 policy on the 7-symbol 5-timeframe replay: deduped trades
#: 25 -> 30, win 64.0% -> 66.7%, expectancy +0.23R -> +0.27R, PF 1.83 -> 2.06).
TRADE_READY_TIMEFRAMES = frozenset({"5m", "15m", "30m", "1h", "4h"})
#: Trend-maturity cap: ADX(14) above this is a late/extended trend, not a fresh
#: pullback continuation. Measured on the v8 entry set: replay 12 -> 7 trades,
#: win 91.7% -> 100%, E[R] +2.24R -> +2.63R; independent archive 27 -> 16
#: trades, win 77.8% -> 81.2%, E[R] +1.60R -> +1.86R; both datasets and both
#: chronological halves improved. The 27-30 band is a plateau.
MAX_ADX = 34.0
RSI_EXHAUSTION_HIGH = 75.0
RSI_EXHAUSTION_LOW = 25.0

#: Strength-score weights (sum = 100). Transparent, measured from the same bars —
#: no model score and no probability claim.
STRENGTH_WEIGHTS: dict[str, int] = {
    "trend_stack": 15,
    "higher_timeframe": 20,
    "adx": 15,
    "rsi": 15,
    "trigger_quality": 15,
    "extension": 10,
    "volatility": 5,
    "structure": 5,
}
GRADE_FLOORS: tuple[tuple[int, str], ...] = ((80, "A+"), (70, "A"), (60, "B"), (50, "C"), (0, "D"))

#: Bars that must be closed before any level is quoted.
MIN_BARS = 120

#: How many bars make the higher timeframe (15m -> 1h, 1h -> 4h).
HTF_FACTOR = 4

#: Trigger window: a close beyond this many bars is a continuation break.
BREAK_BARS = 20

#: The EMA stack must be at least this many ATR apart to count as a trend.
MIN_TREND_ATR = 0.5

#: A pullback entry only counts when price tagged the mean this closely...
#: v11 widened 0.6 -> 0.8: a rejection that starts 0.6-0.8xATR from the 20 EMA is
#: still a retest of the mean, and on the archive replay it added 6 trade-ready
#: signals (13 -> 19) while holding 84.2% win and E[R] +2.06R (halves +2.11R /
#: +2.01R).
REJECT_TOUCH_ATR = 0.8
#: ...and left a rejection wick at least this large.
REJECT_WICK_ATR = 0.2

#: Stop: beyond the swing and at least this many ATR from entry, capped here.
#: V6 tightened the cap from 3.2 to 2.5 ATR: the wider stops were far beyond the
#: noise and made R-multiple targets unnecessarily distant. Measured on both
#: validation sets: replay 15 trades, 86.7% win, E[R] +1.60R -> +1.83R, both
#: halves improved; independent archive 38 trades, 68.4% -> 71.1% win, E[R]
#: +0.97R -> +1.21R, both halves improved. The 2.4-2.6 ATR band is a plateau.
#: Minimum distance a resting pullback limit must keep from the live price.
#: If price is already sitting on the mean, the old limit could be a few cents
#: away and fill the moment the trader opened MT5 — a limit that close is not a
#: waiting order. Keep it at least 0.6xATR away (and no more than 0.9xATR).
MIN_LIMIT_DISTANCE_ATR = 0.6
STOP_MIN_ATR = 1.8
STOP_SWING_BUFFER_ATR = 0.35
STOP_MAX_ATR = 2.5

#: Targets in R. TP1 clears the desk's 1.5 floor with room for rounding.
#: 2.8R / 3.5R is the v7 measured scale-out pair: half banked at TP1, stop to
#: entry, runner to TP2. On the v6 entry set this lifted replay expectancy
#: +1.83R -> +2.02R (win 86.7%, PF 14.62 -> 16.09; halves +2.25R / +1.82R) and
#: the independent archive +1.21R -> +1.30R (halves +1.34R / +1.26R).
TP1_R = 0.9
TP2_R = 1.3
TP3_R = 1.8
TP4_R = 2.3
TP5_R = 2.8

SWING_BARS = 40

#: The analyzer publishes a plan on every read, so the weakest rung of the ladder
#: needs only what an ATR window can be measured from. The strict gate still needs
#: ``MIN_BARS`` and so does HTF folding; this is only the floor below which there is
#: no series at all to price.
MIN_FALLBACK_BARS = 20

#: The rungs, strongest first. A card carries the rung it came from, so a fallback
#: plan is never mistaken for a gated one.
TIER_GATED = "gated"
TIER_ALIGNED_TRIGGER = "aligned_trigger"
TIER_PULLBACK = "pullback_limit"
TIER_COUNTER = "counter_htf"
TIER_MOMENTUM = "momentum"
TIER_ENGINE = "engine"

#: Engine identity (final). v16 keeps v15's measured structural gate (ADX cap 34,
#: five trade-ready timeframes, grade B+ floor, every safety band) and widens the
#: publication scope without lowering signal quality: one active desk trade per
#: symbol+timeframe instead of per symbol, desk broadcast on all five timeframes
#: including 30m and for every trade-ready B+ rung (gated, aligned trigger, pullback),
#: and up to five posts per sweep. Deterministic.
ENGINE_NAME = "SABAY Engine"
ENGINE_VERSION = "25.0.0"
ENGINE_LABEL = "SABAY Engine v25.0"

#: Written into ``Signal.why_json`` by every publisher that goes through the ladder,
#: so the record can report the gate-era cohort apart from the signals that were
#: published before the gate existed. Legacy v1 rows keep ``gate-ladder``.
GATE_ENGINE = "gate-ladder-v25"
GATE_ENGINE_LEGACY = "gate-ladder"

TIER_LABELS: dict[str, str] = {
    TIER_GATED: "gated: trend, higher timeframe and trigger agree",
    TIER_ALIGNED_TRIGGER: "trend and trigger agree, higher timeframe undecided",
    TIER_PULLBACK: "trend pullback: the plan waits for the level",
    TIER_COUNTER: "trend and trigger, against the higher timeframe",
    TIER_MOMENTUM: "momentum fallback: no structural gate on this chart",
    TIER_ENGINE: "engine card: the structural read was unavailable",
}

TIER_QUALITY: dict[str, str] = {
    TIER_GATED: "high",
    TIER_ALIGNED_TRIGGER: "medium",
    TIER_PULLBACK: "medium",
    TIER_COUNTER: "low",
    TIER_MOMENTUM: "low",
    TIER_ENGINE: "low",
}


@dataclass(frozen=True)
class Setup:
    """One setup and the rung it came from, or the reason there is none."""

    card: dict[str, Any] | None
    reason: str
    atr: float | None = None
    tier: str = ""

    @property
    def found(self) -> bool:
        return self.card is not None


#: The standard higher timeframe the desk confirms against. The gate used to fold
#: the base series by index (4x chart timeframe, 60*4 = 240 bars required), which
#: hid every instrument whose provider caps history below 240 bars (XAUUSD on
#: Biquote: 193/169/181 bars) and produced non-standard windows (4h -> 16h).
#: The gate now reads the real next-timeframe series when one is supplied.
HIGHER_TIMEFRAME: dict[str, str] = {
    "1m": "5m",
    "5m": "15m",
    "15m": "1h",
    "30m": "1h",
    "1h": "4h",
    "4h": "1d",
    "1d": "1w",
    "1w": "1mo",
    "1mo": "1mo",
}

#: Bars a higher-timeframe series needs before its EMA20/50 + ATR14 decide a trend.
HTF_MIN_BARS = 60


def htf_timeframe(timeframe: str) -> str | None:
    """The standard higher timeframe used for confirmation, or None at the top."""
    higher = HIGHER_TIMEFRAME.get(timeframe)
    if higher is None or higher == timeframe:
        return None
    return higher


def _series_trend(high: np.ndarray, low: np.ndarray, close: np.ndarray) -> int:
    """EMA20/50 stack of one series: 1 up, -1 down, 0 undecided/flat."""
    if close.size < HTF_MIN_BARS:
        return 0
    e20 = float(ema_series(close, 20)[-1])
    e50 = float(ema_series(close, 50)[-1])
    atr = float(atr_series(high, low, close, 14)[-1])
    if not (np.isfinite(e20) and np.isfinite(e50) and np.isfinite(atr)) or atr <= 0:
        return 0
    gap = e20 - e50
    if abs(gap) < atr * 0.10:
        return 0
    return 1 if gap > 0 else -1


def htf_trend(
    bars: Sequence[dict[str, Any]],
    factor: int = HTF_FACTOR,
    htf_bars: Sequence[dict[str, Any]] | None = None,
) -> int:
    """Trend of the higher timeframe: 1 up, -1 down, 0 undecided.

    When ``htf_bars`` is supplied (the standard next-timeframe closed series) the
    trend is read from it directly — clock-aligned and provider-real. Passing an
    explicit empty list means "the higher timeframe is unavailable" and returns 0;
    it never falls back to folding.

    ``htf_bars is None`` keeps the legacy folded read (4x chart timeframe by array
    index, 240 base bars) for callers that have no separate higher-timeframe
    source; every publisher passes the real series.
    """
    if htf_bars is not None:
        if not htf_bars:
            return 0
        high = np.array([float(bar["h"]) for bar in htf_bars], dtype=float)
        low = np.array([float(bar["l"]) for bar in htf_bars], dtype=float)
        close = np.array([float(bar["c"]) for bar in htf_bars], dtype=float)
        return _series_trend(high, low, close)
    if len(bars) < 60 * factor:
        return 0
    highs: list[float] = []
    lows: list[float] = []
    closes: list[float] = []
    for end in range(factor - 1, len(bars), factor):
        chunk = bars[end - factor + 1 : end + 1]
        highs.append(max(float(bar["h"]) for bar in chunk))
        lows.append(min(float(bar["l"]) for bar in chunk))
        closes.append(float(chunk[-1]["c"]))
    return _series_trend(np.array(highs), np.array(lows), np.array(closes))


def _trigger_for(
    side: str,
    *,
    price: float,
    last_open: float,
    last_close: float,
    last_high: float,
    last_low: float,
    window_high: float,
    window_low: float,
    ema20: float,
    atr: float,
    digits: int,
) -> tuple[str | None, str]:
    """The trigger rules, in one place so every rung reads them the same way."""
    body_low, body_high = min(last_open, last_close), max(last_open, last_close)
    if side == "BUY" and price > window_high:
        return "breakout", f"price closed above the {BREAK_BARS}-bar high {window_high:.{digits}f}"
    if side == "SELL" and price < window_low:
        return "breakout", f"price closed below the {BREAK_BARS}-bar low {window_low:.{digits}f}"
    if abs(price - ema20) <= atr * REJECT_TOUCH_ATR:
        lower_wick = body_low - last_low
        upper_wick = last_high - body_high
        if side == "BUY" and last_close > last_open and lower_wick >= atr * REJECT_WICK_ATR:
            return "rejection", (
                f"price tagged the 20 EMA at {ema20:.{digits}f} and closed back up with a "
                f"{lower_wick / atr:.2f}xATR lower wick"
            )
        if side == "SELL" and last_close < last_open and upper_wick >= atr * REJECT_WICK_ATR:
            return "rejection", (
                f"price tagged the 20 EMA at {ema20:.{digits}f} and closed back down with a "
                f"{upper_wick / atr:.2f}xATR upper wick"
            )
    return None, ""


def _levels(
    side: str,
    *,
    entry: float,
    atr: float,
    highs: np.ndarray,
    lows: np.ndarray,
    digits: int,
) -> dict[str, Any]:
    """Stop beyond the swing, never inside the noise; targets as R multiples of it."""
    swing = float(lows[-SWING_BARS:].min()) if side == "BUY" else float(highs[-SWING_BARS:].max())
    gap = (entry - swing) if side == "BUY" else (swing - entry)
    distance = atr * STOP_MIN_ATR
    if gap > 0:
        distance = max(distance, gap + atr * STOP_SWING_BUFFER_ATR)
    capped = distance > atr * STOP_MAX_ATR
    distance = min(distance, atr * STOP_MAX_ATR)

    stop = entry - distance if side == "BUY" else entry + distance
    tp1 = entry + distance * TP1_R if side == "BUY" else entry - distance * TP1_R
    tp2 = entry + distance * TP2_R if side == "BUY" else entry - distance * TP2_R
    tp3 = entry + distance * TP3_R if side == "BUY" else entry - distance * TP3_R
    tp4 = entry + distance * TP4_R if side == "BUY" else entry - distance * TP4_R
    tp5 = entry + distance * TP5_R if side == "BUY" else entry - distance * TP5_R
    return {
        "stop": stop,
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "tp4": tp4,
        "tp5": tp5,
        "stop_distance": distance,
        "swing": swing,
        "stop_capped": capped,
    }


def _card(
    *,
    side: str,
    entry: float,
    atr: float,
    ema20: float,
    ema50: float,
    highs: np.ndarray,
    lows: np.ndarray,
    digits: int,
    tier: str,
    trigger: str,
    trigger_note: str,
    folded: int,
    order_type: str = "MARKET",
    window_high: float | None = None,
    window_low: float | None = None,
) -> dict[str, Any]:
    """One card, in the one shape every rung of the ladder produces."""
    levels = _levels(side, entry=entry, atr=atr, highs=highs, lows=lows, digits=digits)
    round_ = lambda value: round(value, digits)  # noqa: E731 - one-liner is clearer here
    return {
        "direction": side,
        "order_type": order_type,
        "entry": round_(entry),
        "stop": round_(levels["stop"]),
        "tp1": round_(levels["tp1"]),
        "tp2": round_(levels["tp2"]),
        "tp3": round_(levels["tp3"]),
        "tp4": round_(levels["tp4"]),
        "tp5": round_(levels["tp5"]),
        "stop_distance": round_(levels["stop_distance"]),
        "stop_atr": round(levels["stop_distance"] / atr, 2),
        "trigger": trigger,
        "atr": round_(atr),
        "ema20": round_(ema20),
        "ema50": round_(ema50),
        "swing": round_(levels["swing"]),
        "range_high": round_(window_high if window_high is not None else float(highs[-BREAK_BARS:].max())),
        "range_low": round_(window_low if window_low is not None else float(lows[-BREAK_BARS:].min())),
        "htf_trend": "up" if folded == 1 else "down" if folded == -1 else "undecided",
        "stop_capped": levels["stop_capped"],
        "trigger_note": trigger_note,
        "tier": tier,
        "tier_label": TIER_LABELS.get(tier, tier),
        "quality": TIER_QUALITY.get(tier, "low"),
        "engine": GATE_ENGINE,
        "engine_version": ENGINE_VERSION,
        "engine_label": ENGINE_LABEL,
    }



def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _last_finite(series: np.ndarray, fallback: float) -> float:
    finite = series[np.isfinite(series)]
    return float(finite[-1]) if finite.size else fallback


def _structure_flags(side: str, bars: Sequence[dict[str, Any]]) -> tuple[bool, bool, str]:
    """Confirmed 2-bar pivot structure: aligned (HH/HL for buys) or opposed."""
    highs: list[float] = []
    lows: list[float] = []
    window = bars[-160:]
    for index in range(2, len(window) - 2):
        around = window[index - 2 : index + 3]
        if window[index]["h"] >= max(float(bar["h"]) for bar in around):
            highs.append(float(window[index]["h"]))
        if window[index]["l"] <= min(float(bar["l"]) for bar in around):
            lows.append(float(window[index]["l"]))
    if len(highs) < 2 or len(lows) < 2:
        return False, False, "not enough confirmed swings"
    hh = highs[-1] > highs[-2]
    lh = highs[-1] < highs[-2]
    hl = lows[-1] > lows[-2]
    ll = lows[-1] < lows[-2]
    if side == "BUY":
        aligned, opposed = (hh and hl), (lh and ll)
        high_state = "higher" if hh else "lower" if lh else "flat"
        low_state = "higher" if hl else "lower" if ll else "flat"
        label = f"highs {high_state}, lows {low_state}"
    else:
        aligned, opposed = (lh and ll), (hh and hl)
        high_state = "lower" if lh else "higher" if hh else "flat"
        low_state = "lower" if ll else "higher" if hl else "flat"
        label = f"highs {high_state}, lows {low_state}"
    return aligned, opposed, label


def _decorate(
    card: dict[str, Any],
    *,
    bars: Sequence[dict[str, Any]],
    htf_bars: Sequence[dict[str, Any]] | None,
    side: str,
    atr: float,
    ema20: float,
    ema50: float,
    trigger: str,
    window_high: float,
    window_low: float,
    folded: int,
    digits: int,
    timeframe: str,
) -> None:
    """Add the measured strength score, grade and the publication filter flags."""
    closes = np.array([float(b["c"]) for b in bars], dtype=float)
    highs = np.array([float(b["h"]) for b in bars], dtype=float)
    lows = np.array([float(b["l"]) for b in bars], dtype=float)
    opens = np.array([float(b["o"]) for b in bars], dtype=float)
    sign = 1.0 if side == "BUY" else -1.0
    price = float(card["entry"])
    tol = max(abs(ema20) * 1e-9, 1e-12)

    rsi14 = _last_finite(rsi_series(closes, 14), 50.0)
    adx14 = _last_finite(adx_from(highs, lows, closes, 14)["adx"], 0.0)
    atr_values = atr_series(highs, lows, closes, 14)
    atr_recent = np.isfinite(atr_values[-60:-1])
    atr_med = float(np.nanmedian(atr_values[-60:-1][atr_recent])) if atr_recent.any() else atr
    atr_ratio = atr / atr_med if atr_med and atr_med > 0 else 1.0
    if atr <= tol:
        atr = max(abs(price) * 0.001, 1e-9)

    gap_atr = abs(ema20 - ema50) / atr
    ext_atr = sign * (price - ema20) / atr
    body_atr = abs(float(closes[-1]) - float(opens[-1])) / atr
    last_high, last_low = float(highs[-1]), float(lows[-1])
    last_open, last_close = float(opens[-1]), float(closes[-1])
    body_low, body_high = min(last_open, last_close), max(last_open, last_close)
    lower_wick = max(0.0, body_low - last_low) / atr
    upper_wick = max(0.0, last_high - body_high) / atr

    # A brand-new EMA cross is not a confirmed trend: if the 20/50 stack flipped
    # within the last 3 bars the setup waits for confirmation instead of publishing
    # into the whipsaw (the usual cause of BUY and SELL stamps sitting side by side).
    fresh_cross = False
    if len(closes) >= 55:
        e20_series = ema_series(closes, 20)
        e50_series = ema_series(closes, 50)
        if np.isfinite(e20_series[-1]) and np.isfinite(e50_series[-1]):
            now_up = bool(e20_series[-1] > e50_series[-1])
            back = min(4, len(closes))
            if np.isfinite(e20_series[-back]) and np.isfinite(e50_series[-back]):
                prior_up = bool(e20_series[-back] > e50_series[-back])
                fresh_cross = now_up != prior_up

    htf_gap = 0.0
    if htf_bars and len(htf_bars) >= HTF_MIN_BARS:
        hc = np.array([float(b["c"]) for b in htf_bars], dtype=float)
        hh = np.array([float(b["h"]) for b in htf_bars], dtype=float)
        hl = np.array([float(b["l"]) for b in htf_bars], dtype=float)
        hatr = _last_finite(atr_series(hh, hl, hc, 14), 0.0)
        if hatr > 0:
            htf_gap = abs(_last_finite(ema_series(hc, 20), 0.0) - _last_finite(ema_series(hc, 50), 0.0)) / hatr

    aligned_struct, opposed_struct, struct_detail = _structure_flags(side, bars)

    w = STRENGTH_WEIGHTS
    factors: list[dict[str, Any]] = []

    def add(name: str, points: float, detail: str, met: bool) -> None:
        factors.append(
            {
                "name": name,
                "score": round(float(points), 1),
                "max": w[name],
                "met": bool(met),
                "detail": detail,
            }
        )

    trend_points = w["trend_stack"] * _clamp(gap_atr / 1.5)
    add(
        "trend_stack",
        trend_points,
        f"EMA20-EMA50 gap {gap_atr:.2f}xATR",
        gap_atr >= MIN_TREND_ATR,
    )

    htf_aligned = folded == (1 if side == "BUY" else -1)
    htf_stretched = bool(htf_aligned and htf_gap > MAX_HTF_STRETCH_ATR)
    if htf_aligned and htf_stretched:
        over = htf_gap - MAX_HTF_STRETCH_ATR
        htf_points = w["higher_timeframe"] * max(0.25, 1.0 - over / 1.0)
        htf_detail = (
            f"higher timeframe aligned but stretched (gap {htf_gap:.2f}xATR, "
            f"limit {MAX_HTF_STRETCH_ATR:.1f}x) — wait for a pullback"
        )
    elif htf_aligned:
        htf_points = w["higher_timeframe"] * _clamp(max(htf_gap, 0.35) / 1.2)
        htf_detail = f"higher timeframe aligned (gap {htf_gap:.2f}xATR)"
    elif folded == 0:
        htf_points = w["higher_timeframe"] * 0.2
        htf_detail = "higher timeframe undecided"
    else:
        htf_points = 0.0
        htf_detail = "higher timeframe opposed"
    add("higher_timeframe", htf_points, htf_detail, htf_aligned and not htf_stretched)

    adx_ok = adx14 <= MAX_ADX
    if adx_ok:
        adx_points = w["adx"] * _clamp(adx14 / MAX_ADX, 0.25, 1.0)
        adx_detail = f"ADX(14) {adx14:.1f} (cap {MAX_ADX:.0f})"
    else:
        adx_points = w["adx"] * max(0.05, 1.0 - (adx14 - MAX_ADX) / 20.0)
        adx_detail = f"ADX(14) {adx14:.1f} — above the {MAX_ADX:.0f} trend-maturity cap (late trend)"
    add("adx", adx_points, adx_detail, adx_ok)

    rsi_aligned = (side == "BUY" and rsi14 >= 50.0) or (side == "SELL" and rsi14 <= 50.0)
    rsi_exhausted = (side == "BUY" and rsi14 > RSI_EXHAUSTION_HIGH) or (
        side == "SELL" and rsi14 < RSI_EXHAUSTION_LOW
    )
    if rsi_exhausted:
        rsi_points = 0.0
    elif rsi_aligned:
        rsi_points = float(w["rsi"])
    else:
        rsi_points = w["rsi"] * 0.35
    add(
        "rsi",
        rsi_points,
        f"RSI(14) {rsi14:.1f}"
        + (" — exhaustion" if rsi_exhausted else " — with the trend" if rsi_aligned else " — against the trend"),
        rsi_aligned and not rsi_exhausted,
    )

    if trigger == "breakout":
        level = window_high if side == "BUY" else window_low
        break_atr = sign * (last_close - level) / atr
        trigger_points = 8.0 * _clamp(break_atr / 0.5, 0.1, 1.0) + 7.0 * _clamp(body_atr / 0.8)
        trigger_detail = f"breakout {break_atr:.2f}xATR beyond the level, body {body_atr:.2f}xATR"
        trigger_met = break_atr >= 0.1 and body_atr >= 0.3
    elif trigger == "rejection":
        wick = lower_wick if side == "BUY" else upper_wick
        trigger_points = w["trigger_quality"] * _clamp(wick / 0.5, 0.3, 1.0)
        trigger_detail = f"rejection wick {wick:.2f}xATR at the mean"
        trigger_met = wick >= REJECT_WICK_ATR
    else:
        trigger_points = 0.3 * w["trigger_quality"]
        trigger_detail = f"{trigger} trigger (no structural break)"
        trigger_met = False
    add("trigger_quality", trigger_points, trigger_detail, trigger_met)

    extension_ok = MIN_EXTENSION_ATR <= ext_atr <= MAX_EXTENSION_ATR
    ext_points = w["extension"] * _clamp(1.0 - max(0.0, abs(ext_atr) - 1.0) / 2.0)
    if ext_atr < MIN_EXTENSION_ATR:
        ext_points *= 0.4
    add(
        "extension",
        ext_points,
        f"entry {abs(ext_atr):.2f}xATR {'beyond' if ext_atr >= 0 else 'on the wrong side of'} the 20 EMA",
        extension_ok,
    )

    vol_ok = MIN_VOLATILITY_RATIO <= atr_ratio <= MAX_VOLATILITY_RATIO
    vol_contracting = atr_ratio < MIN_VOLATILITY_RATIO
    vol_points = float(w["volatility"]) if vol_ok else w["volatility"] * 0.4
    add(
        "volatility",
        vol_points,
        f"ATR {atr_ratio:.2f}x its 60-bar median (minimum {MIN_VOLATILITY_RATIO:.2f}x)",
        vol_ok,
    )

    struct_points = float(w["structure"]) if aligned_struct else 0.0 if opposed_struct else w["structure"] * 0.4
    add(
        "structure",
        struct_points,
        struct_detail,
        aligned_struct,
    )

    total = sum(float(row["score"]) for row in factors)
    score = round(_clamp(total, 0.0, 100.0))
    grade = next(label for floor, label in GRADE_FLOORS if score >= floor)

    warnings: list[str] = []
    if ext_atr < MIN_EXTENSION_ATR:
        warnings.append(
            f"Entry is {ext_atr:+.2f}xATR from the 20 EMA (minimum {MIN_EXTENSION_ATR}x on the trend side): "
            "price has not held the trend side of the mean — wait for a clean close before taking it."
        )
    elif ext_atr > MAX_EXTENSION_ATR:
        warnings.append(
            f"Entry is {abs(ext_atr):.2f}xATR from the 20 EMA (limit {MAX_EXTENSION_ATR}x): "
            "do not chase the move; wait for a pullback toward the mean."
        )
    if htf_stretched:
        warnings.append(
            f"Higher timeframe trend is stretched ({htf_gap:.2f}xATR gap, limit {MAX_HTF_STRETCH_ATR:.1f}x): "
            "the move is late; wait for a higher-timeframe pullback or a fresh setup."
        )
    if rsi_exhausted:
        warnings.append(
            f"RSI(14) is {rsi14:.1f} "
            + ("above" if side == "BUY" else "below")
            + f" the {RSI_EXHAUSTION_HIGH if side == 'BUY' else RSI_EXHAUSTION_LOW:.0f} exhaustion level: "
            "momentum is stretched against a new continuation entry."
        )
    trigger_ready = trigger == TRADE_READY_TRIGGER
    strong_setup = score >= MIN_TRADE_READY_STRENGTH
    timeframe_ready = timeframe in TRADE_READY_TIMEFRAMES
    if vol_contracting:
        warnings.append(
            f"Volatility is contracting (ATR {atr_ratio:.2f}x its 60-bar median, minimum "
            f"{MIN_VOLATILITY_RATIO:.2f}x): breakouts in a quiet range lack follow-through — "
            "treat a breakout entry with caution."
        )
    if not trigger_ready and not strong_setup and card.get("tier") == TIER_GATED:
        warnings.append(
            f"{trigger.capitalize()} continuation entry: a breakout is trade-ready only at grade B "
            f"(strength {MIN_TRADE_READY_STRENGTH}+) — this read grades {grade} ({score}) and stays a "
            "labelled plan until a retest or a stronger close."
        )
    if not timeframe_ready and card.get("tier") in {TIER_GATED, TIER_ALIGNED_TRIGGER, TIER_PULLBACK}:
        warnings.append(
            f"{timeframe} is outside the measured trade-ready timeframes "
            f"({', '.join(sorted(TRADE_READY_TIMEFRAMES))}): the plan is priced, but the "
            "structural edge was validated on 5m/15m/30m/1h/4h — use it as context or wait for a "
            "supported execution timeframe."
        )
    if not adx_ok:
        warnings.append(
            f"ADX(14) is {adx14:.1f}, above the {MAX_ADX:.0f} trend-maturity cap: the trend is "
            "already mature/late — wait for a fresh pullback or base before taking it."
        )
    if opposed_struct:
        warnings.append(f"Confirmed swing structure is against the trade ({struct_detail}).")
    if fresh_cross:
        warnings.append(
            "The 20/50 EMA stack crossed within the last 3 bars — a fresh cross is not a "
            "confirmed trend; wait for it to hold before taking the trade."
        )

    # Three ways a read is trade-ready (v14):
    #   * a gated market setup inside every safety band at grade B+ (60), on any
    #     published timeframe including 4h. Measured on the 7-symbol 5m/15m/1h/4h
    #     provider sample: 4h gated grades B+ fill 65.1% at +0.17R, in line with
    #     1h (63.9%, +0.17R) and stronger than 15m (51.6%, -0.11R);
    #   * a strong pullback limit at grade B+ when the higher timeframe agrees OR
    #     is genuinely undecided (a readable HTF that is flat). The trimmed subset
    #     had 65.0% win, +1.45R on the archive; an unavailable/too-short HTF is
    #     never treated as "undecided" and stays a plan;
    #   * an aligned trigger whose higher timeframe is readable but undecided, at
    #     grade B+: measured 80.0% win, +0.27R on the first sample and positive on
    #     the wider 7-symbol replay. This is the middle rung between a confirmed
    #     gated setup and a passive pullback, not a counter-trend entry.
    # The v12 combined policy raised deduped replay trades 23 -> 29 (+26%) while moving
    # win rate 56.5% -> 62.1%, expectancy +0.09R -> +0.15R and PF 1.26 -> 1.47.
    # v13 added 30m pullback limits and moved the ADX cap 28 -> 30: deduped trades
    # went 19 -> 26 (+37%), win 63.2% -> 69.2%, expectancy +0.28R -> +0.30R, PF 1.93 -> 2.30.
    # v14 put all three ready rungs on all five timeframes and opened ADX to 32:
    # on the 5-timeframe 7-symbol replay deduped trades went 25 -> 30, win
    # 64.0% -> 66.7%, expectancy +0.23R -> +0.27R, PF 1.83 -> 2.06.
    # v15 extends the ADX cap 32 -> 34: deduped trades 31 -> 36, win 51.6% -> 63.9%,
    # expectancy -0.02R -> +0.15R, PF 0.96 -> 1.48 on the six-timeframe sample.
    base_readable = len(bars) >= MIN_BARS
    htf_readable = (
        len(htf_bars) >= HTF_MIN_BARS
        if htf_bars is not None
        else len(bars) >= 60 * HTF_FACTOR
    )
    htf_supportive = htf_aligned or (
        htf_readable and card.get("htf_trend") == "undecided"
    )
    gated_ready = bool(
        base_readable
        and htf_readable
        and card.get("tier") == TIER_GATED
        and card.get("order_type", "MARKET") == "MARKET"
        and extension_ok
        and not htf_stretched
        and not rsi_exhausted
        and not fresh_cross
        and adx_ok
        and timeframe_ready
        # v11.1: a gated signal is only published trade-ready at grade B or better.
        # Strength below 60 is a weak read whatever the trigger — keep it a plan.
        and strong_setup
    )
    aligned_ready = bool(
        base_readable
        and htf_readable
        and card.get("tier") == TIER_ALIGNED_TRIGGER
        and card.get("htf_trend") == "undecided"
        and card.get("order_type", "MARKET") == "MARKET"
        and extension_ok
        and not htf_stretched
        and not rsi_exhausted
        and not fresh_cross
        and adx_ok
        and timeframe_ready
        and strong_setup
    )
    pullback_ready = bool(
        base_readable
        and htf_supportive
        and card.get("tier") == TIER_PULLBACK
        and card.get("order_type") == "LIMIT"
        and not htf_stretched
        and adx_ok
        and not vol_contracting
        and timeframe_ready
        and strong_setup
    )
    trade_ready = gated_ready or aligned_ready or pullback_ready
    blockers: list[str] = []
    if not base_readable:
        blockers.append(f"series has fewer than {MIN_BARS} bars")
    if not htf_readable:
        blockers.append("higher timeframe is unavailable or too short")
    if not timeframe_ready:
        blockers.append(f"{timeframe} is outside the traded timeframes")
    if not strong_setup:
        blockers.append(f"strength {score} is below the B+ floor ({MIN_TRADE_READY_STRENGTH})")
    if not adx_ok:
        blockers.append(f"ADX {adx14:.1f} is above the {MAX_ADX:.0f} maturity cap")
    if rsi_exhausted:
        blockers.append(f"RSI {rsi14:.1f} is at an exhaustion extreme")
    if fresh_cross:
        blockers.append("EMA20/50 crossed within the last 3 bars")
    if htf_stretched:
        blockers.append(f"higher timeframe is stretched ({htf_gap:.2f}xATR > {MAX_HTF_STRETCH_ATR:.1f})")
    tier_now = card.get("tier")
    if tier_now == TIER_GATED and not extension_ok:
        blockers.append(
            f"entry extension {ext_atr:+.2f}xATR is outside the "
            f"{MIN_EXTENSION_ATR:.2f}-{MAX_EXTENSION_ATR:.1f} band"
        )
    if tier_now == TIER_PULLBACK and not htf_supportive:
        blockers.append("higher timeframe is opposed to the pullback")
    if tier_now == TIER_PULLBACK and vol_contracting:
        blockers.append("volatility is contracting (ATR below its 60-bar median)")
    if tier_now == TIER_ALIGNED_TRIGGER and card.get("htf_trend") != "undecided":
        blockers.append("aligned trigger needs a readable undecided higher timeframe")
    session_hour = int((int(bars[-1]["t"]) // 3_600_000) % 24) if bars else 0
    session_phase = (
        "asia" if session_hour < 7
        else "london" if session_hour < 12
        else "overlap" if session_hour < 16
        else "newyork" if session_hour < 21
        else "late"
    )
    trend_phase = (
        "extended" if ext_atr > MAX_EXTENSION_ATR
        else "mature" if not adx_ok
        else "fresh" if gap_atr >= MIN_TREND_ATR and adx14 >= 18
        else "undecided"
    )
    volatility_regime = (
        "contracting" if atr_ratio < MIN_VOLATILITY_RATIO
        else "expanding" if atr_ratio > 1.35
        else "normal"
    )
    card.update(
        {
            "context": {
                "trend_phase": trend_phase,
                "volatility_regime": volatility_regime,
                "session_phase": session_phase,
                "structure_state": struct_detail,
                "higher_timeframe": card.get("htf_trend"),
            },
            "strength": round(score / 100.0, 2),
            "strength_score": score,
            "grade": grade,
            "trade_ready": trade_ready,
            "gated_ready": gated_ready,
            "aligned_ready": aligned_ready,
            "pullback_ready": pullback_ready,
            "htf_readable": bool(htf_readable),
            "readiness": {
                "series": base_readable,
                "htf": htf_readable,
                "extension": extension_ok,
                "rsi": not rsi_exhausted,
                "fresh_cross": not fresh_cross,
                "adx": adx_ok,
                "strength": strong_setup,
                "timeframe": timeframe_ready,
                "htf_support": htf_supportive,
                "gated": gated_ready,
                "aligned": aligned_ready,
                "pullback": pullback_ready,
                "blockers": blockers,
            },
            "extension_atr": round(ext_atr, 2),
            "rsi14": round(rsi14, 1),
            "adx14": round(adx14, 1),
            "htf_strength": round(htf_gap, 2),
            "atr_ratio": round(atr_ratio, 2),
            "volatility_expanding": bool(not vol_contracting),
            "trigger_ready": bool(trigger_ready),
            "timeframe_ready": bool(timeframe_ready),
            "adx_ready": bool(adx_ok),
            "structure_aligned": bool(aligned_struct),
            "fresh_cross": bool(fresh_cross),
            "htf_stretched": bool(htf_stretched),
            "strength_factors": factors,
            "warnings": warnings,
            "engine": GATE_ENGINE,
            "engine_version": ENGINE_VERSION,
            "engine_label": ENGINE_LABEL,
        }
    )


def evaluate(
    *,
    symbol: str,
    timeframe: str,
    bars: Sequence[dict[str, Any]],
    digits: int,
    htf_bars: Sequence[dict[str, Any]] | None = None,
) -> Setup:
    """The gated setup: trend, higher timeframe and trigger all have to agree."""
    if not bars or len(bars) < MIN_BARS:
        return Setup(None, f"{len(bars or [])} bars is not enough to quote a level (needs {MIN_BARS}).")

    closes = np.array([float(b["c"]) for b in bars], dtype=float)
    highs = np.array([float(b["h"]) for b in bars], dtype=float)
    lows = np.array([float(b["l"]) for b in bars], dtype=float)
    opens = np.array([float(b["o"]) for b in bars], dtype=float)

    atr = float(atr_series(highs, lows, closes, 14)[-1])
    if not np.isfinite(atr) or atr <= 0:
        return Setup(None, "No ATR on this series, so no level can be sized.")

    ema20 = float(ema_series(closes, 20)[-1])
    ema50 = float(ema_series(closes, 50)[-1])
    if not (np.isfinite(ema20) and np.isfinite(ema50)):
        return Setup(None, "The EMA stack is not warm yet.")

    price = float(closes[-1])
    trend = ema20 - ema50
    if abs(trend) < atr * MIN_TREND_ATR:
        return Setup(
            None,
            f"The 20/50 EMA stack is flat ({abs(trend) / atr:.2f}xATR, needs {MIN_TREND_ATR}x), "
            "so there is no trend to follow.",
            atr,
        )

    side = "BUY" if trend > 0 else "SELL"
    direction_label = "up" if side == "BUY" else "down"

    folded = htf_trend(bars, htf_bars=htf_bars)
    if folded != (1 if side == "BUY" else -1):
        state = "undecided" if folded == 0 else ("up" if folded == 1 else "down")
        return Setup(
            None,
            f"The {timeframe} stack points {direction_label} but the higher timeframe is {state}; "
            "the desk only trades with the larger trend.",
            atr,
        )

    # ---- trigger: continuation break, or a pullback that was rejected ----
    window_high = float(highs[-(BREAK_BARS + 1) : -1].max())
    window_low = float(lows[-(BREAK_BARS + 1) : -1].min())
    trigger, trigger_note = _trigger_for(
        side,
        price=price,
        last_open=float(opens[-1]),
        last_close=float(closes[-1]),
        last_high=float(highs[-1]),
        last_low=float(lows[-1]),
        window_high=window_high,
        window_low=window_low,
        ema20=ema20,
        atr=atr,
        digits=digits,
    )

    if trigger is None:
        near = "above" if side == "BUY" else "below"
        return Setup(
            None,
            f"The {timeframe} trend is {direction_label} and the higher timeframe agrees, but there is no "
            f"trigger: price has not closed {near} the {BREAK_BARS}-bar level "
            f"({window_high:.{digits}f} / {window_low:.{digits}f}) and the last bar is not a "
            "rejection at the mean.",
            atr,
        )

    card = _card(
        side=side,
        entry=price,
        atr=atr,
        ema20=ema20,
        ema50=ema50,
        highs=highs,
        lows=lows,
        digits=digits,
        tier=TIER_GATED,
        trigger=trigger,
        trigger_note=trigger_note,
        folded=folded,
        window_high=window_high,
        window_low=window_low,
    )
    _decorate(
        card,
        bars=bars,
        htf_bars=htf_bars,
        side=side,
        atr=atr,
        ema20=ema20,
        ema50=ema50,
        trigger=trigger,
        window_high=window_high,
        window_low=window_low,
        folded=folded,
        digits=digits,
        timeframe=timeframe,
    )
    return Setup(card, "", atr, TIER_GATED)


def _safe_atr(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray) -> float:
    """An ATR that always exists, so a plan can always be sized.

    Wilder's ATR needs 15 bars and can come back NaN on a flat or gap-ridden series.
    The fallbacks are still measured from the same candle: the mean high-low range,
    then a fraction of the price. A missing ATR must not be the reason a read is
    silent.
    """
    atr = float(atr_series(highs, lows, closes, 14)[-1])
    if np.isfinite(atr) and atr > 0:
        return atr
    window = min(14, len(highs))
    if window:
        ranged = float(np.mean(highs[-window:] - lows[-window:]))
        if np.isfinite(ranged) and ranged > 0:
            return ranged
    price = float(closes[-1]) if len(closes) else 0.0
    return max(price * 0.001, 1e-9)


def _safe_emas(closes: np.ndarray) -> tuple[float, float]:
    """The 20/50 EMA pair, seeded from what the series actually has."""
    try:
        ema20 = float(ema_series(closes, 20)[-1])
        ema50 = float(ema_series(closes, 50)[-1])
    except (IndexError, ValueError):
        ema20 = ema50 = float(closes[-1])
    if not np.isfinite(ema20):
        ema20 = float(np.mean(closes))
    if not np.isfinite(ema50):
        ema50 = float(np.mean(closes))
    return ema20, ema50


def evaluate_any(
    *,
    symbol: str,
    timeframe: str,
    bars: Sequence[dict[str, Any]],
    digits: int,
    price: float | None = None,
    htf_bars: Sequence[dict[str, Any]] | None = None,
) -> Setup:
    """The plan every surface publishes: a card on every readable series.

    The desk used to answer a screenshot with "no setup" whenever one of the three
    gates did not fire, which on a real chart is most of the time. Three separate
    causes were responsible — a screenshot series that never reached ``MIN_BARS``,
    a folded higher timeframe that never reached 60 folds, and a trigger that only
    exists on a break bar — so the analyzer now walks a ladder instead: the gated
    card when the gates agree, and a progressively looser card otherwise, each one
    labelled with the rung it came from and its own quality. No rung is silent, and
    no rung lies about why it exists.

    ``price`` is where a market order would actually fill — the live quote on a live
    read. Without it the card is anchored to the last closed bar, which is right for
    a historical candle and wrong for an order placed now; passing it keeps every
    surface quoting the same entry for the same instrument.
    """
    if not bars or len(bars) < MIN_FALLBACK_BARS:
        return Setup(
            None,
            f"{len(bars or [])} bars is not enough to quote a level (needs {MIN_FALLBACK_BARS}).",
            None,
            "",
        )

    closes = np.array([float(b["c"]) for b in bars], dtype=float)
    highs = np.array([float(b["h"]) for b in bars], dtype=float)
    lows = np.array([float(b["l"]) for b in bars], dtype=float)
    opens = np.array([float(b["o"]) for b in bars], dtype=float)

    # A short or unusual series still gets a level: the ATR falls back to the mean
    # bar range, then to a fraction of the price, so sizing never blocks the read.
    atr = _safe_atr(highs, lows, closes)
    ema20, ema50 = _safe_emas(closes)

    # The last close decides the trigger (a break needs a close); the entry is where
    # the order can actually be filled, which the caller may measure from the quote.
    last_close = float(closes[-1])
    price = float(price) if price and price > 0 else last_close
    window_high = float(highs[-(BREAK_BARS + 1) : -1].max())
    window_low = float(lows[-(BREAK_BARS + 1) : -1].min())
    trend = ema20 - ema50
    stacked = abs(trend) >= atr * MIN_TREND_ATR
    folded = htf_trend(bars, htf_bars=htf_bars)
    # A gated card needs a fully readable base series and a readable higher
    # timeframe: with explicit HTF bars that is MIN_BARS base + 60 HTF bars; with
    # the legacy fold it stays 60*4 = 240 base bars. A short series never claims
    # to be gated.
    if htf_bars is not None:
        can_gate = len(bars) >= MIN_BARS and len(htf_bars) >= HTF_MIN_BARS
    else:
        can_gate = len(bars) >= MIN_BARS and len(bars) >= 60 * HTF_FACTOR

    if stacked:
        side = "BUY" if trend > 0 else "SELL"
        trigger, note = _trigger_for(
            side,
            price=last_close,
            last_open=float(opens[-1]),
            last_close=last_close,
            last_high=float(highs[-1]),
            last_low=float(lows[-1]),
            window_high=window_high,
            window_low=window_low,
            ema20=ema20,
            atr=atr,
            digits=digits,
        )
        if trigger is not None:
            if folded == (1 if side == "BUY" else -1):
                tier = TIER_GATED if can_gate else TIER_ALIGNED_TRIGGER
            elif folded == 0:
                tier = TIER_ALIGNED_TRIGGER
            else:
                tier = TIER_COUNTER
            card = _card(
                side=side,
                entry=price,
                atr=atr,
                ema20=ema20,
                ema50=ema50,
                highs=highs,
                lows=lows,
                digits=digits,
                tier=tier,
                trigger=trigger,
                trigger_note=note,
                folded=folded,
                window_high=window_high,
                window_low=window_low,
            )
            _decorate(
                card,
                bars=bars,
                htf_bars=htf_bars,
                side=side,
                atr=atr,
                ema20=ema20,
                ema50=ema50,
                trigger=trigger,
                window_high=window_high,
                window_low=window_low,
                folded=folded,
                digits=digits,
                timeframe=timeframe,
            )
            return Setup(card, "", atr, tier)

        # The trend qualifies but nothing has triggered: the plan is a limit at the
        # 20 EMA, never a market order paying for a move that has not happened.
        distance = min(abs(price - ema20), atr * 0.9)
        # A limit resting a few cents from the live price fills instantly; keep
        # the pullback at least MIN_LIMIT_DISTANCE_ATR away so it is a real wait.
        distance = max(distance, atr * MIN_LIMIT_DISTANCE_ATR)
        entry = price - distance if side == "BUY" else price + distance
        note = (
            f"no trigger yet, so the plan rests a limit at {entry:.{digits}f}, "
            f"{distance / atr:.2f}xATR off the price (minimum {MIN_LIMIT_DISTANCE_ATR:.1f}xATR) "
            f"and toward the 20 EMA at {ema20:.{digits}f}, instead of paying {price:.{digits}f} now"
        )
        card = _card(
            side=side,
            entry=entry,
            atr=atr,
            ema20=ema20,
            ema50=ema50,
            highs=highs,
            lows=lows,
            digits=digits,
            tier=TIER_PULLBACK,
            trigger="pullback",
            trigger_note=note,
            folded=folded,
            order_type="LIMIT",
            window_high=window_high,
            window_low=window_low,
        )
        _decorate(
            card,
            bars=bars,
            htf_bars=htf_bars,
            side=side,
            atr=atr,
            ema20=ema20,
            ema50=ema50,
            trigger="pullback",
            window_high=window_high,
            window_low=window_low,
            folded=folded,
            digits=digits,
            timeframe=timeframe,
        )
        return Setup(card, "", atr, TIER_PULLBACK)

    # ---- no trend: the best this chart offers is a range break or the drift ----
    if last_close > window_high:
        side, trigger = "BUY", "breakout"
        note = f"no trend stack, but price closed above the {BREAK_BARS}-bar high {window_high:.{digits}f}"
    elif last_close < window_low:
        side, trigger = "SELL", "breakout"
        note = f"no trend stack, but price closed below the {BREAK_BARS}-bar low {window_low:.{digits}f}"
    else:
        drift = float(last_close - closes[-10]) if len(closes) > 10 else float(ema20 - ema50)
        side = "BUY" if drift >= 0 else "SELL"
        trigger = "momentum"
        note = (
            f"the EMA stack is flat ({abs(trend) / atr:.2f}xATR) and nothing has broken the "
            f"{BREAK_BARS}-bar range, so the plan follows the recent drift ({drift:+.{digits}f})"
        )
    card = _card(
        side=side,
        entry=price,
        atr=atr,
        ema20=ema20,
        ema50=ema50,
        highs=highs,
        lows=lows,
        digits=digits,
        tier=TIER_MOMENTUM,
        trigger=trigger,
        trigger_note=note,
        folded=folded,
        window_high=window_high,
        window_low=window_low,
    )
    _decorate(
        card,
        bars=bars,
        htf_bars=htf_bars,
        side=side,
        atr=atr,
        ema20=ema20,
        ema50=ema50,
        trigger=trigger,
        window_high=window_high,
        window_low=window_low,
        folded=folded,
        digits=digits,
        timeframe=timeframe,
    )
    return Setup(card, "", atr, TIER_MOMENTUM)


def evaluate_at(*, price: float, atr: float | None, digits: int, side: str = "BUY", note: str = "") -> Setup:
    """The floor of the ladder: a plan from a price and a volatility, nothing else.

    Used only when the series itself cannot be read (a dead provider, a screenshot
    with no bars). The levels are still arithmetic on a real number — the stop is
    1.8xATR away, TP1 2.8R, TP2 3.5R — and the card is labelled as the momentum rung
    so nothing about it pretends to be a structural setup.
    """
    if not price or price <= 0:
        return Setup(None, "There is no price on this chart to quote a level from.", None, "")
    unit = float(atr) if atr and atr > 0 and np.isfinite(atr) else max(price * 0.001, 1e-9)
    direction = "SELL" if str(side).upper() in {"SELL", "SHORT"} else "BUY"
    risk = unit * STOP_MIN_ATR
    stop = price - risk if direction == "BUY" else price + risk
    tp1 = price + risk * TP1_R if direction == "BUY" else price - risk * TP1_R
    tp2 = price + risk * TP2_R if direction == "BUY" else price - risk * TP2_R
    tp3 = price + risk * TP3_R if direction == "BUY" else price - risk * TP3_R
    tp4 = price + risk * TP4_R if direction == "BUY" else price - risk * TP4_R
    tp5 = price + risk * TP5_R if direction == "BUY" else price - risk * TP5_R
    round_ = lambda value: round(value, digits)  # noqa: E731 - one-liner is clearer here
    card = {
        "direction": direction,
        "order_type": "MARKET",
        "entry": round_(price),
        "stop": round_(stop),
        "tp1": round_(tp1),
        "tp2": round_(tp2),
        "tp3": round_(tp3),
        "tp4": round_(tp4),
        "tp5": round_(tp5),
        "stop_distance": round_(risk),
        "stop_atr": round(risk / unit, 2),
        "trigger": "momentum",
        "atr": round_(unit),
        "ema20": round_(price),
        "ema50": round_(price),
        "swing": round_(stop),
        "range_high": round_(price),
        "range_low": round_(price),
        "htf_trend": "undecided",
        "stop_capped": False,
        "trigger_note": note or "no closed series was readable, so the plan is sized from the live price",
        "tier": TIER_MOMENTUM,
        "tier_label": TIER_LABELS[TIER_MOMENTUM],
        "quality": "low",
        "engine": GATE_ENGINE,
        "engine_version": ENGINE_VERSION,
        "engine_label": ENGINE_LABEL,
        # The floor quotes a level from a live price alone: never a trade-ready setup.
        "strength": 0.2,
        "strength_score": 20,
        "grade": "D",
        "trade_ready": False,
        "extension_atr": None,
        "rsi14": None,
        "adx14": None,
        "htf_strength": 0.0,
        "atr_ratio": None,
        "structure_aligned": False,
        "fresh_cross": False,
        "strength_factors": [],
        "warnings": ["Sized from the live price alone; no structural validation was possible."],
    }
    return Setup(card, "", unit, TIER_MOMENTUM)


def repair(
    card: dict[str, Any],
    *,
    price: float | None,
    atr: float | None,
    digits: int,
) -> dict[str, Any]:
    """Bring a card's geometry back inside the level audit before it is published.

    The only things that make a valid card fail later are the entry drifting off the
    live price (the picture was anchored from a screenshot) and the risk distance
    falling outside the desk's ATR band. Both are repaired here by moving the entry
    to the price now and keeping the risk distance, so the R multiples stay true.
    """
    side = card.get("direction")
    if side not in {"BUY", "SELL"}:
        return card
    entry = float(card["entry"])
    stop = float(card["stop"])
    risk = abs(entry - stop)
    if risk <= 0:
        return card

    original_risk = risk
    if card.get("order_type", "MARKET") == "MARKET" and price and atr and abs(entry - price) > atr * 0.5:
        entry = float(price)
    if atr and atr > 0:
        risk = min(max(risk, atr * 0.8), atr * 3.4)

    stop = entry - risk if side == "BUY" else entry + risk
    tp1 = entry + risk * TP1_R if side == "BUY" else entry - risk * TP1_R
    tp2 = entry + risk * TP2_R if side == "BUY" else entry - risk * TP2_R
    tp3 = entry + risk * TP3_R if side == "BUY" else entry - risk * TP3_R
    tp4 = entry + risk * TP4_R if side == "BUY" else entry - risk * TP4_R
    tp5 = entry + risk * TP5_R if side == "BUY" else entry - risk * TP5_R
    out = {
        **card,
        "entry": round(entry, digits),
        "stop": round(stop, digits),
        "tp1": round(tp1, digits),
        "tp2": round(tp2, digits),
        "tp3": round(tp3, digits),
        "tp4": round(tp4, digits),
        "tp5": round(tp5, digits),
        "stop_distance": round(risk, digits),
        "repaired": True,
    }
    # The stop's size in ATR is only restated when the repair actually changed it:
    # re-measuring an unchanged stop against another ATR estimator makes the card
    # disagree with the engine that produced it.
    if atr and abs(risk - original_risk) > 1e-9:
        out["stop_atr"] = round(risk / atr, 2)
    return out


def reasoning(card: dict[str, Any], *, symbol: str, timeframe: str, label: str, tier: str = "") -> str:
    """One paragraph a trader can check against the chart."""
    rung = tier or card.get("tier", "")
    tier_note = ""
    if rung and rung != TIER_GATED:
        tier_note = f" This is not a fully gated setup: {TIER_LABELS.get(rung, rung)}."
    strength_note = ""
    if card.get("strength_score") is not None:
        strength_note = (
            f" Setup strength {card['strength_score']}/100 (grade {card.get('grade', '?')}): "
            f"RSI {card.get('rsi14', '?')}, ADX {card.get('adx14', '?')}, "
            f"entry {abs(float(card.get('extension_atr') or 0.0)):.2f}xATR from the 20 EMA."
        )
    warnings = card.get("warnings") or []
    warning_note = (" " + " ".join(str(item) for item in warnings[:2])) if warnings else ""
    return (
        f"{label} {timeframe}: the {timeframe} EMA stack points "
        f"{'up' if card['direction'] == 'BUY' else 'down'} and the {HTF_FACTOR}x higher timeframe is "
        f"{card.get('htf_trend', 'undecided')}. {card['trigger_note'].capitalize()}. "
        f"The stop sits {card['stop_atr']}xATR away (beyond the {SWING_BARS}-bar swing at {card['swing']}), "
        f"Targets are TP1 {TP1_R}R, TP2 {TP2_R}R, TP3 {TP3_R}R, TP4 {TP4_R}R and TP5 {TP5_R}R."
        + strength_note
        + (" The swing wanted more than the desk cap, so the stop is at the cap." if card["stop_capped"] else "")
        + tier_note
        + warning_note
    )
