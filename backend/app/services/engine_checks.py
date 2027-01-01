"""The three checks that make a read earn its card.

The Chart Analyzer got stronger because a vision read is not trusted on its own
words: it is scored by arithmetic (``vision_audit``), confirmed by the timeframe
above it, and only then allowed to become a card. The live reasoning engine had
none of that — it summed votes and printed a direction.

This module is that discipline, extracted so both paths share one definition:

``higher_timeframe``  what the timeframe above says, and whether it agrees
``confluence``        the N-of-M checklist the decision must pass
``audit_levels``      arithmetic on the levels themselves, never on the prose

Every function is pure: bars in, verdict out. Nothing here calls a model, so a
read stays reproducible from the same candles.
"""

from __future__ import annotations

import itertools
from typing import Any

from app.services import market, structural

# The timeframe a read is confirmed against. 1d is as high as the desk carries,
# so it confirms itself and the block says so rather than inventing a parent.
HIGHER_TF = {
    "1m": "5m",
    "5m": "15m",
    "15m": "1h",
    "30m": "1h",
    "1h": "4h",
    "4h": "1d",
    "1d": "1d",
    "1w": "1w",
    "1mo": "1mo",
}

# How many of the checklist's conditions a tradeable read must carry. Six of
# eight is deliberately uncomfortable: five still lets a stretched, conflicted
# read through, seven almost never happens on a real bar.
REQUIRED_CONFLUENCE = 6


def _ema(values: list[float], span: int) -> float:
    k = 2 / (span + 1)
    out = values[0]
    for value in values[1:]:
        out = value * k + out * (1 - k)
    return out


def _rsi(closes: list[float], period: int = 14) -> float:
    if len(closes) <= period:
        return 50.0
    gains = losses = 0.0
    for index in range(-period, 0):
        change = closes[index] - closes[index - 1]
        if change >= 0:
            gains += change
        else:
            losses -= change
    average_gain = gains / period
    average_loss = losses / period
    if average_loss == 0:
        return 100.0 if average_gain > 0 else 50.0
    rs = average_gain / average_loss
    return 100 - 100 / (1 + rs)


def _atr(bars: list[dict], period: int = 14) -> float:
    window = bars[-period - 1 :]
    ranges = []
    for previous, current in itertools.pairwise(window):
        ranges.append(
            max(
                current["h"] - current["l"],
                abs(current["h"] - previous["c"]),
                abs(current["l"] - previous["c"]),
            )
        )
    return sum(ranges) / len(ranges) if ranges else 0.0


# ------------------------------------------------------------------- freshness


def _session_closed(symbol: str, now: int) -> bool:
    """Is this instrument's market shut right now?

    A Friday close read on Saturday is not stale data, it is the last price of a
    market that is closed — so the age check has to know the difference, or every
    weekend read gets refused and the desk looks broken twice a week.
    """
    try:
        info = market.symbol_info(symbol)
    except Exception:
        return False
    if getattr(info, "session", "") == "24/7":
        return False
    from app.services import market_hours

    closed, _reason = market_hours.is_closed(symbol, now)
    return closed


def freshness(bars: list[dict], timeframe: str, now: int | None = None, symbol: str = "") -> dict[str, Any]:
    """How old the last closed bar is, in multiples of its own timeframe.

    A read computed on a stale series is the one failure mode a trader cannot see
    in the numbers, so the age is reported and a stale series inside a live
    session is a veto.
    """
    if not bars:
        return {"available": False, "reason": "no bars", "stale": True, "age_minutes": None, "age_bars": None}
    minutes = market.TIMEFRAME_MINUTES.get(timeframe, 15)
    now = market.now_ms() if now is None else now
    age_minutes = max(0.0, (now - int(bars[-1]["t"])) / 60_000 - minutes)
    # One and a half bars of slack absorbs a provider that publishes late.
    limit = minutes * 1.5
    closed = _session_closed(symbol, now) if symbol else False
    return {
        "available": True,
        "age_minutes": round(age_minutes, 1),
        "age_bars": round(age_minutes / minutes, 2),
        "limit_minutes": limit,
        "stale": age_minutes > limit and not closed,
        "market_closed": closed,
        "note": (
            "the session is closed, so this is the last price of the week rather than a dead feed"
            if closed
            else None
        ),
        "as_of": int(bars[-1]["t"]),
    }


