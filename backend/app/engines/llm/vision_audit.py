"""Quality audit for a chart reading taken from a screenshot.

A vision model will happily return a symbol, a price and two levels that cannot all
be true at once: support above resistance, a last price outside its own axis, candles
whose close disagrees with the quoted price, or a price remembered from training
instead of read off the image.

Nothing here asks another model. These are arithmetic checks, which is exactly why
they are worth doing: they catch the failures that look plausible in prose.

The result is deliberately split:

* ``usable_levels`` — may the support/resistance be used to place a stop?
* ``usable_series`` — may the transcribed candles be handed to the engines?
* ``score`` — how much of the reading survived, for ranking and for the UI.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

VERSION = "1.0.0"

#: A quoted price this far from its own transcribed candles is not the same chart.
SERIES_PRICE_TOLERANCE = 0.02
#: Reading confidence below this is "the model guessed", not "the model read".
CONFIDENCE_FLOOR = 0.35


@dataclass(frozen=True, slots=True)
class Check:
    id: str
    status: str  # "pass" | "warn" | "fail"
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "status": self.status, "detail": self.detail}


@dataclass(slots=True)
class ReadingAudit:
    checks: list[Check] = field(default_factory=list)

    @property
    def failures(self) -> list[Check]:
        return [check for check in self.checks if check.status == "fail"]

    @property
    def warnings(self) -> list[Check]:
        return [check for check in self.checks if check.status == "warn"]

    @property
    def usable_levels(self) -> bool:
        blocking = {
            "support_above_resistance",
            "price_missing",
            "levels_beyond_price_axis",
        }
        return not any(check.id in blocking for check in self.failures)

    @property
    def usable_series(self) -> bool:
        blocking = {"candles_missing", "candles_disagree_with_price"}
        return not any(check.id in blocking for check in self.failures)

    @property
    def score(self) -> float:
        if not self.checks:
            return 0.0
        weight = {"pass": 1.0, "warn": 0.5, "fail": 0.0}
        return round(
            sum(weight[check.status] for check in self.checks) / len(self.checks), 3
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": VERSION,
            "score": self.score,
            "usable_levels": self.usable_levels,
            "usable_series": self.usable_series,
            "checks": [check.to_dict() for check in self.checks],
            "failures": [check.id for check in self.failures],
            "warnings": [check.id for check in self.warnings],
        }


def _num(value: Any) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def audit_reading(
    reading: Any,
    *,
    candles: list[dict[str, Any]] | None = None,
    live_price: float | None = None,
    price_min: float | None = None,
    price_max: float | None = None,
    symbol_hint: str | None = None,
    timeframe_hint: str | None = None,
    stale_tolerance_pct: float = 0.75,
) -> ReadingAudit:
    """Run every arithmetic check on one reading. Never raises."""
    audit = ReadingAudit()

    def add(check_id: str, ok: bool | None, detail: str, *, warn_only: bool = False) -> None:
        if ok is None:
            audit.checks.append(Check(check_id, "warn", detail))
        elif ok:
            audit.checks.append(Check(check_id, "pass", detail))
        else:
            audit.checks.append(Check(check_id, "warn" if warn_only else "fail", detail))

    symbol = getattr(reading, "symbol", None)
    timeframe = getattr(reading, "timeframe", None)
    last = _num(getattr(reading, "last_price", None))
    support = _num(getattr(reading, "support", None))
    resistance = _num(getattr(reading, "resistance", None))
    confidence = _num(getattr(reading, "confidence", None)) or 0.0

    # --- labels -------------------------------------------------------------
    add(
        "symbol_read",
        bool(symbol),
        f"symbol {symbol!r}" if symbol else "the symbol label could not be read",
        warn_only=True,
    )
    if symbol and symbol_hint and symbol.upper() != symbol_hint.upper():
        audit.checks.append(
            Check(
                "symbol_matches_hint",
                "warn",
                f"the chart says {symbol} but the request hinted {symbol_hint}",
            )
        )
    add(
        "timeframe_read",
        bool(timeframe),
        f"timeframe {timeframe!r}" if timeframe else "the timeframe could not be read",
        warn_only=True,
    )
    if timeframe and timeframe_hint and timeframe != timeframe_hint:
        audit.checks.append(
            Check(
                "timeframe_matches_hint",
                "warn",
                f"the chart says {timeframe} but the request hinted {timeframe_hint}",
            )
        )

    # --- the quoted price ---------------------------------------------------
    if last is None or last <= 0:
        add("price_missing", False, "no usable last price was read off the chart")
    else:
        add("price_missing", True, f"last price {last}")
        if price_min is not None and price_max is not None and price_max > price_min:
            inside = price_min * 0.995 <= last <= price_max * 1.005
            add(
                "price_beyond_price_axis",
                inside,
                (
                    f"last {last} sits inside the axis {price_min}–{price_max}"
                    if inside
                    else f"last {last} is outside the axis it was read from ({price_min}–{price_max})"
                ),
            )

    # --- the two levels -----------------------------------------------------
    if support is not None and resistance is not None:
        ordered = support < resistance
        add(
            "support_above_resistance",
            ordered,
            (
                f"support {support} is below resistance {resistance}"
                if ordered
                else f"support {support} is at or above resistance {resistance}"
            ),
        )
        if last is not None and ordered:
            between = support * 0.999 <= last <= resistance * 1.001
            add(
                "price_between_levels",
                between,
                (
                    "price sits between the two levels"
                    if between
                    else f"price {last} is outside support {support} / resistance {resistance}"
                ),
                warn_only=True,
            )
        if price_min is not None and price_max is not None and price_max > price_min:
            span_low, span_high = price_min * 0.98, price_max * 1.02
            ok = span_low <= support <= span_high and span_low <= resistance <= span_high
            add(
                "levels_beyond_price_axis",
                ok,
                (
                    "both levels sit inside the readable axis"
                    if ok
                    else f"a level is outside the axis {price_min}–{price_max}"
                ),
            )
    elif support is None and resistance is None:
        add("levels_present", None, "no levels were read (not a failure by itself)")
    else:
        add(
            "levels_present",
            None,
            "only one level was read, so the pair cannot be checked",
        )

    # --- the transcribed series --------------------------------------------
    series = candles or []
    if not series:
        add("candles_missing", False, "no candles were transcribed from the image")
    else:
        add("candles_missing", True, f"{len(series)} candles transcribed")
        closes: list[float] = [
            value for value in (_num(candle.get("c")) for candle in series) if value is not None
        ]
        if closes and last is not None and last > 0:
            drift = abs(closes[-1] - last) / last
            ok = drift <= SERIES_PRICE_TOLERANCE
            add(
                "candles_disagree_with_price",
                ok,
                (
                    f"last candle close {closes[-1]:.6f} agrees with the quoted price"
                    if ok
                    else (
                        f"the last candle closes at {closes[-1]:.6f} but the quoted price is "
                        f"{last:.6f} ({drift * 100:.1f}% apart)"
                    )
                ),
            )

    # --- model self-assessment ---------------------------------------------
    add(
        "confidence_floor",
        confidence >= CONFIDENCE_FLOOR,
        f"reading confidence {confidence:.2f} (floor {CONFIDENCE_FLOOR})",
        warn_only=True,
    )

    # --- agreement with the live market ------------------------------------
    if live_price is not None and last is not None and live_price > 0:
        gap_pct = abs(last - live_price) / live_price * 100
        add(
            "live_price_distance",
            gap_pct <= stale_tolerance_pct,
            (
                f"screenshot price is {gap_pct:.2f}% from the live price"
                + ("" if gap_pct <= stale_tolerance_pct else " — treat the screenshot as stale")
            ),
            warn_only=True,
        )
    return audit


def _shape_correlation(first: Any, second: Any, *, points: int = 20) -> float | None:
    """Correlation of two candle series' close paths (resampled to one length)."""
    a_rows = getattr(first, "candles", None) or []
    b_rows = getattr(second, "candles", None) or []
    if len(a_rows) < 3 or len(b_rows) < 3:
        return None

    def closes(rows: list[dict[str, float]]) -> list[float]:
        values = [float(row.get("c", 0.0)) for row in rows]
        if len(values) <= points:
            return values
        step = (len(values) - 1) / (points - 1)
        return [values[round(i * step)] for i in range(points)]

    try:
        left = closes(a_rows)
        right = closes(b_rows)
    except (TypeError, ValueError):
        return None
    n = min(len(left), len(right))
    if n < 3:
        return None
    left, right = left[:n], right[:n]
    la = [left[i] - left[i - 1] for i in range(1, n)]
    rb = [right[i] - right[i - 1] for i in range(1, n)]
    mean_a = sum(la) / len(la)
    mean_b = sum(rb) / len(rb)
    num = sum((x - mean_a) * (y - mean_b) for x, y in zip(la, rb, strict=True))
    den = math.sqrt(sum((x - mean_a) ** 2 for x in la) * sum((y - mean_b) ** 2 for y in rb))
    if den == 0:
        return None
    return round(num / den, 3)


