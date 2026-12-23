"""One sweep over every symbol × timeframe, reduced to what a chart can draw.

The `/chart` page is a wall display: it must label the instrument on screen and be
correct the moment the reader looks, without anyone pressing anything. That means
the desk has to keep every pair warm, which is only affordable if the work is
cached by **closed bar** rather than by poll:

* a context (feed read) is reused for :data:`CONTEXT_TTL` seconds;
* a cycle result is keyed by the last closed bar, so a pair is analysed once per
  bar — a 1 m pair 60 times an hour, a 4 h pair six times a day;
* a sweep is budgeted, and rotates, so no pair is starved when the budget runs out.

Nothing here publishes, sizes or plots: it returns the proposal the chart draws.
"""

from __future__ import annotations

import time
from collections.abc import Iterable
from typing import Any

from app.engines.strategies.integration import candidate_summary
from app.engines.strategies.orchestrator import DEFAULT_BUDGET_SECONDS, run_cycle
from app.services import feed
from app.services.engine import _asset_class

VERSION = "1.0.0"

#: How long a feed read is reused while sweeping. Bars are closed-candle data, so a
#: 45 s window cannot introduce a look-ahead — it only avoids 28 identical reads.
CONTEXT_TTL = 45.0

_contexts: dict[tuple[str, str], tuple[float, dict[str, Any] | None]] = {}
_results: dict[tuple[str, str], dict[str, Any]] = {}
_cursor = 0


def _build_context(symbol: str, timeframe: str, count: int) -> dict[str, Any] | None:
    """The analysis context from the ONE market source (closed bars only)."""
    chart = feed.chart_bars(symbol.upper(), timeframe, count)
    if chart is None or not chart.get("candles"):
        return None
    spread = None
    try:
        quote = feed.quote(symbol.upper())
        if quote and quote.get("bid") is not None and quote.get("ask") is not None:
            spread = float(quote["ask"]) - float(quote["bid"])
    except Exception:  # a missing quote must not break the sweep
        spread = None
    return {
        "symbol": symbol.upper(),
        "timeframe": timeframe,
        "asset_class": _asset_class(symbol.upper()),
        "bars": chart["candles"],
        "spread": spread,
        "data_status": chart.get("data_status", "UNKNOWN"),
        "as_of_ms": chart.get("provider_ts"),
    }


def context_for(symbol: str, timeframe: str, count: int = 300) -> dict[str, Any] | None:
    key = (symbol.upper(), timeframe)
    stamp, cached = _contexts.get(key, (0.0, None))
    if stamp and time.monotonic() - stamp < CONTEXT_TTL:
        return cached
    ctx = _build_context(symbol, timeframe, count)
    _contexts[key] = (time.monotonic(), ctx)
    return ctx


def _bar_ms(ctx: dict[str, Any] | None) -> int:
    bars = (ctx or {}).get("bars") or []
    if not bars:
        return 0
    try:
        return int(bars[-1].get("t") or 0)
    except Exception:
        return 0