# ------------------------------------------------------- higher timeframe read


def higher_timeframe(symbol: str, timeframe: str) -> dict[str, Any]:
    """Confirm a read against the timeframe above it, with its own levels."""
    htf = HIGHER_TF.get(timeframe, timeframe)
    if htf == timeframe:
        return {
            "available": False,
            "timeframe": htf,
            "bias": "NEUTRAL",
            "agreement": "unknown",
            "reason": f"{timeframe} is the highest timeframe this desk carries.",
        }

    bars = market.candles(symbol, htf, 220)
    if len(bars) < 60:
        return {
            "available": False,
            "timeframe": htf,
            "bias": "NEUTRAL",
            "agreement": "unknown",
            "reason": f"the {htf} series has too few bars to read.",
        }

    closes = [b["c"] for b in bars]
    close = closes[-1]
    ema20 = _ema(closes[-80:], 20)
    ema50 = _ema(closes[-160:], 50)
    rsi = _rsi(closes)
    swing_high = max(b["h"] for b in bars[-60:])
    swing_low = min(b["l"] for b in bars[-60:])

    score = 0.0
    score += 1.4 if close > ema20 else -1.4
    score += 1.6 if ema20 > ema50 else -1.6
    score += (rsi - 50) / 22.0
    bias = "BULLISH" if score > 0.8 else "BEARISH" if score < -0.8 else "NEUTRAL"
    decision = "BUY" if bias == "BULLISH" else "SELL" if bias == "BEARISH" else "NEUTRAL"

    return {
        "available": True,
        "timeframe": htf,
        "bias": bias,
        "decision": decision,
        "score": round(score, 2),
        "rsi": round(rsi, 1),
        "levels": {"resistance": round(swing_high, 6), "support": round(swing_low, 6)},
        "trend": f"close {'above' if close > ema20 else 'below'} EMA20, "
        f"EMA20 {'above' if ema20 > ema50 else 'below'} EMA50",
        "summary": f"{htf} reads {bias.lower()} (RSI {rsi:.1f}); "
        f"support {market.pretty(swing_low, 2)} · resistance {market.pretty(swing_high, 2)}",
        "reason": None,
    }


def agreement(direction: str | None, htf: dict[str, Any]) -> str:
    """confirms / conflicts / neutral / unknown — never an assumption."""
    if not htf.get("available") or direction not in {"BUY", "SELL"}:
        return "unknown"
    if htf.get("decision") == direction:
        return "confirms"
    if htf.get("decision") in {"BUY", "SELL"}:
        return "conflicts"
    return "neutral"


# ---------------------------------------------------------------- confluence


