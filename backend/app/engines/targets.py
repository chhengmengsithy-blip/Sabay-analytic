"""Three-target ladder in R multiples.

The desk publishes three take-profit levels measured in risk (R) from entry:

    TP1  0.5R < .. < 1.0R
    TP2  1.0R < .. < 1.5R
    TP3  exactly 2.0R

The helper here is the single source of the ladder values and of the band
validation used by the risk engine, the structural gate and the strategy layer.
"""

from __future__ import annotations

from typing import Any

#: The published ladder used by the structural gate / desk engine (interior of
#: each band so price rounding can never push a level outside the rule).
TP_R = (0.9, 1.3, 2.0)

#: Band rule per target: (index, lower R, upper R, lower_is_strict).
#: TP1 and TP2 are strict on both ends; TP3 is pinned to exactly 2.0R.
TP_BANDS: tuple[tuple[int, float, float, bool], ...] = (
    (1, 0.5, 1.0, True),
    (2, 1.0, 1.5, True),
)

#: TP3 must sit at exactly this R multiple.
TP3_R = 2.0

#: Tolerance for price rounding when checking the pinned TP3 level.
TP3_TOLERANCE = 0.02

_EPS = 1e-6


def ladder_prices(
    side: str, entry: float, risk: float, multiples: tuple[float, ...] = TP_R
) -> tuple[float, float, float]:
    """The three target prices for a side, entry and risk distance."""
    sign = 1.0 if side.upper() == "BUY" else -1.0
    values = [entry + sign * risk * float(m) for m in multiples[:3]]
    while len(values) < 3:
        values.append(entry + sign * risk * float(TP_R[len(values)]))
    return tuple(values)  # type: ignore[return-value]


def ladder_band_issues(
    side: str, entry: float, stop: float, targets: tuple[float | None, ...]
) -> list[tuple[str, str]]:
    """Validate ordering and R-bands for TP1..TP3.

    ``targets`` is ``(tp1, tp2, tp3)``. Missing values are reported by the
    caller (schema shape); here only supplied levels are measured.
    """
    risk = abs(float(entry) - float(stop))
    if risk <= 0:
        return []
    buy = str(side).upper() == "BUY"
    issues: list[tuple[str, str]] = []

    values = [float(value) if value is not None else None for value in targets[:3]]
    previous = float(entry)
    for index, value in enumerate(values, start=1):
        if value is None:
            break
        if buy and not value > previous:
            issues.append(
                ("target_order", f"TP{index} must sit above the previous level for a BUY.")
            )
        if not buy and not value < previous:
            issues.append(
                ("target_order", f"TP{index} must sit below the previous level for a SELL.")
            )
        previous = value

    for index, low, high, strict_low in TP_BANDS:
        value = values[index - 1]
        if value is None:
            continue
        reward = abs(value - float(entry))
        rr = reward / risk
        below = rr <= low + _EPS if strict_low else rr < low - _EPS
        above = rr >= high - _EPS if strict_low else rr > high + _EPS
        if below or above:
            lower_text = f"{low:.2f}R" + (" (exclusive)" if strict_low else "")
            upper_text = f"{high:.2f}R" + (" (exclusive)" if strict_low else "")
            issues.append(
                (
                    f"tp{index}_out_of_band",
                    f"TP{index} is {rr:.2f}R; it must be above {lower_text} and below {upper_text}.",
                )
            )

    tp3 = values[2] if len(values) > 2 else None
    if tp3 is not None:
        reward = abs(tp3 - float(entry))
        rr = reward / risk
        if abs(rr - TP3_R) > TP3_TOLERANCE:
            issues.append(
                (
                    "tp3_out_of_band",
                    f"TP3 is {rr:.2f}R; it must be exactly {TP3_R:.2f}R.",
                )
            )
    return issues


def ladder_r_multiples(side: str, entry: float, stop: float, targets: tuple[float | None, ...]) -> list[float | None]:
    risk = abs(float(entry) - float(stop))
    if risk <= 0:
        return [None] * len(targets)
    return [None if value is None else round(abs(float(value) - float(entry)) / risk, 3) for value in targets]


def ladder_dict(side: str, entry: float, stop: float, targets: tuple[float | None, ...]) -> dict[str, Any]:
    values = list(ladder_r_multiples(side, entry, stop, targets))
    return {f"rr_tp{i}": values[i - 1] for i in range(1, len(targets) + 1)}
