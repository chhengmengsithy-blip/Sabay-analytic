"""The four tradable candidates, ranked — never invented, never forced.

The desk had one answer per read: take it, or don't. A *limit* only appeared when a
model happened to ask for one, so whether a setup was entered at market or at a
pullback was a matter of taste rather than measurement.

This module evaluates the four candidates the product actually offers —

    BUY NOW · SELL NOW · BUY LIMIT · SELL LIMIT

— from the same setup, and returns the strongest one that survives arithmetic, or
``WAITING FOR VALID ENTRY`` when none does. It is deliberately unable to invent a
price: a limit candidate only exists when a *structure* (a zone, an imbalance, a
swing) supplies the level. No level, no limit candidate — with the reason recorded.

The ranking is measured, not voted:

* **aligned** — a candidate that fights the read's direction is rejected, not down-weighted
* **geometry** — stop behind the level, targets in order, R:R at or above the floor
* **reachable** — a limit further than ``max_limit_atr`` from price is a wish
* **location** — a limit into a discount (buy) or premium (sell) is worth more than one
  taken in the middle of the range
* **patience cost** — taking the market now costs the distance the pullback would have
  saved, so "now" and "limit" are compared on the same scale
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from app.services import engine_checks

CandidateKind = Literal["BUY", "SELL", "BUY_LIMIT", "SELL_LIMIT"]
KINDS: tuple[CandidateKind, ...] = ("BUY", "SELL", "BUY_LIMIT", "SELL_LIMIT")
WAITING = "WAITING FOR VALID ENTRY"


@dataclass
class Candidate:
    kind: CandidateKind
    side: str
    order_type: str
    entry: float | None = None
    stop: float | None = None
    tp1: float | None = None
    tp2: float | None = None
    tp3: float | None = None
    tp4: float | None = None
    tp5: float | None = None
    rr: float | None = None
    distance_atr: float | None = None
    score: float = 0.0
    eligible: bool = False
    blockers: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_payload(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "side": self.side,
            "order_type": self.order_type,
            "entry": self.entry,
            "stop": self.stop,
            "tp1": self.tp1,
            "tp2": self.tp2,
            "tp3": self.tp3,
            "tp4": self.tp4,
            "tp5": self.tp5,
            "rr": self.rr,
            "distance_atr": self.distance_atr,
            "score": round(self.score, 3),
            "eligible": self.eligible,
            "blockers": list(self.blockers),
            "notes": list(self.notes),
        }


def _level_candidate(
    kind: CandidateKind,
    *,
    entry: float,
    stop: float,
    tp1: float,
    tp2: float,
    price: float,
    atr: float,
    digits: int,
    min_rr: float,
    max_distance_atr: float | None,
    tp3: float | None = None,
    tp4: float | None = None,
    tp5: float | None = None,
) -> Candidate:
    side = "BUY" if kind.startswith("BUY") else "SELL"
    order_type = "MARKET" if kind in {"BUY", "SELL"} else "LIMIT"
    entry_value = round(entry, digits)
    stop_value = round(stop, digits)
    if order_type == "LIMIT":
        # A limit entry moves the fill, so re-derive the R ladder from the new
        # entry/stop pair to keep every target inside its R band.
        from app.engines.targets import TP_R, ladder_prices

        risk_value = abs(entry_value - stop_value)
        tp1, tp2, tp3, tp4, tp5 = (
            round(value, digits) for value in ladder_prices(side, entry_value, risk_value, TP_R)
        )
    tp1_value = round(tp1, digits)
    tp2_value = round(tp2, digits)
    tp3_value = round(tp3, digits) if tp3 is not None else None
    tp4_value = round(tp4, digits) if tp4 is not None else None
    tp5_value = round(tp5, digits) if tp5 is not None else None
    candidate = Candidate(
        kind=kind,
        side=side,
        order_type=order_type,
        entry=entry_value,
        stop=stop_value,
        tp1=tp1_value,
        tp2=tp2_value,
        tp3=tp3_value,
        tp4=tp4_value,
        tp5=tp5_value,
    )

    # The side rule comes first: it is what makes a limit a limit. Reporting "the
    # reward is thin" first would bury the actual reason the order is not valid.
    if order_type == "LIMIT":
        if side == "BUY" and not entry_value < price:
            candidate.blockers.append("a buy limit must sit below the price")
        if side == "SELL" and not entry_value > price:
            candidate.blockers.append("a sell limit must sit above the price")

    audit = engine_checks.audit_levels(
        direction=side,
        entry=entry_value,
        stop=stop_value,
        tp1=tp1_value,
        tp2=tp2_value,
        tp3=tp3_value,
        tp4=tp4_value,
        tp5=tp5_value,
        price=price,
        atr=atr,
        min_rr=min_rr,
    )
    risk = abs(entry_value - stop_value)
    final_target = tp5_value if tp5_value is not None else tp1_value
    candidate.rr = round(abs(final_target - entry_value) / risk, 2) if risk else audit.get("rr_tp1")
    if not audit["ok"]:
        candidate.blockers.extend(f"level audit: {name}" for name in audit["failed"])

    distance = abs(entry_value - price)
    candidate.distance_atr = round(distance / atr, 3) if atr else None

    if order_type == "LIMIT":
        if (
            max_distance_atr is not None
            and candidate.distance_atr is not None
            and candidate.distance_atr > max_distance_atr
        ):
            candidate.blockers.append(
                f"the level is {candidate.distance_atr:.2f}x ATR away (limit {max_distance_atr}x)"
            )
        if candidate.distance_atr is not None and candidate.distance_atr < 0.05:
            candidate.notes.append("the level is already at the price: this is effectively a market entry")

    candidate.eligible = not candidate.blockers
    return candidate

def _score(candidate: Candidate, *, zone_kind: str | None, zone_quality: float, location: float) -> float:
    """A measured score, on one scale, so 'now' and 'limit' can be compared."""
    if not candidate.eligible or candidate.rr is None:
        return 0.0
    # Reward per unit of risk, capped: beyond 4R the extra reward stops meaning
    # anything about the quality of the read.
    reward = min(candidate.rr, 4.0) * 12.0
    # Location: a buy in discount / sell in premium is worth more than mid-range.
    position = location * 6.0
    # Zone quality: a limit resting on a measured imbalance beats a bare swing level.
    zone = zone_quality * (4.0 if zone_kind else 0.0)
    # Patience: a limit that asks price to travel a long way is less likely to fill.
    patience = 0.0
    if candidate.order_type == "LIMIT" and candidate.distance_atr is not None:
        patience = -max(0.0, candidate.distance_atr - 0.35) * 4.0
    return reward + position + zone + patience


def evaluate(
    *,
    direction: str,
    price: float,
    atr: float,
    digits: int,
    stop: float | None,
    tp1: float | None,
    tp2: float | None,
    tp3: float | None = None,
    tp4: float | None = None,
    tp5: float | None = None,
    zone: dict[str, Any] | None = None,
    zone_quality: float = 1.0,
    range_position: float | None = None,
    min_rr: float = 1.5,
    max_limit_atr: float = 1.25,
) -> dict[str, Any]:
    """Evaluate all four candidates from one setup and pick the strongest.

    ``zone`` is the only source of a limit level: ``{"kind": "FVG", "level": 2412.4}``.
    Without it the two limit candidates are reported as unavailable — the desk will
    not invent a price to rest an order at.
    """
    if not atr or atr <= 0:
        return {
            "status": WAITING,
            "note": "no ATR on this snapshot, so no level can be sized",
            "candidates": [],
            "best": None,
        }
    if stop is None or tp1 is None or tp2 is None:
        return {
            "status": WAITING,
            "note": "the setup has no stop or targets, so nothing may be priced",
            "candidates": [],
            "best": None,
        }

    if direction in {"BUY", "BUY_LIMIT", "LONG"}:
        side: str | None = "BUY"
    elif direction in {"SELL", "SELL_LIMIT", "SHORT"}:
        side = "SELL"
    else:
        side = None
    if side is None:
        return {
            "status": WAITING,
            "note": f"the read has no direction ({direction})",
            "candidates": [],
            "best": None,
        }

    buy = side == "BUY"
    # Discount/premium: a long wants low in the range, a short wants high.
    location = 0.5 if range_position is None else ((1.0 - range_position) if buy else range_position)

    zone_level = None
    zone_kind = None
    if isinstance(zone, dict):
        raw = zone.get("level")
        if isinstance(raw, (int, float)) and raw > 0:
            zone_level = float(raw)
            zone_kind = str(zone.get("kind") or "zone")

    # A pullback keeps the stop and targets: only the entry moves toward the zone.
    candidates: list[Candidate] = []

    # All four are built every cycle, including the opposite market side: the report
    # has to be able to say "the other board was checked and rejected", not just
    # pretend it does not exist.
    market_kinds: tuple[CandidateKind, ...] = ("BUY", "SELL")
    limit_kinds: tuple[CandidateKind, ...] = ("BUY_LIMIT", "SELL_LIMIT")
    for kind in market_kinds:
        candidates.append(
            _level_candidate(
                kind,
                entry=price,
                stop=stop,
                tp1=tp1,
                tp2=tp2,
                tp3=tp3,
                tp4=tp4,
                tp5=tp5,
                price=price,
                atr=atr,
                digits=digits,
                min_rr=min_rr,
                max_distance_atr=None,
            )
        )

    if zone_level is None:
        for kind in limit_kinds:
            candidate = Candidate(
                kind=kind,
                side="BUY" if kind == "BUY_LIMIT" else "SELL",
                order_type="LIMIT",
            )
            candidate.blockers.append("no structure supplies a limit level on this snapshot")
            candidates.append(candidate)
    else:
        for kind in limit_kinds:
            candidates.append(
                _level_candidate(
                    kind,
                    entry=zone_level,
                    stop=stop,
                    tp1=tp1,
                    tp2=tp2,
                    tp3=tp3,
                    tp4=tp4,
                    tp5=tp5,
                    price=price,
                    atr=atr,
                    digits=digits,
                    min_rr=min_rr,
                    max_distance_atr=max_limit_atr,
                )
            )

    for candidate in candidates:
        aligned = (candidate.side == "BUY") == buy
        if not aligned:
            # Evaluating the other side is not the same as recommending it: it is
            # here so the report can say "the opposite board was checked and rejected".
            candidate.blockers.append(f"{candidate.side.lower()} candidate against a {side.lower()} read")
            candidate.eligible = False
            continue
        candidate.score = _score(
            candidate,
            zone_kind=zone_kind if candidate.order_type == "LIMIT" else None,
            zone_quality=zone_quality,
            location=location,
        )

    eligible = [candidate for candidate in candidates if candidate.eligible]
    best = max(eligible, key=lambda candidate: candidate.score) if eligible else None

    if best is None:
        blockers = sorted({blocker for candidate in candidates for blocker in candidate.blockers})
        return {
            "status": WAITING,
            "note": "no candidate survived the desk's checks: " + "; ".join(blockers[:4]),
            "candidates": [candidate.as_payload() for candidate in candidates],
            "best": None,
            "evaluated": len(candidates),
        }

    runner_up = max(
        (candidate for candidate in eligible if candidate is not best),
        key=lambda candidate: candidate.score,
        default=None,
    )
    return {
        "status": "SIGNAL",
        "note": (
            f"{best.kind} scores {best.score:.1f}"
            + (f" against {runner_up.kind} at {runner_up.score:.1f}" if runner_up else " with no rival candidate")
        ),
        "side": best.side,
        "signal_type": best.kind,
        "order_type": best.order_type,
        "entry": best.entry,
        "stop": best.stop,
        "tp1": best.tp1,
        "tp2": best.tp2,
        "tp3": best.tp3,
        "tp4": best.tp4,
        "tp5": best.tp5,
        "rr": best.rr,
        "distance_atr": best.distance_atr,
        "zone": {"kind": zone_kind, "level": zone_level} if best.order_type == "LIMIT" else None,
        "candidates": [candidate.as_payload() for candidate in candidates],
        "best": best.as_payload(),
        "evaluated": len(candidates),
    }
