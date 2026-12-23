"""SABAY reasoning engine.

Turns the live bars the desk already fetches into one auditable read:

  decision · main reasons · technical evidence · ICT/SMC evidence ·
  multi-timeframe evidence · conflicting evidence · invalidation

Nothing here is random or stored. Every line is computed from the same candles
the chart draws, across four timeframes, so pressing Analyze twice on the same
closed bar produces the same answer and every claim can be traced to a number.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import numpy as np

from app.core.config import settings as cfg
from app.engines.indicators.momentum import macd as macd_series
from app.engines.indicators.momentum import rsi as rsi_series
from app.engines.indicators.moving_averages import ema as ema_series
from app.engines.indicators.volatility import atr as atr_series
from app.services import decision, engine_checks, market, market_intel, structural
from app.services import snapshot as snap_mod

TF_ORDER = ("5m", "15m", "1h", "4h")

#: The desk's refusal is a statement about the market, not an instruction to the
#: trader: there is no setup here, so there is nothing to place. "NO TRADE" is
#: still accepted on the way in, because stored reads and older clients carry it.
NO_SETUP = "NO_SETUP"


def is_refused(direction: str | None) -> bool:
    """Is this direction a refusal, in either vocabulary?"""
    return str(direction or "").upper() in {NO_SETUP, "NO_TRADE", "NO TRADE"}


# ----------------------------------------------------------------- primitives


def _ema(values: list[float], span: int) -> float:
    """Last EMA from the shared library (SMA-seeded, same math as the engines)."""
    arr = ema_series(np.asarray(values, dtype=float), span)
    finite = arr[np.isfinite(arr)]
    return float(finite[-1]) if finite.size else float(values[-1])


def _ema_series(values: list[float], span: int) -> list[float]:
    arr = ema_series(np.asarray(values, dtype=float), span)
    last = float(values[-1])
    return [float(v) if np.isfinite(v) else last for v in arr]


def _rsi(closes: list[float], period: int = 14) -> float:
    """Wilder RSI from the shared library (50 when the window is too short)."""
    arr = rsi_series(np.asarray(closes, dtype=float), period)
    finite = arr[np.isfinite(arr)]
    return float(finite[-1]) if finite.size else 50.0


def _atr(bars: list[dict], period: int = 14) -> float:
    """Wilder ATR from the shared library (0 when the window is too short)."""
    if len(bars) <= period:
        return 0.0
    close = np.array([float(b["c"]) for b in bars], dtype=float)
    high = np.array([float(b["h"]) for b in bars], dtype=float)
    low = np.array([float(b["l"]) for b in bars], dtype=float)
    arr = atr_series(high, low, close, period)
    finite = arr[np.isfinite(arr)]
    return float(finite[-1]) if finite.size else 0.0


def _macd(closes: list[float]) -> tuple[float, float]:
    """MACD line and histogram from the shared library (SMA-seeded EMAs)."""
    arr = np.asarray(closes, dtype=float)
    line, _signal, hist = macd_series(arr, 12, 26, 9)
    line_finite = line[np.isfinite(line)]
    hist_finite = hist[np.isfinite(hist)]
    return (
        float(line_finite[-1]) if line_finite.size else 0.0,
        float(hist_finite[-1]) if hist_finite.size else 0.0,
    )


def _swings(bars: list[dict], span: int = 2) -> tuple[list[float], list[float]]:
    highs: list[float] = []
    lows: list[float] = []
    for i in range(span, len(bars) - span):
        window = bars[i - span : i + span + 1]
        if bars[i]["h"] >= max(b["h"] for b in window):
            highs.append(bars[i]["h"])
        if bars[i]["l"] <= min(b["l"] for b in window):
            lows.append(bars[i]["l"])
    return highs, lows


# --------------------------------------------------------------------- engine


@dataclass
class FrameRead:
    timeframe: str
    bias: str  # BUY | SELL | NEUTRAL
    score: float
    close: float
    ema20: float
    ema50: float
    rsi: float
    note: str


def _frame_read(symbol: str, timeframe: str) -> FrameRead | None:
    bars = market.candles(symbol, timeframe, 220)
    if len(bars) < 60:
        return None
    closes = [b["c"] for b in bars]
    ema20 = _ema(closes[-80:], 20)
    ema50 = _ema(closes[-160:], 50)
    rsi = _rsi(closes)
    close = closes[-1]

    score = 0.0
    score += 1.4 if close > ema20 else -1.4
    score += 1.6 if ema20 > ema50 else -1.6
    score += (rsi - 50) / 22.0
    bias = "BUY" if score > 0.8 else "SELL" if score < -0.8 else "NEUTRAL"
    close_side = "above" if close > ema20 else "below"
    ema_side = "above" if ema20 > ema50 else "below"
    note = f"close {close_side} EMA20, EMA20 {ema_side} EMA50, RSI {rsi:.1f}"
    return FrameRead(
        timeframe, bias, round(score, 2), round(close, 6), round(ema20, 6), round(ema50, 6), round(rsi, 1), note
    )


def _ict(
    symbol: str,
    timeframe: str,
    bars: list[dict],
    validation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """ICT/SMC read adapted from the shared engine library (no look-ahead).

    Structure (BOS/CHoCH/MSS, confirmed swings) comes from ``StructureEngine``,
    liquidity sweeps / FVG / dealing range from ``ICTEngine``, and order blocks /
    breakers / mitigation from ``SMCEngine`` — the same validators every other
    surface uses. The legacy keys are kept so the narrative and votes that read
    them stay compatible.
    """
    from datetime import UTC, datetime

    validated = validation or market_intel.validate(symbol, timeframe, bars)
    structure = validated.get("structure") or {}
    ict_engine = validated.get("ict") or {}
    smc = validated.get("smc") or {}
    external = structure.get("external") or {}

    # Break of structure / change of character from confirmed engine breaks.
    breaks = [row for row in (external.get("breaks") or []) if row.get("valid", True)]
    bos = "none"
    choch = "none"
    mss = "none"
    if breaks:
        last_break = breaks[-1]
        label = f"{last_break.get('direction', '')} {last_break.get('type', 'BOS')}".strip()
        if last_break.get("type") == "BOS":
            bos = label
        else:
            choch = label
            mss = label
    if bos == "none":
        for row in reversed(breaks):
            if row.get("type") == "BOS":
                bos = f"{row.get('direction', '')} BOS".strip()
                break

    # Fair value gaps still active (from ICTEngine), newest last.
    fvgs = []
    for zone in (ict_engine.get("fvg_active") or [])[-3:]:
        kind = "bullish FVG" if zone.get("direction") == "bullish" else "bearish FVG"
        fvgs.append(
            {
                "kind": kind,
                "top": round(float(zone.get("zone_high")), 6),
                "bottom": round(float(zone.get("zone_low")), 6),
                "index": zone.get("created_index"),
                "width_atr": zone.get("width_atr"),
                "created_time": zone.get("created_time"),
            }
        )

    # Order block: strongest valid displacement-validated zone from SMCEngine.
    ob = None
    zones = [z for z in (smc.get("order_blocks") or []) if z.get("valid", True) and not z.get("invalidated")]
    if zones:
        best = max(zones, key=lambda z: float((z.get("strength") or {}).get("score") or 0.0))
        ob = {
            "kind": "bullish order block" if best.get("direction") == "bullish" else "bearish order block",
            "top": round(float(best.get("zone_high")), 6),
            "bottom": round(float(best.get("zone_low")), 6),
            "displacement_atr": best.get("displacement_atr"),
            "mitigated": bool(best.get("mitigated")),
            "strength": (best.get("strength") or {}).get("score"),
        }

    # Liquidity sweep: only when the engine saw a sweep on one of the last bars.
    sweep = "none"
    sweeps = ict_engine.get("sweeps") or []
    if sweeps and bars:
        last_bar_iso = datetime.fromtimestamp(int(bars[-1]["t"]) / 1000, tz=UTC).isoformat()
        prev_iso = (
            datetime.fromtimestamp(int(bars[-2]["t"]) / 1000, tz=UTC).isoformat() if len(bars) > 1 else None
        )
        latest = sweeps[-1]
        if latest.get("time") in {last_bar_iso, prev_iso}:
            if latest.get("side") == "buy_side":
                sweep = "swept highs and closed back below"
            elif latest.get("side") == "sell_side":
                sweep = "swept lows and closed back above"

    # Premium / discount from the engine dealing range, else the 40-bar range.
    dealing = ict_engine.get("dealing_range") or {}
    if isinstance(dealing.get("high"), (int, float)) and isinstance(dealing.get("low"), (int, float)):
        hi = float(dealing["high"])
        lo = float(dealing["low"])
        span = hi - lo
        position = (float(bars[-1]["c"]) - lo) / span if span > 0 else 0.5
        zone = dealing.get("state") or (
            "discount" if position < 0.45 else "premium" if position > 0.55 else "equilibrium"
        )
    else:
        prev_bars = bars[-40:]
        hi = max(b["h"] for b in prev_bars)
        lo = min(b["l"] for b in prev_bars)
        span = hi - lo or 1.0
        position = (bars[-1]["c"] - lo) / span
        zone = "discount" if position < 0.45 else "premium" if position > 0.55 else "equilibrium"

    highs = [row.get("price") for row in ((external.get("swings") or {}).get("highs") or []) if row.get("price")]
    lows = [row.get("price") for row in ((external.get("swings") or {}).get("lows") or []) if row.get("price")]
    return {
        "bos": bos,
        "choch": choch,
        "mss": mss,
        "fvgs": fvgs,
        "order_block": ob,
        "breaker_blocks": smc.get("breakers") or [],
        "mitigation_blocks": smc.get("mitigation_blocks") or [],
        "liquidity_pools": ict_engine.get("liquidity"),
        "displacement": ict_engine.get("displacement"),
        "liquidity_sweep": sweep,
        "range_position": round(position, 2),
        "zone": zone,
        "swing_high": round(float(highs[-1]), 6) if highs else None,
        "swing_low": round(float(lows[-1]), 6) if lows else None,
        "structure_trend": structure.get("trend"),
        "last_label": structure.get("last_label"),
        "source": validated.get("version"),
        "closed_bars_only": True,
        "lookahead_free": validated.get("lookahead_free", True),
    }


def analyze(symbol: str = "XAUUSD", timeframe: str = "15m", risk: str = "Medium") -> dict[str, Any]:
    info = market.symbol_info(symbol)
    tf = timeframe if timeframe in market.TIMEFRAMES else "15m"
    # Closed bars only, through the same filter the analyzer's snapshot uses: a
    # forming candle is not evidence, and reading one here put the terminal half a
    # bar away from the plan the analyzer quoted from the identical feed.
    bars = snap_mod.closed_bars(market.candles(symbol, tf, 260), tf)
    if len(bars) < 80:
        return {"available": False, "reason": "Not enough real bars for this instrument."}

    # A read computed on a stale series is the failure a trader cannot see in the
    # numbers, so it is checked before anything else and vetoes the read outright.
    fresh = engine_checks.freshness(bars, tf, symbol=symbol)
    dq = decision.assess(
        symbol, tf, bars=bars, now_ms=market.now_ms(), require_quote=cfg.env != "test"
    )

    closes = [b["c"] for b in bars]
    close = closes[-1]
    ema20 = _ema(closes[-80:], 20)
    ema50 = _ema(closes[-160:], 50)
    rsi = _rsi(closes)
    macd, hist = _macd(closes[-160:])
    atr = _atr(bars[-40:]) or abs(close) * 0.002
    validation = market_intel.validate(symbol, tf, bars)
    ict = _ict(symbol, tf, bars, validation=validation)

    htf = engine_checks.higher_timeframe(symbol, tf)

    frames = [f for f in (_frame_read(symbol, t) for t in TF_ORDER) if f]
    bull = sum(1 for f in frames if f.bias == "BUY")
    bear = sum(1 for f in frames if f.bias == "SELL")
    neutral = len(frames) - bull - bear
    mtf_bias = "BUY" if bull > bear else "SELL" if bear > bull else "MIXED"

    # ── votes: every one carries the sentence it will be shown with
    technical: list[dict[str, Any]] = []
    technical.append(
        {
            "label": "Trend (EMA 20/50)",
            "state": "bullish"
            if close > ema20 and ema20 > ema50
            else "bearish"
            if close < ema20 and ema20 < ema50
            else "mixed",
            "value": f"{market.pretty(ema20, info.digits)} / {market.pretty(ema50, info.digits)}",
            "vote": 1.4 if close > ema20 and ema20 > ema50 else -1.4 if close < ema20 and ema20 < ema50 else 0.0,
        }
    )
    technical.append(
        {
            "label": "Momentum (RSI 14)",
            "state": "overbought"
            if rsi > 70
            else "oversold"
            if rsi < 30
            else "bullish"
            if rsi > 52
            else "bearish"
            if rsi < 48
            else "neutral",
            "value": f"{rsi:.1f}",
            "vote": (rsi - 50) / 20.0,
        }
    )
    technical.append(
        {
            "label": "MACD histogram",
            "state": "expanding up" if hist > 0 else "expanding down",
            "value": f"{macd:+.{info.digits}f}",
            "vote": 0.8 if hist > 0 else -0.8,
        }
    )
    technical.append(
        {
            "label": "Volatility (ATR 14)",
            "state": "tradeable" if atr > abs(close) * 0.0003 else "too quiet",
            "value": market.pretty(atr, info.digits),
            "vote": 0.0,
        }
    )

    ict_evidence: list[dict[str, Any]] = [
        {
            "label": "Structure",
            "state": ict["bos"],
            "value": ict["choch"],
            "vote": 1.0 if "bullish" in ict["bos"] else -1.0 if "bearish" in ict["bos"] else 0.0,
        },
        {
            "label": "Liquidity",
            "state": ict["liquidity_sweep"],
            "value": ict["zone"],
            "vote": 0.6 if "above" in ict["liquidity_sweep"] else -0.6 if "below" in ict["liquidity_sweep"] else 0.0,
        },
    ]
    if ict["fvgs"]:
        latest = ict["fvgs"][-1]
        ict_evidence.append(
            {
                "label": "Fair value gap",
                "state": latest["kind"],
                "value": (
                    f"{market.pretty(latest['bottom'], info.digits)} – {market.pretty(latest['top'], info.digits)}"
                ),
                "vote": 0.7 if "bullish" in latest["kind"] else -0.7,
            }
        )
    if ict["order_block"]:
        ob = ict["order_block"]
        ict_evidence.append(
            {
                "label": "Order block",
                "state": ob["kind"],
                "value": f"{market.pretty(ob['bottom'], info.digits)} – {market.pretty(ob['top'], info.digits)}",
                "vote": 0.5 if "bullish" in ob["kind"] else -0.5,
            }
        )

    mtf_evidence: list[dict[str, Any]] = [
        {
            "label": f.timeframe,
            "timeframe": f.timeframe,
            "state": f.bias,
            "value": f"RSI {f.rsi}",
            "vote": f.score / 2.0,
            "note": f.note,
        }
        for f in frames
    ]

    total = sum(float(v["vote"]) for v in technical + ict_evidence + mtf_evidence)
    mtf_aligned = (mtf_bias == "BUY" and bull >= 3) or (mtf_bias == "SELL" and bear >= 3)

    # ── the checklist decides, not the vote sum ──────────────────────────
    # The vote sum proposes a side. The confluence checklist, the timeframe above
    # and the freshness of the bars decide whether that side is allowed to become
    # a read — the discipline the Chart Analyzer already had and this engine did.
    proposed = "BUY" if total > 0 else "SELL"
    confluence_block = engine_checks.confluence(
        direction=proposed,
        close=close,
        ema20=ema20,
        ema50=ema50,
        rsi=rsi,
        hist=hist,
        ict=ict,
        htf=htf,
        atr_pct=atr / close if close else 0.0,
    )
    htf_state = engine_checks.agreement(proposed, htf)

    vetoes: list[str] = []
    if abs(total) < 2.0:
        vetoes.append(
            f"Vote sum {total:+.1f} is below the desk threshold of 2.0 — the lenses are not telling one story."
        )
    if not mtf_aligned:
        vetoes.append(
            f"Multi-timeframe check failed: {bull} buy / {bear} sell / {neutral} neutral, "
            f"so the {proposed.lower()} bias is not confirmed."
        )
    if htf_state == "conflicts":
        vetoes.append(f"The {htf['timeframe']} reads {htf['bias'].lower()} against this {proposed.lower()} read.")
    if not confluence_block["passed"]:
        vetoes.append(
            f"Confluence {confluence_block['met']}/{confluence_block['total']} — the floor is "
            f"{confluence_block['required']}; missing {', '.join(confluence_block['failed'])}."
        )
    if fresh["stale"]:
        vetoes.append(
            f"The last {tf} bar is {fresh['age_bars']} bars old (limit {fresh['limit_minutes']:.0f} min); "
            "the plan below is published at low quality rather than withheld."
        )

    # The vote and the checklist narrate the read; they do not choose the side.
    # Replayed on real bars, a card built from the vote sum with a 1.5xATR stop and
    # a 1.5R first target stopped out on ~60% of fills for ~0R expectancy, and it
    # could print BUY on one bar and SELL on the next. The structural gate is the
    # only version with a measured edge, so it decides direction and levels.
    #
    # One engine decides for every surface: this is the same gate ladder the Chart
    # Analyzer publishes from (``structural.evaluate_any``), so the terminal, the
    # chart and the analyzer cannot disagree about what the plan is.
    # A stale feed has no live price to anchor to — the last close is the honest one.
    live_price = market.quote(symbol, market.now_ms()) if not fresh["stale"] else None
    # The higher timeframe is the real next-timeframe closed series (1h for 15m,
    # 4h for 1h, ...). Same source the engine card and the broadcaster pass, so
    # the gate gives one answer on every surface.
    htf_bars = decision.fetch_htf_bars(info.id, tf) if decision.higher_timeframe(tf) else None
    setup = structural.evaluate_any(
        symbol=info.id, timeframe=tf, bars=bars, digits=info.digits, price=live_price, htf_bars=htf_bars
    )
    if setup.card is None:
        # The floor of the ladder: even with no readable series there is a price and
        # an ATR, and a plan can be sized from those two numbers.
        setup = structural.evaluate_at(price=close, atr=atr, digits=info.digits)
    # Repair against the same anchor the card was built from: passing the last close
    # here would drag a market entry back off the quote the plan is priced at.
    structural_card = setup.card
    setup_card = structural_card

    direction = (setup_card or {}).get("direction") or NO_SETUP
    tier = setup.tier if setup_card else ""
    quality = (setup_card or {}).get("quality") or ("low" if setup_card else "")
    conflicts: list[str] = []
    if setup_card is None:
        vetoes.append(f"No setup: {setup.reason}")
    elif tier and tier != structural.TIER_GATED:
        # Published anyway, but the trader is told which rung this plan came from.
        conflicts.append(
            f"Setup strength: {structural.TIER_LABELS.get(tier, tier)}."
        )
    if fresh["stale"] and setup_card is not None:
        quality = "low"
        conflicts.append(
            f"The last {tf} bar is {fresh['age_bars']} bars old (limit {fresh['limit_minutes']:.0f} min); "
            "the plan is published at low quality rather than withheld."
        )

    if direction != NO_SETUP:
        if direction == "BUY" and rsi > 68:
            conflicts.append(f"RSI {rsi:.1f} is stretched; a long here buys into momentum that is already spent.")
        if direction == "SELL" and rsi < 32:
            conflicts.append(f"RSI {rsi:.1f} is stretched to the downside; the easy part of the move is behind it.")
        if neutral:
            conflicts.append(
                f"{neutral} of {len(frames)} timeframes are neutral, so the higher-timeframe bias is not confirmed."
            )
        opposite = [f for f in frames if f.bias not in (direction, "NEUTRAL")]
        if opposite:
            conflicts.append(
                "Against: " + ", ".join(f"{f.timeframe} reads {f.bias} (RSI {f.rsi})" for f in opposite) + "."
            )
        if ict["zone"] == "premium" and direction == "BUY":
            conflicts.append("Price sits in premium of the recent range; a long pays retail for wholesale liquidity.")
        if ict["zone"] == "discount" and direction == "SELL":
            conflicts.append("Price sits in discount of the recent range; a short sells wholesale into demand.")
    else:
        conflicts.extend(vetoes)
    if not conflicts:
        conflicts.append("No material conflict flagged by the four lenses on this bar.")

    # ── levels: the structural card supplies them, nothing is re-derived ──
    if direction == NO_SETUP or setup_card is None:
        entry = stop = tp1 = tp2 = tp3 = tp4 = tp5 = round(close, info.digits)
        order = {"order_type": "NONE", "entry": entry, "zone": None, "why": "no setup, so no order"}
    else:
        entry = setup_card["entry"]
        stop = setup_card["stop"]
        tp1 = setup_card["tp1"]
        tp2 = setup_card["tp2"]
        if all(setup_card.get(key) is not None for key in ("tp3", "tp4", "tp5")):
            tp3, tp4, tp5 = setup_card["tp3"], setup_card["tp4"], setup_card["tp5"]
        else:
            from app.engines.targets import TP_R, ladder_prices

            _levels = ladder_prices(direction, entry, abs(entry - stop), TP_R)
            tp1, tp2, tp3, tp4, tp5 = (round(value, info.digits) for value in _levels)
        order = {
            # A pullback rung waits at a level; every other rung is filled at price.
            "order_type": str(setup_card.get("order_type") or "MARKET"),
            "entry": entry,
            "zone": None,
            "why": f"{setup_card['trigger']} trigger — {setup_card['trigger_note']}",
        }

    # ── arithmetic audit: a read cannot talk its way past the numbers ────
    # An objection downgrades the plan instead of deleting it, exactly as it does in
    # the Chart Analyzer: one repair, then the plan is published with the objection
    # attached. Withholding is what left the trader with a blank card.
    audit_refused = False
    audit: dict[str, Any]
    if direction == NO_SETUP:
        audit = {"ok": None, "checks": [], "failed": [], "skipped": "the read has no levels to audit"}
    else:
        audit = engine_checks.audit_levels(
            direction=direction,
            entry=entry,
            stop=stop,
            tp1=tp1,
            tp2=tp2,
            tp3=tp3,
            tp4=tp4,
            tp5=tp5,
            price=close,
            atr=atr,
        )
        if not audit["ok"]:
            repaired = structural.repair(
                {
                    "direction": direction,
                    "entry": entry,
                    "stop": stop,
                    "tp1": tp1,
                    "tp2": tp2,
                    "tp3": tp3,
                    "tp4": tp4,
                    "tp5": tp5,
                    "order_type": order["order_type"],
                },
                price=close,
                atr=atr,
                digits=info.digits,
            )
            entry, stop, tp1, tp2 = repaired["entry"], repaired["stop"], repaired["tp1"], repaired["tp2"]
            tp3, tp4, tp5 = repaired["tp3"], repaired["tp4"], repaired["tp5"]
            order["entry"] = entry
            audit = engine_checks.audit_levels(
                direction=direction,
                entry=entry,
                stop=stop,
                tp1=tp1,
                tp2=tp2,
                tp3=tp3,
                tp4=tp4,
                tp5=tp5,
                price=close,
                atr=atr,
            )
            if audit["ok"]:
                conflicts.append("The entry was moved to the price now to satisfy the level audit.")
            else:
                audit_refused = True
                quality = "low"
                failed_checks = audit.get("failed")
                failed_names = (
                    [str(name) for name in failed_checks] if isinstance(failed_checks, list) else []
                )
                conflicts.extend(f"Level check failed: {name}." for name in failed_names)

    score = engine_checks.confidence(
        total=total,
        confluence_block=confluence_block,
        htf_state=htf_state,
        conflicts=len(conflicts),
    )

    reasons: list[str] = []
    if direction != NO_SETUP:
        reasons.append(
            f"{mtf_bias} bias on {bull if mtf_bias == 'BUY' else bear}/{len(frames)} timeframes, "
            f"led by the {max(frames, key=lambda f: abs(f.score)).timeframe}."
        )
        missing = f", missing {', '.join(confluence_block['failed'])}" if confluence_block["failed"] else ""
        reasons.append(
            f"Confluence {confluence_block['met']}/{confluence_block['total']}{missing}; "
            f"the {htf['timeframe']} {htf_state} it."
        )
        reasons.append(f"Structure: {ict['bos']} with price in {ict['zone']} of the recent range.")
        if order["zone"]:
            reasons.append(f"{order['order_type']} at the {order['zone']['kind']}: {order['why']}.")
        elif ict["fvgs"]:
            reasons.append(
                f"An unfilled {ict['fvgs'][-1]['kind'].lower()} sits at "
                f"{market.pretty(ict['fvgs'][-1]['bottom'], info.digits)}–"
                f"{market.pretty(ict['fvgs'][-1]['top'], info.digits)}."
            )
        reasons.append(
            f"{order['why']}. The stop is {market.pretty(abs(entry - stop), info.digits)} away "
            f"({setup_card['stop_atr'] if setup_card else '?'}xATR, behind the swing), "
            f"with a five-target ladder: TP1 {audit.get('rr_tp1')}R, "
            f"TP2 {round(abs(tp2 - entry) / max(abs(entry - stop), 1e-9), 2)}R, "
            f"TP3 {round(abs(tp3 - entry) / max(abs(entry - stop), 1e-9), 2)}R, "
            f"TP4 {round(abs(tp4 - entry) / max(abs(entry - stop), 1e-9), 2)}R, "
            f"TP5 {round(abs(tp5 - entry) / max(abs(entry - stop), 1e-9), 2)}R."
        )
    else:
        reasons.append(
            "A read with no setup is a result: the engine would rather print nothing than a coin flip."
        )
        reasons.extend(
            vetoes
            if vetoes
            else ["The levels failed their own arithmetic, so there is nothing to publish."]
        )

    invalidation = [
        f"A {tf} close beyond {market.pretty(stop, info.digits)} voids the idea.",
        f"RSI crossing back through 50 against the {direction.lower()} removes the momentum leg.",
        "A high-impact release inside the next 30 minutes pauses entries.",
        "Two timeframes flipping bias retires the read until the next candle close.",
    ]

    return {
        "available": True,
        "engine": structural.GATE_ENGINE,
        "engine_version": structural.ENGINE_VERSION,
        "engine_label": structural.ENGINE_LABEL,
        "symbol": info.id,
        "timeframe": tf,
        "digits": info.digits,
        "as_of": bars[-1]["t"],
        "bars": len(bars),
        "decision": {
            "direction": direction,
            "confidence": score,
            "score": round(total, 2),
            "entry": entry,
            "stop": stop,
            "tp1": tp1,
            "tp2": tp2,
            "tp3": tp3,
            "tp4": tp4,
            "tp5": tp5,
            "rr": round(abs(tp5 - entry) / max(abs(entry - stop), 1e-9), 2),
            "rr_tp1": round(abs(tp1 - entry) / max(abs(entry - stop), 1e-9), 2),
            "rr_tp2": round(abs(tp2 - entry) / max(abs(entry - stop), 1e-9), 2),
            "rr_tp3": round(abs(tp3 - entry) / max(abs(entry - stop), 1e-9), 2),
            "rr_tp4": round(abs(tp4 - entry) / max(abs(entry - stop), 1e-9), 2),
            "rr_tp5": round(abs(tp5 - entry) / max(abs(entry - stop), 1e-9), 2),
            "atr": round(atr, info.digits),
            "order_type": order["order_type"],
            "entry_zone": order["zone"],
            "proposed": proposed,
            # Which rung of the shared gate ladder built this plan, and how strong it
            # is. The same three fields on the Chart Analyzer payload.
            "tier": tier or None,
            "tier_label": structural.TIER_LABELS.get(tier) if tier else None,
            "engine": structural.GATE_ENGINE,
            "engine_version": structural.ENGINE_VERSION,
            "engine_label": structural.ENGINE_LABEL,
            "strength": (setup_card or {}).get("strength"),
            "grade": (setup_card or {}).get("grade"),
            "trade_ready": (setup_card or {}).get("trade_ready"),
            "strength_factors": (setup_card or {}).get("strength_factors") or [],
            "warnings": (setup_card or {}).get("warnings") or [],
            "extension_atr": (setup_card or {}).get("extension_atr"),
            "rsi14": (setup_card or {}).get("rsi14"),
            "adx14": (setup_card or {}).get("adx14"),
            "htf_strength": (setup_card or {}).get("htf_strength"),
            "atr_ratio": (setup_card or {}).get("atr_ratio"),
            "fresh_cross": (setup_card or {}).get("fresh_cross"),
            "structure_aligned": (setup_card or {}).get("structure_aligned"),
            "quality": "low" if (not dq["usable"] or quality == "low") else (quality or None),
            "audit_refused": audit_refused,
        },
        "main_reasons": reasons,
        "technical": technical,
        "ict": {"summary": ict_evidence, "raw": ict},
        "technical_validation": validation,
        "mtf": mtf_evidence,
        "mtf_bias": mtf_bias,
        "setup": {
            "available": setup.found,
            "tier": tier or None,
            "tier_label": structural.TIER_LABELS.get(tier) if tier else None,
            "quality": quality or None,
            "reason": setup.reason or None,
            "trigger": (structural_card or {}).get("trigger"),
            "trigger_note": (structural_card or {}).get("trigger_note"),
            "stop_atr": (structural_card or {}).get("stop_atr"),
            "htf_trend": (structural_card or {}).get("htf_trend"),
            "swing": (structural_card or {}).get("swing"),
            "kind": "TRADE_NOW" if setup_card else "NO_SETUP",
        },
        "htf": {**htf, "agreement": htf_state},
        "confluence": confluence_block,
        "audit": audit,
        "data_quality": dq,
        "freshness": fresh,
        "conflicts": conflicts,
        "invalidation": invalidation,
        "sources": {
            "provider": "live feed",
            "timeframes": [f.timeframe for f in frames],
            "engine": "sabay-reasoning/2.0",
        },
        "computed_at": int(datetime.now(tz=UTC).timestamp() * 1000),
    }


def markers_from_calendar(events: Iterable[dict[str, Any]], from_ms: int, to_ms: int) -> list[dict[str, Any]]:
    """Chart markers for calendar events inside the visible window."""
    out = []
    for e in events:
        ts = e.get("ts")
        if not ts or not (from_ms <= ts <= to_ms):
            continue
        impact = (e.get("impact") or "").lower()
        if impact not in ("high", "medium"):
            continue
        out.append(
            {
                "t": ts,
                "text": e.get("short") or (e.get("title") or "")[:12],
                "impact": impact,
                "currency": e.get("country"),
                "title": e.get("title"),
            }
        )
    return out
