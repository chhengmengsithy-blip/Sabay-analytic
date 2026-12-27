"""Deterministic ICT/SMC geometry for the chart.

The chat model is good at prose and bad at arithmetic: asked to draw a BOS it
returns a single price, and asked for an order block it returns the whole
impulse candle. Both land in the wrong place on the chart.

So the geometry is computed here, from the bars the client sent and the engine's
own annotations, and the model is only allowed to *choose* which of the
computed items to show. Every number that reaches the chart is therefore a real
number from a real bar.
"""

from __future__ import annotations

import re
from typing import Any, cast

# How far back the geometry looks, in bars.
_LOOKBACK = 160


def _bars(chart: dict[str, Any]) -> list[dict[str, float]]:
    """Normalize the client's bar payload (objects or compact arrays)."""
    out: list[dict[str, float]] = []
    for row in chart.get("recent_bars") or []:
        if isinstance(row, dict):
            t = row.get("t", row.get("time"))
            o = row.get("o", row.get("open"))
            h = row.get("h", row.get("high"))
            low = row.get("l", row.get("low"))
            c = row.get("c", row.get("close"))
            try:
                out.append(
                    {
                        "t": float(cast(float, t)),
                        "o": float(cast(float, o)),
                        "h": float(cast(float, h)),
                        "l": float(cast(float, low)),
                        "c": float(cast(float, c)),
                    }
                )
            except (TypeError, ValueError):
                continue
        elif isinstance(row, (list, tuple)) and len(row) >= 5:
            try:
                out.append(
                    {
                        "t": float(row[0]),
                        "o": float(row[1]),
                        "h": float(row[2]),
                        "l": float(row[3]),
                        "c": float(row[4]),
                    }
                )
            except (TypeError, ValueError):
                continue
    out.sort(key=lambda bar: bar["t"])
    return out[-_LOOKBACK:]


def _swings(bars: list[dict[str, float]]) -> list[dict[str, Any]]:
    """Fractal swing highs and lows: a bar that dominates its neighbours."""
    found: list[dict[str, Any]] = []
    window = 2
    for i in range(window, len(bars) - window):
        bar = bars[i]
        high = (
            bar["h"] >= bars[i - 1]["h"]
            and bar["h"] >= bars[i + 1]["h"]
            and (bar["h"] > bars[i - 1]["h"] or bar["h"] > bars[i + 1]["h"])
            and bar["h"] >= bars[i - 2]["h"]
            and bar["h"] >= bars[i + 2]["h"]
        )
        low = (
            bar["l"] <= bars[i - 1]["l"]
            and bar["l"] <= bars[i + 1]["l"]
            and (bar["l"] < bars[i - 1]["l"] or bar["l"] < bars[i + 1]["l"])
            and bar["l"] <= bars[i - 2]["l"]
            and bar["l"] <= bars[i + 2]["l"]
        )
        if high:
            found.append({"t": bar["t"], "price": bar["h"], "kind": "high"})
        if low:
            found.append({"t": bar["t"], "price": bar["l"], "kind": "low"})
    return found


def _unswept(bars: list[dict[str, float]], swing: dict[str, Any]) -> bool:
    """True when no later bar traded beyond the swing level."""
    is_high = swing["kind"] == "high"
    for bar in bars:
        if bar["t"] <= swing["t"]:
            continue
        if is_high and bar["h"] > swing["price"]:
            return False
        if not is_high and bar["l"] < swing["price"]:
            return False
    return True


