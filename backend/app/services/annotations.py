"""Drawable ICT/SMC annotations for the terminal chart.

Geometry comes from the engines, not from a model: ``ict.liquidity`` already computes
fair value gaps (and inverse FVGs, sweeps, dealing range, previous day/week/month
levels) and ``smc.zones`` already computes displacement-validated order blocks,
breakers and mitigation blocks. This module only converts those results into
rectangles and lines with millisecond timestamps, which is what a chart can draw.

Nothing is invented: a zone that the engine marked invalidated is kept but flagged,
and a zone whose timestamps cannot be parsed is dropped rather than guessed at.

The optional ``explain`` path asks an LLM to *rank and narrate* the zones it was
given. It may only cite ids that exist in the payload; an invented id is reported
instead of being shown to the trader.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

VERSION = "1.0.0"

#: Below this width (in ATR) a gap is visual noise on a chart.
MIN_FVG_WIDTH_ATR = 0.05
#: Hard cap so the canvas never has to draw hundreds of rectangles.
MAX_ZONES = 60


def _ms(value: Any) -> int | None:
    """ISO timestamp (or epoch) to milliseconds. ``None`` when unparseable."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value if value > 1e11 else value * 1000)
    text = str(value)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return int(parsed.timestamp() * 1000)


def _zone(
    *,
    zone_id: str,
    group: str,
    kind: str,
    direction: str,
    low: Any,
    high: Any,
    from_ms: int | None,
    to_ms: int | None,
    label: str,
    strength: float | None = None,
    invalidated: bool = False,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    try:
        low_value = float(low)
        high_value = float(high)
    except (TypeError, ValueError):
        return None
    if low_value <= 0 or high_value <= 0:
        return None
    if low_value > high_value:
        low_value, high_value = high_value, low_value
    return {
        "id": zone_id,
        "group": group,
        "kind": kind,
        "direction": direction,
        "low": round(low_value, 6),
        "high": round(high_value, 6),
        "from_ms": from_ms,
        "to_ms": to_ms,
        "label": label,
        "strength": _strength(strength),
        "invalidated": bool(invalidated),
        "meta": meta or {},
    }


def _strength(value: Any) -> float | None:
    """The engine's ranking score, whether it publishes a number or a breakdown."""
    if value is None:
        return None
    if isinstance(value, dict):
        value = value.get("score")
        if value is None:
            return None
    try:
        return round(float(value), 3)
    except (TypeError, ValueError):
        return None


def _line(
    *, line_id: str, kind: str, price: Any, at_ms: int | None, label: str, side: str | None = None
) -> dict[str, Any] | None:
    try:
        price_value = float(price)
    except (TypeError, ValueError):
        return None
    if price_value <= 0:
        return None
    return {
        "id": line_id,
        "kind": kind,
        "price": round(price_value, 6),
        "at_ms": at_ms,
        "label": label,
        "side": side,
    }


def _run(engine_id: str, ctx: dict[str, Any]) -> dict[str, Any]:
    from app.services import engine as engine_service

    try:
        output = engine_service.run_strategy_output(engine_id, ctx)
    except Exception:
        return {}
    results = getattr(output, "results", None)
    if isinstance(results, dict):
        return results
    if isinstance(output, dict):
        return output.get("results") or {}
    return {}


def build(
    symbol: str,
    timeframe: str,
    *,
    bars: list[dict[str, Any]] | None = None,
    limit: int = MAX_ZONES,
    include_invalidated: bool = False,
) -> dict[str, Any]:
    """Every drawable ICT/SMC primitive for one instrument, from the engines."""
    from app.services import feed

    if bars is None:
        bars = feed.candles(symbol, timeframe, 300)
    if not bars:
        return {"available": False, "reason": "no closed bars for this instrument", "version": VERSION}

    ctx = {"symbol": symbol.upper(), "timeframe": timeframe, "bars": bars}
    ict = _run("ict.liquidity", ctx)
    smc = _run("smc.zones", ctx)
    # Structure events (BOS / CHoCH) come from the structure engine, not from
    # ict/smc. They are appended as lines so the chart can plot the break level
    # at the bar that closed beyond it — the same numbers the analysis reads.
    #
    # The engine exposes two structure sets: `external` (higher-timeframe) and
    # `internal`. The chart draws external only, which is the structure the desk
    # rules actually read; drawing both on one pane is two pictures at once.
    structure = _run("structure.market_structure", ctx)
    external = structure.get("external") or {}
    structure_events = [
        event
        for event in (external.get("breaks") or [])
        if str(event.get("type") or "").upper() in {"BOS", "CHOCH"}
    ]

    last_ms = int(bars[-1]["t"])
    zones: list[dict[str, Any] | None] = []
    lines: list[dict[str, Any] | None] = []

    # ── fair value gaps ────────────────────────────────────────────────
    fvg = (ict.get("fvg") or {})
    for index, item in enumerate(fvg.get("active") or []):
        if float(item.get("width_atr") or 0) < MIN_FVG_WIDTH_ATR:
            continue
        if item.get("invalidated") and not include_invalidated:
            continue
        zones.append(
            _zone(
                zone_id=f"fvg-{index}",
                group="fvg",
                kind=str(item.get("kind") or "fvg"),
                direction=str(item.get("direction") or "neutral"),
                low=item.get("zone_low"),
                high=item.get("zone_high"),
                from_ms=_ms(item.get("created_time")),
                to_ms=_ms(item.get("invalidated_at")),
                label="FVG",
                strength=item.get("width_atr"),
                invalidated=bool(item.get("invalidated")),
                meta={"first_test_ms": _ms(item.get("first_test_time")), "size": item.get("size")},
            )
        )

    for index, item in enumerate(fvg.get("inverse") or []):
        zones.append(
            _zone(
                zone_id=f"inv-fvg-{index}",
                group="inverse_fvg",
                kind=str(item.get("kind") or "inverse_fvg"),
                direction=str(item.get("direction") or "neutral"),
                low=item.get("zone_low"),
                high=item.get("zone_high"),
                from_ms=_ms(item.get("created_time")),
                to_ms=None,
                label="Inverse FVG",
                meta={"source_ms": _ms(item.get("source_created_time"))},
            )
        )

    # ── order blocks, breakers, mitigation blocks ─────────────────────
    for index, item in enumerate(smc.get("order_blocks") or []):
        if item.get("invalidated") and not include_invalidated:
            continue
        zones.append(
            _zone(
                zone_id=f"ob-{index}",
                group="order_block",
                kind=str(item.get("kind") or "order_block"),
                direction=str(item.get("direction") or "neutral"),
                low=item.get("zone_low"),
                high=item.get("zone_high"),
                from_ms=_ms(item.get("created_time")),
                to_ms=_ms(item.get("invalidated_at")),
                label="OB",
                strength=item.get("strength"),
                invalidated=bool(item.get("invalidated")),
                meta={
                    "touches": item.get("touches"),
                    "displacement_atr": item.get("displacement_atr"),
                    "supply_demand": item.get("supply_demand"),
                },
            )
        )

    for index, item in enumerate(smc.get("breakers") or []):
        zones.append(
            _zone(
                zone_id=f"brk-{index}",
                group="breaker",
                kind=str(item.get("kind") or "breaker"),
                direction=str(item.get("direction") or "neutral"),
                low=item.get("zone_low"),
                high=item.get("zone_high"),
                from_ms=_ms(item.get("created_time")),
                to_ms=None,
                label="Breaker",
            )
        )

    for index, item in enumerate(smc.get("mitigation_blocks") or []):
        zones.append(
            _zone(
                zone_id=f"mit-{index}",
                group="mitigation",
                kind=str(item.get("kind") or "mitigation"),
                direction=str(item.get("direction") or "neutral"),
                low=item.get("zone_low"),
                high=item.get("zone_high"),
                from_ms=_ms(item.get("created_time")),
                to_ms=None,
                label="Mitigation",
            )
        )

    # ── structure breaks: BOS (continuation) and CHoCH (reversal) ─────
    for index, item in enumerate(structure_events):
        kind = str(item.get("type")).upper()
        lines.append(
            _line(
                line_id=f"struct-{index}",
                kind="bos" if kind == "BOS" else "choch",
                price=item.get("level"),
                at_ms=_ms(item.get("break_time")),
                label="BOS" if kind == "BOS" else "CHoCH",
                side=str(item.get("direction") or "") or None,
            )
        )

    # ── liquidity sweeps and the dealing range ────────────────────────
    for index, item in enumerate(ict.get("sweeps") or []):
        lines.append(
            _line(
                line_id=f"sweep-{index}",
                kind="sweep",
                price=item.get("level"),
                at_ms=_ms(item.get("time")),
                label=f"Sweep ({item.get('side')})" if item.get("side") else "Sweep",
                side=item.get("side"),
            )
        )

    dealing = ict.get("dealing_range") or {}
    for key, label in (("high", "Dealing range high"), ("low", "Dealing range low")):
        lines.append(
            _line(line_id=f"dealing-{key}", kind="dealing", price=dealing.get(key), at_ms=last_ms, label=label)
        )
    equilibrium = dealing.get("equilibrium")
    if equilibrium is None and dealing.get("high") is not None and dealing.get("low") is not None:
        try:
            equilibrium = (float(dealing["high"]) + float(dealing["low"])) / 2
        except (TypeError, ValueError):
            equilibrium = None
    lines.append(
        _line(line_id="equilibrium", kind="equilibrium", price=equilibrium, at_ms=last_ms, label="Equilibrium")
    )

    previous = ict.get("previous_levels") or {}
    for scope in ("day", "week", "month"):
        entry = previous.get(scope) or {}
        for key, short in (("high", "PDH"), ("low", "PDL")):
            if scope != "day":
                short = {"week": "PWH" if key == "high" else "PWL", "month": "PMH" if key == "high" else "PML"}[scope]
            lines.append(
                _line(
                    line_id=f"prev-{scope}-{key}",
                    kind="previous",
                    price=entry.get(key),
                    at_ms=last_ms,
                    label=short if scope == "day" else f"Prev {scope} {key}",
                )
            )

    clean_zones = [zone for zone in zones if zone is not None and zone.get("from_ms") is not None]
    clean_zones.sort(key=lambda item: (item["from_ms"], item["id"]))
    zones_out = clean_zones[-limit:]
    lines_out = [line for line in lines if line is not None]

    return {
        "available": True,
        "version": VERSION,
        "symbol": symbol.upper(),
        "timeframe": timeframe,
        "as_of_ms": last_ms,
        "last_price": float(bars[-1]["c"]),
        "bars": len(bars),
        "zones": zones_out,
        "lines": lines_out,
        "summary": {
            "zones": len(zones_out),
            "by_group": _count(zones_out, "group"),
            "by_direction": _count([z for z in zones_out if z["direction"] != "neutral"], "direction"),
            "lines": len(lines_out),
            "invalidated_shown": sum(1 for z in zones_out if z["invalidated"]),
        },
        "source": (
            "engines: ict.liquidity + smc.zones + structure.market_structure "
            "(no model used for geometry)"
        ),
    }


def _count(items: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        name = str(item.get(key))
        counts[name] = counts.get(name, 0) + 1
    return counts


_ZONE_ID = re.compile(r"\b(?:fvg|inv-fvg|ob|brk|mit)-\d+\b")

#: A model that narrates its instructions instead of answering is not a parse
#: failure, it is a reasoning leak. Those sentences are dropped, not shown.
_META = re.compile(
    r"(the user wants|the user asks|i need to|i will|i should|let me|we need to|"
    r"looking at the request|first,? i|^okay|^sure|preamble|restating|no reasoning)",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def _clean(text: str) -> str:
    """Keep the answer, drop instruction-echo and hedging."""
    kept: list[str] = []
    for line in text.splitlines():
        line = line.strip().lstrip("-*• ").strip()
        if not line:
            continue
        for sentence in _SENTENCE.split(line):
            sentence = sentence.strip()
            if not sentence or _META.search(sentence[:40]):
                continue
            kept.append(sentence)
    return " ".join(kept) if kept else text.strip()


async def explain(
    payload: dict[str, Any],
    *,
    router: Any = None,
    symbol: str = "",
    timeframe: str = "",
) -> dict[str, Any]:
    """Optional LLM narration over the engine's zones.

    The model may rank and describe the zones it was given. It may not invent one:
    any id it cites that is not in the payload is reported as unsupported.
    """
    if router is None:
        from app.services import desk_llm

        router = desk_llm.router()
    zones = payload.get("zones") or []
    if router is None or not zones:
        return {"available": False, "reason": "no vision of the zones to explain"}

    from app.engines.llm.router import ModelRequest
    from app.engines.llm.skills import augment_system

    allowed = {zone["id"] for zone in zones}
    listing = "\n".join(
        f"- {zone['id']} {zone['label']} {zone['direction']} {zone['low']}–{zone['high']}"
        for zone in zones[:40]
    )
    request = ModelRequest(
        role="ict_analyst",
        system=augment_system(
            "ict_analyst",
            "You explain order blocks and fair value gaps that a deterministic engine already "
            "detected. Never invent a zone. Cite zone ids exactly as given. Be brief.",
        ),
        prompt=(
            f"{symbol} {timeframe}, last price {payload.get('last_price')}. "
            f"The engine found these ICT/SMC zones:\n{listing}\n\n"
            "Answer in exactly 3 short lines, each citing one zone id from the list. "
            "No preamble, no restating the task, no reasoning about the request."
        ),
        max_tokens=400,
        temperature=0.0,
    )
    try:
        response = await router.complete(request)
    except Exception as exc:
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"[:140]}

    raw = response.text or ""
    text = _clean(raw)
    cited = _ZONE_ID.findall(text)
    unsupported = sorted({cite for cite in cited if cite not in allowed})
    return {
        "available": True,
        "text": text.strip(),
        "provider": response.provider,
        "model": response.model,
        "cited": sorted(set(cited)),
        "unsupported_citations": unsupported,
        "grounded": not unsupported and bool(cited),
    }