def consensus(first: Any, second: Any, *, price_tolerance: float = 0.01) -> dict[str, Any]:
    """Compare two independent vision reads of the same screenshot.

    Labels (symbol, timeframe, trend, bias), the quoted price and the shape of the
    transcribed candle series are compared. Two independent reads agreeing is worth
    more than either model's own confidence number; a disagreement flags the image
    as ambiguous.
    """
    a = getattr(first, "reading", first)
    b = getattr(second, "reading", second)

    def _same(attr: str) -> bool | None:
        left, right = getattr(a, attr, None), getattr(b, attr, None)
        if left is None or right is None:
            return None
        return str(left).upper() == str(right).upper()

    checks = {
        "symbol": _same("symbol"),
        "timeframe": _same("timeframe"),
        "trend": _same("trend"),
        "bias": _same("bias"),
    }

    price_a = _num(getattr(a, "last_price", None))
    price_b = _num(getattr(b, "last_price", None))
    price_gap_pct: float | None = None
    if price_a and price_b:
        price_gap_pct = abs(price_a - price_b) / max(price_a, price_b) * 100

    level_agrees: bool | None = None
    support_a, support_b = _num(getattr(a, "support", None)), _num(getattr(b, "support", None))
    resistance_a, resistance_b = _num(getattr(a, "resistance", None)), _num(getattr(b, "resistance", None))
    if support_a and support_b and resistance_a and resistance_b:
        gap = max(
            abs(support_a - support_b) / max(support_a, support_b),
            abs(resistance_a - resistance_b) / max(resistance_a, resistance_b),
        ) * 100
        level_agrees = gap <= price_tolerance * 100

    shape_corr = _shape_correlation(first, second)
    shape_agrees: bool | None = None if shape_corr is None else shape_corr >= 0.6

    checks["levels"] = level_agrees
    checks["shape"] = shape_agrees

    agreed_fields = [name for name, value in checks.items() if value is True]
    disputed = [name for name, value in checks.items() if value is False]
    decided = len(agreed_fields) + len(disputed)
    price_agrees = price_gap_pct is not None and price_gap_pct <= price_tolerance * 100

    # Two independent reads agreeing on labels is meaningful; a single disagreement
    # is enough to say the image was ambiguous.
    agrees = bool(agreed_fields) and not disputed and (price_agrees or price_gap_pct is None)
    score = round(len(agreed_fields) / decided, 2) if decided else 0.0
    if price_gap_pct is not None:
        score = round((score * decided + (1.0 if price_agrees else 0.0)) / (decided + 1), 2)
    return {
        "agrees": agrees,
        "score": score,
        "agreed_fields": agreed_fields,
        "disputed_fields": disputed,
        "price_gap_pct": None if price_gap_pct is None else round(price_gap_pct, 3),
        "shape_correlation": shape_corr,
        "providers": [getattr(first, "provider", None), getattr(second, "provider", None)],
    }