def _bar_liquidity(
    bars: list[dict[str, float]],
    swings: list[dict[str, Any]],
    last_price: float,
) -> list[dict[str, Any]]:
    """Liquidity levels read from the bars themselves.

    Equal highs/lows are pools resting above or below price. Only swings that
    have not been traded through yet count: a swept level is history.
    """
    if not swings:
        return []
    tolerance = max(last_price * 0.0012, 0.0)
    out: list[dict[str, Any]] = []

    def clusters(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
        ordered = sorted(points, key=lambda s: s["t"])
        used: set[int] = set()
        found: list[dict[str, Any]] = []
        for i, point in enumerate(ordered):
            if i in used:
                continue
            group = [point]
            used.add(i)
            for j in range(i + 1, len(ordered)):
                if j in used:
                    continue
                if abs(ordered[j]["price"] - point["price"]) <= tolerance:
                    group.append(ordered[j])
                    used.add(j)
            if len(group) >= 2:
                found.append(max(group, key=lambda s: s["t"]))
        return found

    highs = [s for s in swings if s["kind"] == "high"]
    lows = [s for s in swings if s["kind"] == "low"]
    for anchor in clusters(highs):
        if _unswept(bars, anchor) and anchor["price"] > last_price:
            out.append(
                {
                    "type": "liq",
                    "label": "EQH",
                    "color": "warn",
                    "price": _round(anchor["price"]),
                }
            )
    for anchor in clusters(lows):
        if _unswept(bars, anchor) and anchor["price"] < last_price:
            out.append(
                {
                    "type": "liq",
                    "label": "EQL",
                    "color": "info",
                    "price": _round(anchor["price"]),
                }
            )

    # The untouched swing high and low nearest to price: the next pools that
    # matter even when no equal pair exists.
    untouched_highs = [s for s in highs if _unswept(bars, s) and s["price"] > last_price]
    untouched_lows = [s for s in lows if _unswept(bars, s) and s["price"] < last_price]
    if untouched_highs:
        nearest = min(untouched_highs, key=lambda s: s["price"] - last_price)
        if not any(abs(float(item["price"]) - nearest["price"]) <= tolerance for item in out):
            out.append(
                {
                    "type": "liq",
                    "label": "BSL",
                    "color": "warn",
                    "price": _round(nearest["price"]),
                }
            )
    if untouched_lows:
        nearest = max(untouched_lows, key=lambda s: s["price"])
        if not any(abs(float(item["price"]) - nearest["price"]) <= tolerance for item in out):
            out.append(
                {
                    "type": "liq",
                    "label": "SSL",
                    "color": "info",
                    "price": _round(nearest["price"]),
                }
            )
    return out


def _key_levels(swings: list[dict[str, Any]], last_price: float) -> list[dict[str, Any]]:
    """Nearest support and resistance levels from recent swings."""
    if not swings:
        return []
    highs = sorted(
        [s for s in swings if s["kind"] == "high" and s["price"] > last_price],
        key=lambda s: s["t"],
        reverse=True,
    )
    lows = sorted(
        [s for s in swings if s["kind"] == "low" and s["price"] < last_price],
        key=lambda s: s["t"],
        reverse=True,
    )
    # The two latest of each, deduplicated by proximity, so the chart shows a
    # clean pair of levels instead of every old swing.
    out: list[dict[str, Any]] = []
    for kind, points, color, label in (
        ("resistance", highs, "bear", "Resistance"),
        ("support", lows, "bull", "Support"),
    ):
        kept: list[float] = []
        for point in points:
            price = float(point["price"])
            if any(abs(price - other) <= max(last_price * 0.0012, 0.0) for other in kept):
                continue
            kept.append(price)
            out.append(
                {
                    "type": "hline",
                    "label": f"{label} {len(kept)}",
                    "color": color,
                    "price": _round(price),
                    "time": int(point["t"]),
                    "kind": kind,
                }
            )
            if len(kept) >= 2:
                break
    return out


def _trendlines(bars: list[dict[str, float]], swings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The two most recent swing lows/highs joined into a trendline."""
    if len(bars) < 8 or not swings:
        return []
    out: list[dict[str, Any]] = []
    for kind, color, label in (("low", "bull", "Trendline"), ("high", "bear", "Trendline")):
        points = sorted([s for s in swings if s["kind"] == kind], key=lambda s: s["t"])
        if len(points) < 2:
            continue
        first, second = points[-2], points[-1]
        if first["t"] == second["t"]:
            continue
        out.append(
            {
                "type": "trendline",
                "label": label,
                "color": color,
                "start": {"time": int(first["t"]), "price": _round(first["price"])},
                "end": {"time": int(second["t"]), "price": _round(second["price"])},
                "extend": True,
            }
        )
    return out


def _fib_drawing(
    bars: list[dict[str, float]],
    swings: list[dict[str, Any]],
    last_t: float,
) -> dict[str, Any] | None:
    """Fib retracement of the most recent leg between a real low and high."""
    if not bars or not swings:
        return None
    highs = [s for s in swings if s["kind"] == "high"]
    lows = [s for s in swings if s["kind"] == "low"]
    if not highs or not lows:
        return None
    recent_high = max(highs, key=lambda s: s["t"])
    recent_low = max(lows, key=lambda s: s["t"])
    if recent_high["price"] <= recent_low["price"]:
        return None
    if recent_high["t"] >= recent_low["t"]:
        # An up leg from low to high: 0% at the high, 100% at the low.
        start, end = recent_low, recent_high
    else:
        # A down leg from high to low: 0% at the low, 100% at the high.
        start, end = recent_high, recent_low
    last_time = int(last_t) if last_t else int(bars[-1]["t"])
    return {
        "type": "fib",
        "label": "Fib",
        "color": "accent",
        "start": {"time": int(start["t"]), "price": _round(start["price"])},
        "end": {"time": max(last_time, int(start["t"])), "price": _round(end["price"])},
    }


def _range_drawings(bars: list[dict[str, float]], last_t: float) -> list[dict[str, Any]]:
    """Premium/discount split of the recent range with the 50% equilibrium."""
    if len(bars) < 10:
        return []
    window = bars[-60:]
    high = max(bar["h"] for bar in window)
    low = min(bar["l"] for bar in window)
    if high <= low:
        return []
    eq = (high + low) / 2.0
    start_t = int(window[0]["t"])
    end_t = int(last_t)
    return [
        {
            "type": "rect",
            "label": "Premium",
            "color": "bear",
            "start": {"time": start_t, "price": _round(high)},
            "end": {"time": end_t, "price": _round(eq)},
        },
        {
            "type": "rect",
            "label": "Discount",
            "color": "bull",
            "start": {"time": start_t, "price": _round(eq)},
            "end": {"time": end_t, "price": _round(low)},
        },
        {
            "type": "hline",
            "label": "EQ 50%",
            "color": "accent",
            "price": _round(eq),
        },
    ]


def _structure_from_bars(bars: list[dict[str, float]]) -> list[dict[str, Any]]:
    """Detect the market structure from the bars.

    A close above the last unbroken swing high is a bullish break; a close
    below the last unbroken swing low is a bearish one. Each level breaks once:
    the swing that set it is consumed, so the next break needs a new swing.
    A break in the direction of the trend continues it; a break against it
    changes the character of the market.
    """
    swings = _swings(bars)
    if not swings:
        return []
    breaks: list[dict[str, Any]] = []
    trend = 0
    # Structure is read from the swings that formed since the last break: a
    # break consumes the level it took out, and the next event is measured
    # against the swings that came after it.
    since = bars[0]["t"]
    pending_high: dict[str, Any] | None = None
    pending_low: dict[str, Any] | None = None
    for bar in bars:
        # The most recent swing of each kind that formed since the last break.
        if pending_high is None:
            earlier = [s for s in swings if s["kind"] == "high" and since <= s["t"] <= bar["t"]]
            pending_high = max(earlier, key=lambda s: s["t"]) if earlier else None
        if pending_low is None:
            earlier = [s for s in swings if s["kind"] == "low" and since <= s["t"] <= bar["t"]]
            pending_low = max(earlier, key=lambda s: s["t"]) if earlier else None

        bullish = pending_high is not None and bar["c"] > pending_high["price"]
        bearish = pending_low is not None and bar["c"] < pending_low["price"]
        if bullish == bearish:
            # Both sides broken on one bar: treat it as a range, not a trend.
            continue
        anchor = pending_high if bullish else pending_low
        if anchor is None:
            continue
        continues_trend = trend == 0 or (bullish and trend > 0) or (not bullish and trend < 0)
        label = "BOS" if continues_trend else "CHoCH"
        breaks.append(
            {
                "type": "choch" if label == "CHoCH" else "bos",
                "label": label,
                "color": "bull" if bullish else "bear",
                "start": {"time": int(anchor["t"]), "price": _round(anchor["price"])},
                "end": {"time": int(bar["t"]), "price": _round(bar["c"])},
            }
        )
        # The level is spent: the next break is measured against the swings
        # that formed after this one.
        since = bar["t"]
        pending_high = None
        pending_low = None
        trend = 1 if bullish else -1
    return breaks


def _engine_lines(chart: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for line in chart.get("ict_lines") or []:
        if not isinstance(line, dict):
            continue
        out.append(
            {
                "kind": str(line.get("kind") or "").strip().lower(),
                "price": line.get("price"),
                "at_ms": line.get("at_ms"),
                "label": line.get("label"),
                "side": line.get("side"),
            }
        )
    return out


def _engine_zones(chart: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for zone in chart.get("ict_zones") or []:
        if not isinstance(zone, dict):
            continue
        out.append(
            {
                "group": str(zone.get("group") or "").strip().lower(),
                "direction": zone.get("direction"),
                "low": zone.get("low"),
                "high": zone.get("high"),
                "from_ms": zone.get("from_ms"),
                "to_ms": zone.get("to_ms"),
                "label": zone.get("label"),
            }
        )
    return out


def _direction_color(direction: Any) -> str:
    text = str(direction or "").strip().lower()
    if text in ("bull", "bullish", "long", "buy", "up", "bullish_break"):
        return "bull"
    if text in ("bear", "bearish", "short", "sell", "down", "bearish_break"):
        return "bear"
    if text in ("sell_side", "sell side", "bsl", "sell_side_liquidity"):
        return "bear"
    if text in ("buy_side", "buy side", "ssl", "buy_side_liquidity"):
        return "bull"
    return "accent"


def _zone_kind(group: str) -> str | None:
    if group in ("fvg", "fair_value_gap", "fair value gap"):
        return "fvg"
    if group in ("order_block", "orderblock", "order block", "ob"):
        return "ob"
    return None


def _round(value: float) -> float:
    return round(value, 6)


def compute_ict(chart: dict[str, Any]) -> dict[str, Any]:
    """Everything the chart needs, computed from real bars.

    Returns ``structure`` (BOS/CHoCH segments between two candles), ``liquidity``
    (sweep levels), ``zones`` (FVG/OB boxes) and a ``position`` candidate.
    """
    bars = _bars(chart)
    if len(bars) < 6:
        return {
            "structure": [],
            "liquidity": [],
            "zones": [],
            "levels": [],
            "trendlines": [],
            "fib": None,
            "range": [],
            "position": None,
            "positions": {},
            "spot": None,
            "last_bar_time": None,
        }

    swings = _swings(bars)
    lines = _engine_lines(chart)
    zones = _engine_zones(chart)
    last = bars[-1]
    last_t = last["t"]

    # ── Structure breaks: a segment from the swing that set the level to the
    #    bar that broke it. The bars are the source of truth; the engine's
    #    lines refine the label and the colour.
    structure: list[dict[str, Any]] = _structure_from_bars(bars)

    for line in lines:
        kind = line["kind"]
        if kind not in ("bos", "choch", "mss", "break_of_structure", "change_of_character"):
            continue
        price = line.get("price")
        at_ms = line.get("at_ms")
        if price is None or at_ms is None:
            continue
        price = float(price)
        at_ms = float(at_ms)
        level_swings = [swing for swing in swings if swing["t"] <= at_ms]
        if not level_swings:
            continue
        tolerance = max(1.0, price * 0.0015)
        matching = [swing for swing in level_swings if abs(swing["price"] - price) <= tolerance]
        anchor = None
        if matching:
            anchor = max(matching, key=lambda swing: swing["t"])
        else:
            nearest = min(level_swings, key=lambda swing: abs(swing["price"] - price))
            if abs(nearest["price"] - price) <= max(3.0, price * 0.005):
                anchor = nearest
        if anchor is None:
            continue
        side = line.get("side")
        color = _direction_color(side)
        if color == "accent":
            color = "bull" if price > anchor["price"] else "bear"
        label = "CHoCH" if kind in ("choch", "change_of_character") else "BOS"
        if kind == "mss":
            label = "MSS"
        segment = {
            "type": "bos" if label == "BOS" else ("choch" if label == "CHoCH" else "mss"),
            "label": label,
            "color": color,
            "start": {"time": int(anchor["t"]), "price": _round(anchor["price"])},
            "end": {"time": int(at_ms), "price": _round(price)},
        }
        # Prefer the engine's reading when it describes the same break.
        replaced = False
        for index, existing in enumerate(structure):
            if abs(existing["end"]["price"] - price) <= tolerance and existing["end"]["time"] == int(at_ms):
                structure[index] = segment
                replaced = True
                break
        if not replaced:
            structure.append(segment)

    # The swings that matter for a trade: the most recent high and the most
    # recent low. The oldest ones are history, not the level price will meet.
    recent_highs = [s for s in swings if s["kind"] == "high"]
    recent_lows = [s for s in swings if s["kind"] == "low"]
    last_swing_high = (
        max(recent_highs, key=lambda s: s["t"])["price"] if recent_highs else last["h"]
    )
    last_swing_low = (
        max(recent_lows, key=lambda s: s["t"])["price"] if recent_lows else last["l"]
    )

    # ── Liquidity: the sweeps the engine recorded, plus the untouched extremes.
    liquidity: list[dict[str, Any]] = []
    for line in lines:
        if line["kind"] not in ("sweep", "liquidity", "liq", "sweep_sell_side", "sweep_buy_side"):
            continue
        price = line.get("price")
        if price is None:
            continue
        liquidity.append(
            {
                "type": "liq",
                "label": line.get("label") or "LIQ",
                "color": _direction_color(line.get("side")) if line.get("side") else "warn",
                "price": _round(float(price)),
            }
        )
    if liquidity and len(liquidity) > 4:
        liquidity = liquidity[-4:]

    # ── Zones: fair value gaps from the bars (the three-candle imbalance) and
    #    order blocks from the last opposite candle before an impulse that took
    #    a swing.
    #
    # A gap only counts as a fair value gap when it is wide enough to matter:
    # a hair-thin hole between two candles is noise, not an imbalance the
    # market left behind.
    span = max((bar["h"] - bar["l"]) for bar in bars[-40:])
    min_gap = max(span * 0.25, 0.0)
    out_zones: list[dict[str, Any]] = []
    for i in range(1, len(bars) - 1):
        prev, cur, nxt = bars[i - 1], bars[i], bars[i + 1]
        # A bullish FVG is a gap between the high of candle 1 and the low of
        # candle 3: the middle candle is the imbalance.
        if nxt["l"] - prev["h"] >= min_gap:
            out_zones.append(
                {
                    "type": "fvg",
                    "label": "Bull FVG",
                    "color": "bull",
                    "start": {"time": int(cur["t"]), "price": _round(prev["h"])},
                    "end": {"time": int(last_t), "price": _round(nxt["l"])},
                }
            )
        elif prev["l"] - nxt["h"] >= min_gap:
            out_zones.append(
                {
                    "type": "fvg",
                    "label": "Bear FVG",
                    "color": "bear",
                    "start": {"time": int(cur["t"]), "price": _round(nxt["h"])},
                    "end": {"time": int(last_t), "price": _round(prev["l"])},
                }
            )

    # Order blocks: the last down candle before an up impulse that took the
    # swing high standing at that time (and the mirror image). Only the most
    # recent block of each direction is kept.
    candidates: list[dict[str, Any]] = []
    for i in range(2, len(bars) - 1):
        impulse = bars[i]
        prior = [s for s in swings if s["t"] <= impulse["t"]]
        highs = [s for s in prior if s["kind"] == "high"]
        lows = [s for s in prior if s["kind"] == "low"]
        broke_high = bool(highs) and impulse["c"] > max(highs, key=lambda s: s["t"])["price"]
        broke_low = bool(lows) and impulse["c"] < max(lows, key=lambda s: s["t"])["price"]
        if not (broke_high or broke_low):
            continue
        want_up = broke_high
        for j in range(i - 1, 0, -1):
            candle = bars[j]
            is_down = candle["c"] < candle["o"]
            is_up = candle["c"] > candle["o"]
            if (want_up and is_down) or (not want_up and is_up):
                candidates.append(
                    {
                        "type": "ob",
                        "label": "Bull OB" if want_up else "Bear OB",
                        "color": "bull" if want_up else "bear",
                        "start": {"time": int(candle["t"]), "price": _round(candle["l"])},
                        "end": {"time": int(last_t), "price": _round(candle["h"])},
                    }
                )
                break
    for color in ("bull", "bear"):
        matching = [item for item in candidates if item["color"] == color]
        if matching:
            out_zones.append(matching[-1])

    # The engine's own zones carry the cleanest geometry when they exist, but
    # only when they are not already on the chart as a computed zone.
    for zone in zones:
        kind = _zone_kind(zone["group"])
        if kind is None:
            continue
        low, high = zone.get("low"), zone.get("high")
        if low is None or high is None:
            continue
        low_f, high_f = float(low), float(high)
        box_low, box_high = (low_f, high_f) if low_f <= high_f else (high_f, low_f)
        if any(
            item["type"] == kind
            and min(item["start"]["price"], item["end"]["price"]) <= box_high + 1.0
            and max(item["start"]["price"], item["end"]["price"]) >= box_low - 1.0
            for item in out_zones
        ):
            continue
        color = _direction_color(zone.get("direction"))
        if color == "accent":
            color = "bull" if (low_f + high_f) / 2 < last["c"] else "bear"
        out_zones.append(
            {
                "type": kind,
                "label": zone.get("label") or ("Bull FVG" if color == "bull" else "Bear FVG"),
                "color": color,
                "start": {"time": int(zone.get("from_ms") or last_t), "price": _round(box_high)},
                "end": {"time": int(zone.get("to_ms") or last_t), "price": _round(box_low)},
            }
        )

    out_zones = out_zones[-8:]

    # Liquidity that exists in the bars even when the engine recorded none:
    # equal highs/lows and the untouched pools above and below price.
    bar_liquidity = _bar_liquidity(bars, swings, last["c"])
    if bar_liquidity:
        known = [
            float(item["price"])
            for item in liquidity
            if isinstance(item.get("price"), (int, float))
        ]
        tolerance = max(last["c"] * 0.0012, 0.0)
        liquidity.extend(
            item
            for item in bar_liquidity
            if not any(abs(float(item["price"]) - price) <= tolerance for price in known)
        )
        if len(liquidity) > 6:
            liquidity = liquidity[-6:]

    # The same break can be reported twice (once by the bars, once by the
    # engine). Keep one of each.
    unique: list[dict[str, Any]] = []
    for segment in structure:
        duplicate = False
        for existing in unique:
            if segment["label"] != existing["label"]:
                continue
            end = cast(dict[str, Any], segment["end"])
            other = cast(dict[str, Any], existing["end"])
            if end["time"] == other["time"] and abs(float(end["price"]) - float(other["price"])) <= 1.0:
                duplicate = True
                break
        if duplicate:
            continue
        unique.append(segment)
    structure = unique[-8:]

    # ── Position: entry at the close, stop beyond the last swing, targets at
    #    the opposing swing and a measured move. Both directions are computed so
    #    the model can pick the side while the levels stay real.
    entry = last["c"]
    # A stop has to clear the swing it protects, not sit inside the last bar.
    buffer = max(0.5, (last["h"] - last["l"]) * 0.25)
    long_stop = min(min(last_swing_low, last["l"]), entry - buffer) - buffer
    short_stop = max(max(last_swing_high, last["h"]), entry + buffer) + buffer
    long_tp1 = max(last_swing_high, entry + buffer)
    short_tp1 = min(last_swing_low, entry - buffer)
    positions = {
        "LONG": {
            "type": "position",
            "side": "LONG",
            "entry": _round(entry),
            "stop": _round(long_stop),
            "tp1": _round(long_tp1),
            "tp2": _round(long_tp1 + (entry - long_stop)),
            "label": "Long setup",
        },
        "SHORT": {
            "type": "position",
            "side": "SHORT",
            "entry": _round(entry),
            "stop": _round(short_stop),
            "tp1": _round(short_tp1),
            "tp2": _round(short_tp1 - (short_stop - entry)),
            "label": "Short setup",
        },
    }
    bullish = last["c"] >= last_swing_low and last["c"] > last["o"]
    position = positions["LONG" if bullish else "SHORT"]

    return {
        "structure": structure[-8:],
        "liquidity": liquidity,
        "zones": out_zones,
        "levels": _key_levels(swings, last["c"]),
        "trendlines": _trendlines(bars, swings),
        "fib": _fib_drawing(bars, swings, last_t),
        "range": _range_drawings(bars, last_t),
        "position": position,
        "positions": positions,
        "spot": _round(last["c"]),
        "last_bar_time": int(last_t),
    }


def _close_to(a: float, b: float, tolerance: float) -> bool:
    return abs(a - b) <= max(tolerance, abs(b) * 0.0015)


def apply_geometry(drawings: list[dict[str, Any]], chart: dict[str, Any]) -> list[dict[str, Any]]:
    """Repair the model's drawings against the computed geometry.

    The model decides *what* to show; the numbers come from here. A BOS the
    model drew as a bare price is replaced by the real segment, an FVG or OB
    without timestamps gets the real box, and a LIQ takes the engine's colour.
    """
    geometry = compute_ict(chart)
    structure = geometry["structure"]
    zones = geometry["zones"]
    liquidity = geometry["liquidity"]

    out: list[dict[str, Any]] = []
    for drawing in drawings:
        kind = drawing.get("type")
        if kind == "position":
            # The trade is the point of the request: its levels always come
            # from the bars, never from the model.
            out.append({**drawing, **_repair_position(drawing, geometry.get("positions") or {})})
            continue
        if kind in ("bos", "choch", "mss"):
            has_segment = (
                drawing.get("start", {}).get("time") is not None
                and drawing.get("end", {}).get("time") is not None
            )
            price = drawing.get("price")
            match = None
            if price is not None:
                for item in structure:
                    if item["type"] != kind:
                        continue
                    if _close_to(float(item["end"]["price"]), float(price), 1.0):
                        match = item
                        break
            if match is None and structure:
                same = [item for item in structure if item["type"] == kind]
                match = same[0] if same else None
            if match is not None:
                merged = {**drawing, **match}
                merged.pop("price", None)
                out.append(merged)
                continue
            if has_segment:
                out.append(drawing)
            continue
        if kind in ("fvg", "ob"):
            price = drawing.get("price")
            low = drawing.get("start", {}).get("price")
            high = drawing.get("end", {}).get("price")
            if low is not None and high is not None:
                low, high = (low, high) if low <= high else (high, low)
            model_low = low if low is not None else price
            model_high = high if high is not None else price
            match = None
            for item in zones:
                if item["type"] != kind:
                    continue
                box_low = min(item["start"]["price"], item["end"]["price"])
                box_high = max(item["start"]["price"], item["end"]["price"])
                if model_low is None or model_high is None:
                    continue
                # Overlap is enough: the model names the zone, the chart supplies
                # its exact edges and its span in time.
                overlap = min(box_high, float(model_high)) - max(box_low, float(model_low))
                if overlap > -1.5:
                    match = item
                    break
            if match is None:
                same = [item for item in zones if item["type"] == kind]
                match = same[-1] if same else None
            if match is not None:
                out.append({**drawing, **match})
                continue
            out.append(drawing)
            continue
        if kind == "liq" and drawing.get("price") is not None:
            match = None
            for item in liquidity:
                if _close_to(float(item["price"]), float(drawing["price"]), 1.0):
                    match = item
                    break
            if match is not None:
                out.append({**drawing, "color": match["color"], "label": drawing.get("label") or match["label"]})
                continue
            out.append(drawing)
            continue
        out.append(drawing)
    return out


_DRAW_INTENT = re.compile(
    r"\b(draw|plot|mark|show|annotate|highlight|add|map)\b|\b(diagram|map out)\b",
    re.IGNORECASE,
)
_CONCEPT_WORDS = re.compile(
    r"\b(what is|what are|what does|explain|meaning of|how does|why is|teach)\b",
    re.IGNORECASE,
)


def wants_drawings(question: str) -> bool:
    """Did the user ask for something on the chart?

    A question that only asks what a concept is stays a lesson, even when it
    mentions the chart. Merely mentioning the word "chart" ("why is the chart
    red?") is not a drawing request.
    """
    text = question or ""
    if not _DRAW_INTENT.search(text):
        return False
    # A question that only asks what a concept is stays a lesson.
    asks_for_a_lesson = _CONCEPT_WORDS.search(text) and not re.search(
        r"\b(draw|plot|mark|annotate|add|map)\b", text, re.IGNORECASE
    )
    return not asks_for_a_lesson


def _names_concept(question: str) -> bool:
    """True when the question names a drawable concept, even if nothing drew."""
    return bool(
        _CONCEPT_TERMS.search(question or "")
    )


_CONCEPT_TERMS = re.compile(
    r"(?<![a-z0-9])(liq|liquidity|sweep|sweeps|pool|pools|eqh|eql|bsl|ssl|"
    r"bos|choch|choc|mss|fvg|fvgs|ob|obs|order block|order blocks|"
    r"supply|demand|"
    r"level|levels|support|resistance|s/r|"
    r"trendline|trendlines|trend line|trend lines|channel|channels|diagonal|"
    r"fib|fibs|fibonacci|retracement|ote|"
    r"range|ranges|premium|discount|equilibrium)(?![a-z0-9])",
    re.IGNORECASE,
)


def build_ict_drawings(
    question: str,
    chart: dict[str, Any],
    *,
    force: bool = False,
) -> list[dict[str, Any]]:
    """The ICT layout the user asked for, computed from the bars.

    The model picks the words; this decides the geometry. That is why a BOS
    lands on the two candles it connects and an OB lands on the candle it came
    from, instead of wherever the model felt like putting them.

    ``force`` skips the "did the user ask for a drawing?" check: the model
    already answered that question with its intent list.
    """
    if not force and not wants_drawings(question):
        return []
    geometry = compute_ict(chart)
    text = (question or "").lower()
    out: list[dict[str, Any]] = []

    def asked(*words: str) -> bool:
        # Whole-word matching: "trendline" must not trigger "trend" (BOS),
        # and "levels" must not be mistaken for another concept by substring.
        return any(
            re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", text) for word in words
        )

    # Which side, if any, the user wants. Decided first: a request for a
    # trade is not a request for the whole wall of levels.
    wants_long = asked("long", "buy")
    wants_short = asked("short", "sell")

    if asked(
        "liq", "liquidity", "sweep", "sweeps", "pool", "pools",
        "eqh", "eql", "equal high", "equal highs", "equal low", "equal lows", "bsl", "ssl",
    ):
        out.extend(geometry["liquidity"])
    if asked("bos", "break of structure", "trend", "trends"):
        out.extend(item for item in geometry["structure"] if item["label"] == "BOS")
    if asked("choch", "choc", "change of character"):
        out.extend(item for item in geometry["structure"] if item["label"] == "CHoCH")
    if asked("mss", "market structure shift"):
        out.extend(item for item in geometry["structure"] if item["label"] == "MSS")
    if asked("fvg", "fvgs", "fair value gap", "fair value gaps", "imbalance", "imbalances"):
        out.extend(item for item in geometry["zones"] if item["type"] == "fvg")
    if asked("ob", "obs", "order block", "order blocks", "orderblock", "orderblocks", "supply", "demand"):
        out.extend(item for item in geometry["zones"] if item["type"] == "ob")
    if asked("level", "levels", "key level", "key levels", "support", "resistance", "s/r", "sr level"):
        out.extend(geometry["levels"])
    if asked("trendline", "trendlines", "trend line", "trend lines", "channel", "channels", "diagonal"):
        out.extend(geometry["trendlines"])
    if asked("fib", "fibs", "fibonacci", "retracement", "ote") and geometry.get("fib"):
        out.append(geometry["fib"])
    if asked("range", "ranges", "premium", "discount", "equilibrium", "eq 50"):
        out.extend(geometry["range"])

    # "Draw the setup" means the whole layout — but only when the user did not
    # name a side. "A long setup" wants the trade and the structure it sits on,
    # not every zone on the chart. "ICT/SMC/everything" asks for the full
    # layout even when specific concepts were also named ("analyze the chart:
    # structure, levels and zones").
    wants_full = not (wants_long or wants_short) and (
        asked("ict", "smc", "everything", "full")
        or (not out and asked("setup", "structure"))
    )
    if wants_full:
        out = [
            *geometry["structure"],
            *geometry["liquidity"],
            *geometry["zones"],
            *geometry["levels"],
            *geometry["trendlines"],
            *out,
        ]
        seen_keys: set[tuple[Any, ...]] = set()
        unique_items: list[dict[str, Any]] = []
        for item in out:
            key = (
                item.get("type"),
                item.get("label"),
                item.get("price"),
                (item.get("start") or {}).get("time"),
                (item.get("end") or {}).get("time"),
                item.get("side"),
            )
            if key in seen_keys:
                continue
            seen_keys.add(key)
            unique_items.append(item)
        out = unique_items

    # The trade itself is what the user asked for, so it is never crowded out
    # by the levels around it.
    position: dict[str, Any] | None = None
    positions = geometry.get("positions") or {}
    if wants_long and "LONG" in positions:
        position = dict(positions["LONG"])
    elif wants_short and "SHORT" in positions:
        position = dict(positions["SHORT"])
    elif asked("setup", "trade", "entry", "position"):
        position = dict(geometry["position"]) if geometry.get("position") else None
    if position is not None:
        out = [item for item in out if item.get("type") != "position"]
        out.insert(0, position)

    return out[:16]


def desk_drawings(question: str, context: dict[str, Any]) -> list[dict[str, Any]]:
    """The layout the user asked for, computed from the bars.

    This is the desk's own answer to "draw this on my chart", independent of
    the model. The chat needs it whenever the model is unavailable (a rate
    limit must not leave the user with a blank chart), so it recognises a
    request to draw at all and then shows the concepts the question names.
    """
    chart = context.get("chart") if isinstance(context, dict) else None
    if not isinstance(chart, dict):
        return []
    if not wants_drawings(question):
        return []
    computed = build_ict_drawings(question, chart, force=True)
    if computed:
        return computed
    # Nothing computed because the chart has no such structure yet: do not
    # paint the full ICT layout over a request that named one concept ("key
    # levels" with no untouched swings must not become FVG + liquidity).
    if _names_concept(question):
        return []
    # The question asks to draw but names no concept: show the full layout.
    return build_ict_drawings("ict setup", chart, force=True)


def _repair_position(drawing: dict[str, Any], positions: dict[str, Any]) -> dict[str, Any]:
    """Keep the side the model chose, take the levels the bars justify.

    The levels are never the model's own: a stop has to clear the swing it
    protects and the targets have to sit at the opposite swing, which only the
    bars can say.
    """
    side = str(drawing.get("side") or "").strip().upper()
    if side not in positions:
        return {}
    real = positions[side]
    return {
        "entry": real["entry"],
        "stop": real["stop"],
        "tp1": real["tp1"],
        "tp2": real["tp2"],
    }