def _row(
    symbol: str,
    timeframe: str,
    ctx: dict[str, Any] | None,
    outcome: Any,
) -> dict[str, Any]:
    """Flatten a cycle into the single label the chart draws for this pair."""
    summary = candidate_summary(outcome, limit=1) or []
    top: dict[str, Any] | None = summary[0] if summary else None
    bars = (ctx or {}).get("bars") or []
    price = None
    if bars:
        try:
            price = float(bars[-1].get("c"))
        except Exception:
            price = None
    # A proposal the cycle rejected (below its own quality floor, or failing a gate)
    # is reported but never drawn: `validated` is the engine's verdict, and the chart
    # has no business outvoting it.
    drawable = bool(
        top
        and outcome.decision in ("BUY", "SELL")
        and top.get("validated") is True
        and top.get("entry") is not None
        and top.get("stop_loss") is not None
        and top.get("tp1") is not None
    )
    return {
        "symbol": symbol.upper(),
        "timeframe": timeframe,
        "decision": outcome.decision,
        "status": outcome.status,
        "regime": getattr(getattr(outcome, "regime", None), "regime", None),
        # Drawable only when there is a real proposal on a real side; a PLAN or a
        # BLOCKED cycle is reported, but never painted as a trade.
        "drawable": drawable,
        "side": (top or {}).get("side"),
        "entry": (top or {}).get("entry"),
        "stop": (top or {}).get("stop_loss"),
        "tp1": (top or {}).get("tp1"),
        "tp2": (top or {}).get("tp2"),
        "tp3": (top or {}).get("tp3"),
        "tp4": (top or {}).get("tp4"),
        "tp5": (top or {}).get("tp5"),
        "rr": (top or {}).get("reward_risk"),
        "score": (top or {}).get("score"),
        #: Letter grade from the score and the developing count below the floor (not drawn).
        "grade": (top or {}).get("grade"),
        "watchlist": len(getattr(outcome, "watchlist", []) or []),
        "family": (top or {}).get("family_id"),
        #: Why the desk took it, straight from the cycle. The chat message prints
        #: these verbatim; the chart ignores them.
        "why": [str(item) for item in ((top or {}).get("confirmations") or [])[:4]],
        "invalidations": [str(item) for item in ((top or {}).get("invalidations") or [])[:3]],
        "price": price,
        "bar_ms": _bar_ms(ctx),
        "updated_ms": int(time.time() * 1000),
    }


def scan(
    symbols: Iterable[str],
    timeframes: Iterable[str],
    *,
    min_score: float | None = None,
    profile: str | None = None,
    style: str | None = None,
    budget_seconds: float = 6.0,
) -> dict[str, Any]:
    """Sweep every pair, spending at most ``budget_seconds`` on new analysis.

    Pairs already analysed for the current closed bar cost nothing, so a warm sweep
    is a dictionary read per pair. When the budget runs out the remaining pairs are
    reported as pending and picked up first on the next call (rotating start), which
    keeps a slow feed from starving a symbol forever.
    """
    global _cursor
    pairs = [(str(s).upper(), str(t)) for s in symbols for t in timeframes]
    if not pairs:
        return {"rows": [], "total": 0, "pending": 0, "analysed": 0}

    start = _cursor % len(pairs)
    order = pairs[start:] + pairs[:start]

    started = time.monotonic()
    rows: list[dict[str, Any]] = []
    pending = 0
    analysed = 0

    for position, (symbol, timeframe) in enumerate(order):
        key = (symbol, timeframe)
        ctx = context_for(symbol, timeframe)
        bar = _bar_ms(ctx)
        cached = _results.get(key)

        if cached is not None and cached.get("bar_ms") == bar:
            rows.append(cached)
            continue

        if time.monotonic() - started > budget_seconds:
            pending = len(order) - position
            if cached is not None:
                rows.append({**cached, "stale": True})
            break

        if ctx is None:
            rows.append(
                {
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "decision": "BLOCKED",
                    "status": "FAILED",
                    "drawable": False,
                    "bar_ms": 0,
                    "updated_ms": int(time.time() * 1000),
                }
            )
            continue

        outcome = run_cycle(
            ctx,
            budget_seconds=DEFAULT_BUDGET_SECONDS,
            min_score=min_score,
            profile=profile,
            style=style,
        )
        row = _row(symbol, timeframe, ctx, outcome)
        # `min_score` is a weight inside the cycle, not a gate: a 0.58 proposal still
        # comes back when 0.78 is asked for. The chart's contract is "labels are
        # strong", so the sweep enforces the floor the cycle only ranks by.
        if (
            min_score is not None
            and isinstance(row.get("score"), (int, float))
            and float(row["score"]) < float(min_score)
        ):
            row = {**row, "drawable": False, "refused": "below_strength_floor"}
        _results[key] = row
        rows.append(row)
        analysed += 1

    _cursor = (start + max(1, len(order) - pending)) % len(pairs)
    return {"rows": rows, "total": len(pairs), "pending": pending, "analysed": analysed}


def reset() -> None:
    """Drop every cached sweep result (tests, and the model-free replay tools)."""
    global _cursor
    _contexts.clear()
    _results.clear()
    _cursor = 0