def confluence(
    *,
    direction: str,
    close: float,
    ema20: float,
    ema50: float,
    rsi: float,
    hist: float,
    ict: dict[str, Any],
    htf: dict[str, Any],
    atr_pct: float,
) -> dict[str, Any]:
    """The checklist a direction has to satisfy, item by item.

    Every row carries its own sentence, so a refusal can name the conditions it
    failed instead of saying "score too low".
    """
    buy = direction == "BUY"
    rows: list[dict[str, Any]] = []

    def row(name: str, met: bool, detail: str, applicable: bool = True) -> None:
        rows.append({"name": name, "met": bool(met), "detail": detail, "applicable": applicable})

    row(
        "Trend",
        close > ema20 > ema50 if buy else close < ema20 < ema50,
        f"close {market.pretty(close, 2)} vs EMA20 {market.pretty(ema20, 2)} / EMA50 {market.pretty(ema50, 2)}",
    )
    row(
        "Momentum",
        (50 < rsi < 68) if buy else (32 < rsi < 50),
        f"RSI {rsi:.1f} — a read needs momentum that has not already been spent",
    )
    row(
        "MACD",
        hist > 0 if buy else hist < 0,
        f"histogram {hist:+.4f} on the same side as the read",
    )
    continuation = "higher highs and higher lows" if buy else "lower highs and lower lows"
    structure_aligned = (("bullish" in ict["bos"]) if buy else ("bearish" in ict["bos"])) or (
        ict["choch"] == continuation
    )
    row("Structure", structure_aligned, f"{ict['bos']} / {ict['choch']} vs a {direction} read")
    # Location is about not paying retail: a long in equilibrium is fine, a long in
    # premium is buying the top of the range it is trying to leave.
    row(
        "Location",
        (ict["zone"] != "premium") if buy else (ict["zone"] != "discount"),
        f"price sits in {ict['zone']} of the recent range",
    )
    # An unreadable higher timeframe is not a failed check — it is a check that does
    # not apply. It is counted out of the total rather than held against the read.
    row(
        "Higher timeframe",
        agreement(direction, htf) == "confirms",
        f"{htf.get('timeframe')} reads {str(htf.get('bias', 'unknown')).lower()}",
        applicable=bool(htf.get("available")),
    )
    row(
        "Volatility",
        0.0003 <= atr_pct <= 0.05,
        f"ATR is {atr_pct * 100:.3f}% of price — tradeable band is 0.03%–5%",
    )
    # Room to the next hostile level: a long with resistance a stop-width away has
    # no space for the target it is about to print.
    levels = htf.get("levels") or {}
    barrier = levels.get("resistance") if buy else levels.get("support")
    room = None if barrier in (None, 0) else abs(barrier - close) / close
    row(
        "Room",
        room is None or room >= 0.0015,
        "no higher-timeframe level recorded"
        if room is None
        else f"{htf.get('timeframe')} {'resistance' if buy else 'support'} is {room * 100:.2f}% away",
    )

    applicable = [r for r in rows if r["applicable"]]
    met = sum(1 for r in applicable if r["met"])
    return {
        "met": met,
        "total": len(applicable),
        "required": REQUIRED_CONFLUENCE,
        "passed": met >= REQUIRED_CONFLUENCE,
        "checks": rows,
        "failed": [r["name"] for r in applicable if not r["met"]],
    }


# --------------------------------------------------------------- level audit


