"""One analysis facade, so the desk and the panel read the same verdict.

Before this module there were four places computing "what do the engines say":
``analysis.analyze`` (its own EMA/RSI/MACD read), ``desk_llm.engine_evidence``,
``six_agents._strategy_reports`` and ``strategies.detection``. They agreed by luck,
not by construction.

:func:`strategy_context` is the cheap, cached summary the rest of the desk consumes:
regime, how many independent confirmations each family has, which families produced a
validated setup, and whether publication is allowed. It runs the *same* pipeline as
``/strategies/cycle`` — it is not a second implementation — with a short budget so a
page read never waits on a slow engine.

Everything is failure-isolated: a broken strategy layer returns ``None`` and the
caller behaves exactly as before.
"""

from __future__ import annotations

import time
from typing import Any

from app.engines.strategies.orchestrator import VERSION, run_cycle

#: A desk read must stay snappy; the full cycle gets 25 s, this gets 8.
CONTEXT_BUDGET_SECONDS = 8.0

#: Same closed bar reuses the verdict.
_CACHE: dict[tuple[str, str, int], tuple[float, dict[str, Any]]] = {}
CACHE_SECONDS = 120.0


def _asset_class(symbol: str) -> str:
    try:
        from app.services.engine import _asset_class as engine_asset_class

        return str(engine_asset_class(symbol))
    except Exception:  # pragma: no cover - defensive
        return "unknown"


def _cached(symbol: str, timeframe: str, bar_key: int) -> dict[str, Any] | None:
    hit = _CACHE.get((symbol.upper(), timeframe, bar_key))
    if hit is None:
        return None
    stored_at, payload = hit
    if time.time() - stored_at > CACHE_SECONDS:
        _CACHE.pop((symbol.upper(), timeframe, bar_key), None)
        return None
    return {**payload, "cached": True}


def _store(symbol: str, timeframe: str, bar_key: int, payload: dict[str, Any]) -> None:
    # One entry per instrument/timeframe: this is a courtesy, not a database.
    for key in [k for k in _CACHE if k[0] == symbol.upper() and k[1] == timeframe]:
        _CACHE.pop(key, None)
    _CACHE[(symbol.upper(), timeframe, bar_key)] = (time.time(), payload)


def clear_cache() -> None:
    _CACHE.clear()


def strategy_context(
    symbol: str,
    timeframe: str,
    *,
    bars: list[dict[str, Any]] | None = None,
    family_ids: list[str] | None = None,
    spread: float | None = None,
    data_status: str | None = None,
    budget_seconds: float = CONTEXT_BUDGET_SECONDS,
    use_cache: bool = True,
    profile: str | None = None,
    style: str | None = None,
) -> dict[str, Any] | None:
    """Compact strategy verdict for one instrument/timeframe.

    Returns ``None`` when there are no bars to work with. Never raises.
    """
    try:
        if bars is None:
            from app.services import feed

            bars = feed.cached_candles(symbol, timeframe, 300)
        if not bars:
            return None

        # The profile changes the answer, so it is part of the cache identity.
        bar_key = hash((int(bars[-1]["t"]), profile or "", style or ""))
        if use_cache:
            cached = _cached(symbol, timeframe, bar_key)
            if cached is not None:
                return cached

        ctx = {
            "symbol": symbol.upper(),
            "timeframe": timeframe,
            "asset_class": _asset_class(symbol),
            "bars": bars,
            "spread": spread,
            "data_status": (data_status or "DELAYED").upper(),
        }
        outcome = run_cycle(
            ctx,
            family_ids=family_ids,
            budget_seconds=budget_seconds,
            profile=profile,
            style=style,
        )
        payload = summarize(outcome)
        if use_cache and payload.get("available"):
            _store(symbol, timeframe, bar_key, payload)
        return payload
    except Exception as exc:  # a broken strategy layer must not break a page read
        return {
            "available": False,
            "error": f"{type(exc).__name__}: {exc}"[:160],
            "version": VERSION,
        }


def summarize(outcome: Any) -> dict[str, Any]:
    """The compact shape the cards, the read and the panel all consume."""
    confluence = outcome.confluence
    candidates = outcome.candidates or []
    top = candidates[0] if candidates else None
    qualified = [
        row["family_id"]
        for row in (outcome.families or [])
        if row.get("proposed") or (row.get("confirmations") or 0) > 0
    ]
    return {
        "available": True,
        "version": VERSION,
        "execution_id": outcome.execution_id,
        "decision": outcome.decision,
        "status": outcome.status,
        "regime": (
            {
                "regime": outcome.regime.regime,
                "volatility": outcome.regime.volatility,
                "adx": None if outcome.regime.adx is None else round(outcome.regime.adx, 1),
            }
            if outcome.regime
            else None
        ),
        "quorum": (confluence.quorum if confluence else None),
        "votes": (confluence.votes if confluence else None),
        "families": outcome.families,
        "qualified_families": qualified,
        "candidates": [
            {
                "family_id": item.family_id,
                "family_name": item.family_name,
                "side": item.side,
                "entry": round(item.entry, 6),
                "stop_loss": round(item.stop_loss, 6),
                "tp1": round(item.tp1, 6),
                "tp2": round(item.tp2, 6),
                "tp3": round(item.tp3, 6),
                "tp4": round(item.tp4, 6),
                "tp5": round(item.tp5, 6),
                "reward_risk": item.reward_risk,
                "score": item.score,
                "structural": item.structural,
                "confirmations": len(item.confirmations),
                "regime": item.regime,
            }
            for item in candidates[:3]
        ],
        "top": (
            {
                "family_id": top.family_id,
                "side": top.side,
                "score": top.score,
                "reward_risk": top.reward_risk,
            }
            if top
            else None
        ),
        "blockers": list(outcome.blockers),
        "timings_ms": {key: round(value, 1) for key, value in outcome.timings_ms.items()},
    }


def prompt_block(payload: dict[str, Any] | None) -> str:
    """One compact paragraph for an LLM prompt. Empty when there is nothing to say."""
    if not payload or not payload.get("available"):
        return ""
    regime = (payload.get("regime") or {}).get("regime") or "unknown"
    votes = payload.get("votes") or {}
    qualified = payload.get("qualified_families") or []
    lines = [
        "STRATEGY CYCLE (deterministic, shared by every agent):",
        f"- regime: {regime}; quorum {payload.get('quorum')}",
        f"- independent confirmations: {votes.get('BULLISH', 0)} bullish / {votes.get('BEARISH', 0)} bearish",
        f"- families with evidence: {', '.join(qualified[:8]) if qualified else 'none'}",
        f"- decision: {payload.get('decision')}",
    ]
    top = payload.get("top")
    if top:
        lines.append(
            f"- leading setup: {top['family_id']} {top['side']} at R:R {top['reward_risk']} "
            f"(score {top['score']})"
        )
    if payload.get("blockers"):
        lines.append(f"- blockers: {'; '.join(payload['blockers'][:3])}")
    return "\n".join(lines)