def audit_levels(
    *,
    direction: str,
    entry: float,
    stop: float,
    tp1: float,
    tp2: float,
    tp3: float | None = None,
    price: float,
    atr: float,
    min_rr: float = 1.5,
) -> dict[str, Any]:
    """Arithmetic on the geometry. A read cannot talk its way past this.

    The same idea as ``vision_audit``: a model can be confident and wrong, so the
    numbers are checked against each other rather than against the prose.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    buy = direction == "BUY"
    risk = abs(entry - stop)
    reward = abs(tp1 - entry)
    rr = reward / risk if risk else 0.0

    check("direction is tradeable", direction in {"BUY", "SELL"}, f"read is {direction}")
    check(
        "stop is on the losing side",
        (stop < entry) if buy else (stop > entry),
        f"entry {entry} · stop {stop}",
    )
    ladder = (tp1, tp2, tp3)
    ladder_values = [float(v) for v in ladder if v is not None]
    sequence = [entry, *ladder_values]
    ordered = all(sequence[i] < sequence[i + 1] for i in range(len(sequence) - 1)) if buy else all(
        sequence[i] > sequence[i + 1] for i in range(len(sequence) - 1)
    )
    check(
        "targets are on the winning side",
        ordered,
        " · ".join(f"TP{i} {v}" for i, v in enumerate(ladder_values, start=1)),
    )
    check("risk is not zero", risk > 0, f"risk {risk:.6f}")
    from app.engines.targets import TP3_R, TP3_TOLERANCE, ladder_band_issues

    band = ladder_band_issues(direction, entry, stop, ladder)
    if tp3 is None:
        band = [*band, ("tp3_missing", "TP3 must be supplied: the desk publishes a three-target ladder.")]
    tp3_ok = tp3 is not None and risk > 0 and abs(abs(float(tp3) - entry) / risk - TP3_R) <= TP3_TOLERANCE
    check(
        "three-target R-band ladder",
        not band and tp3_ok,
        "; ".join(message for _code, message in band)
        if band
        else f"TP1 {rr:.2f}R inside 0.5-1R; TP2 in 1-1.5R; TP3 {TP3_R}R",
    )
    if atr > 0:
        check(
            "stop is not inside the noise",
            risk >= atr * 0.35,
            f"stop {risk / atr:.2f}× ATR from entry",
        )
        check(
            "stop is not a chasm",
            risk <= atr * 3.5,
            f"stop {risk / atr:.2f}× ATR from entry",
        )
        check(
            "entry is reachable",
            abs(entry - price) <= atr * structural.MAX_LIMIT_DISTANCE_ATR,
            f"entry is {abs(entry - price) / atr:.2f}× ATR from the last close "
            f"(limit {structural.MAX_LIMIT_DISTANCE_ATR:.2f}×)",
        )

    failed = [c["name"] for c in checks if not c["ok"]]
    return {"ok": not failed, "checks": checks, "failed": failed, "rr_tp1": round(rr, 2)}


# ------------------------------------------------------------------- helpers


def zone_entry(
    *,
    direction: str,
    close: float,
    atr: float,
    ict: dict[str, Any],
    digits: int,
    max_distance_atr: float = 0.75,
) -> dict[str, Any]:
    """Where the order actually goes: on the price, or on the pullback.

    The analyzer's cards are stops-and-targets on a zone; the live engine used to
    enter at the close every time, which is why its reward:risk was an accident of
    ATR multiples. If an unfilled imbalance or the order block sits within reach
    on the correct side, that is the entry and the order is a limit.
    """
    candidates: list[dict[str, Any]] = []

    def add(kind: str, top: float, bottom: float) -> None:
        # A long buys a discount off the top of a bullish zone, a short sells the
        # bottom of a bearish one — the near edge is where price turns.
        level = top if direction == "BUY" else bottom
        distance = abs(level - close)
        if distance == 0 or distance > atr * max_distance_atr:
            return
        candidates.append({"kind": kind, "level": level, "top": top, "bottom": bottom, "distance": distance})

    for fvg in ict.get("fvgs") or []:
        bullish = "bullish" in fvg["kind"]
        if (direction == "BUY") == bullish and ((direction == "BUY") == (fvg["top"] < close)):
            add("FVG", fvg["top"], fvg["bottom"])
    ob = ict.get("order_block")
    if ob:
        bullish = "bullish" in ob["kind"]
        if (direction == "BUY") == bullish and ((direction == "BUY") == (ob["top"] < close)):
            add("OB", ob["top"], ob["bottom"])

    if not candidates:
        return {
            "order_type": "MARKET",
            "entry": round(close, digits),
            "zone": None,
            "why": "no imbalance or order block within reach — the read is taken at the price",
        }
    best = min(candidates, key=lambda c: c["distance"])
    near = atr * 0.12
    return {
        "order_type": "MARKET" if best["distance"] <= near else "LIMIT",
        "entry": round(best["level"], digits),
        "zone": {"kind": best["kind"], "top": round(best["top"], digits), "bottom": round(best["bottom"], digits)},
        "why": (
            f"price is {best['distance'] / atr:.2f}× ATR from the "
            f"{best['kind']} edge at {round(best['level'], digits)}"
        ),
    }


def confidence(*, total: float, confluence_block: dict[str, Any], htf_state: str, conflicts: int) -> int:
    """Confidence is earned from the checks, not from the size of the vote sum.

    A vote sum of 4.0 tells a trader nothing about whether the read will hold. The
    checklist ratio does, so that is what carries the number: twelve points for a
    confirming higher timeframe, sixteen off for a conflicting one.
    """
    ratio = confluence_block["met"] / max(1, confluence_block["total"])
    base = 38 + ratio * 34
    base += {"confirms": 12, "neutral": 0, "conflicts": -16, "unknown": 0}.get(htf_state, 0)
    base += min(abs(total), 5) * 1.5
    base -= conflicts * 4
    return int(max(20, min(96, base)))
