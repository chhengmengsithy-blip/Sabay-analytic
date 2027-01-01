"""Read one chart screenshot: image -> candles -> six agents -> one level.

This is the whole analyzer flow in one place so it can be driven two ways: a single
request (the compatibility endpoint) and a job (what the page uses, because a
vision read plus six agents plus a higher-timeframe check takes far longer than a
web request should hold open).

Progress is reported through a callback, so the page shows the step that is
actually running instead of an animated guess.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings as cfg
from app.core.timeutil import floor_candle, now_ms
from app.engines.llm import memory as learning_memory
from app.engines.llm.providers import router_from_env
from app.engines.llm.vision import read_candles
from app.models import AnalyzerFeedback, User
from app.services import (
    agent_history,
    analysis,
    decision,
    engine,
    intel,
    market,
    plans,
    six_agents,
    structural,
    usage,
)
from app.services import (
    candidates as candidate_engine,
)
from app.services import (
    counter as counter_engine,
)
from app.services import desk_llm as desk_llm_service
from app.services import (
    snapshot as snap_mod,
)

#: The vision router. A screenshot read is slow (40-95 s measured), so it gets its
#: own timeout instead of the shared 60 s one.
chart_router = router_from_env(timeout=180.0)

#: image digest -> (timestamp, reading). In memory only; the image is never stored.
_VISION_CACHE: dict[str, tuple[float, Any]] = {}

Progress = Callable[[str, str, dict[str, Any] | None], None]

#: The step list the page renders. Order matters: it is the progress bar.
STEPS: tuple[tuple[str, str], ...] = (
    ("upload", "Screenshot received"),
    ("vision", "Vision model reads the chart"),
    ("candles", "Candles transcribed"),
    ("agents", "Six agents analyse"),
    ("htf", "Higher timeframe confirms"),
    ("signal", "Signal built and gated"),
    ("verdict", "Verdict"),
)

#: Closed bars a series needs before the strategy battery can compute anything.
#: A picture supplies about 24; the rest comes from the feed behind it. This is the
#: structural gate's floor and its folded higher timeframe (60 folds x 4), not an
#: arbitrary number: at 90 the analyzer could not quote a level from a screenshot at
#: all, because the gate needed 120 bars and the higher timeframe needed 240.
MIN_SERIES_BARS = max(structural.MIN_BARS, structural.HTF_FACTOR * 60)

#: The next higher timeframe the desk actually carries.
HIGHER: dict[str, str] = {
    "1m": "5m",
    "5m": "15m",
    "15m": "1h",
    "30m": "1h",
    "1h": "4h",
    "4h": "1d",
    "1d": "1d",
}


def _noop(_key: str, _label: str, _detail: dict[str, Any] | None = None) -> None:
    return None


ASSET_CLASS_BY_PREFIX: dict[str, str] = {
    "XAU": "metals",
    "XAG": "metals",
    "BTC": "crypto",
    "ETH": "crypto",
    "USO": "commodities",
    "NAS": "indices",
    "SPX": "indices",
}


def asset_class_for(symbol: str) -> str:
    """Which fundamental lens this instrument is actually read through."""
    if symbol.endswith("USDT"):
        return "crypto"
    return ASSET_CLASS_BY_PREFIX.get(symbol[:3], "forex")


def atr_of(bars: tuple | list) -> float | None:
    """ATR from the same closed bars the read is measured against."""
    rows = [dict(bar) for bar in bars]
    if len(rows) < 20:
        return None
    return analysis._atr(rows[-40:]) or None


def sections_from(*, outcome: Any, htf: dict[str, Any], vision_cross: Any) -> dict[str, Any]:
    """The engine output, grouped the way the analyzer page reads it.

    Nothing is re-derived: the six-agent technical report already ran the engines,
    so its sections are surfaced instead of being collapsed into one summary line.
    """
    technical = getattr(outcome, "technical", None) if outcome is not None else None

    def rows(name: str) -> list[str]:
        value = getattr(technical, name, None) if technical is not None else None
        return [str(item) for item in (value or [])][:8]

    return {
        "technical": {
            "trend": getattr(technical, "trend", "") if technical is not None else "",
            "momentum": getattr(technical, "momentum", "") if technical is not None else "",
            "volatility": getattr(technical, "volatility", "") if technical is not None else "",
            "indicators": rows("indicators"),
        },
        "structure": rows("structure"),
        "ict": rows("ict"),
        "smc": rows("smc"),
        "snr": rows("levels"),
        "liquidity": rows("liquidity"),
        "price_action": rows("price_action"),
        "mtf": {
            "timeframe": htf.get("timeframe"),
            "bias": htf.get("bias"),
            "agreement": htf.get("agreement"),
            "summary": htf.get("summary"),
        },
        "vision": vision_cross.as_payload() if vision_cross is not None else None,
        "strategies_detected": [
            str(getattr(item, "name", item))
            for item in (getattr(technical, "strategies", None) or [])
            if str(getattr(item, "status", "")) in {"DETECTED", "CONFIRMED"}
        ][:10],
    }


def desk_memory(db: Session | None, symbol: str, timeframe: str) -> str | None:
    """The desk's measured lessons for this pair, or None when there is nothing.

    Also folds in the trader's own ratings on earlier analyzer reads of this
    pair so a repeatedly unhelpful read is flagged to the decision model.
    """
    if db is None:
        return None
    parts: list[str] = []
    try:
        base = learning_memory.prompt_block(db, symbol, timeframe)
        if base:
            parts.append(base)
    except Exception:
        pass
    try:
        rows = list(
            db.scalars(
                select(AnalyzerFeedback)
                .where(
                    AnalyzerFeedback.symbol == symbol.upper(),
                    AnalyzerFeedback.timeframe == timeframe,
                )
                .order_by(AnalyzerFeedback.created_at.desc())
                .limit(30)
            ).all()
        )
    except Exception:
        rows = []
    if rows:
        ups = sum(1 for row in rows if row.rating == "up")
        downs = sum(1 for row in rows if row.rating == "down")
        parts.append(
            f"ANALYZER FEEDBACK — trader ratings on prior reads of {symbol} {timeframe}: "
            f"{ups} helpful, {downs} not helpful."
        )
        notes = [row.note.strip() for row in rows if (row.note or "").strip()][:3]
        if notes:
            parts.append("Trader notes on prior reads: " + " | ".join(notes))
        if downs >= 3 and downs > ups:
            parts.append(
                "Most recent reads on this pair were rated not helpful — be stricter: "
                "require clear confluence and prefer NO_SETUP when evidence is thin."
            )
    return "\n".join(parts) if parts else None


def engine_checks_zone(symbol: str, timeframe: str, bars: tuple) -> dict[str, Any] | None:
    """The structure a limit may rest on: the nearest unfilled FVG below/above price.

    The zone is read from the same closed bars the read is measured against. If the
    engine refuses or the series is too short, the answer is ``None`` — a limit with
    no structure behind it would be an invented price.
    """
    try:
        from app.engines.analyzers.ict import ICTEngine
        from app.engines.schemas import Candle, MarketData

        if len(bars) < 40:
            return None
        candles = [
            Candle(
                open_time=datetime.fromtimestamp(bar["t"] / 1000, tz=UTC),
                open=float(bar["o"]),
                high=float(bar["h"]),
                low=float(bar["l"]),
                close=float(bar["c"]),
                volume=float(bar.get("v") or 0.0),
            )
            for bar in bars
        ]
        info = market.symbol_info(symbol)
        data = MarketData(
            symbol=info.id,
            asset_class=cast(Any, asset_class_for(info.id)),
            timeframe=cast(Any, timeframe),
            candles=candles,
            digits=info.digits,
        )
        # BaseEngine.run() takes no `config=` argument; the engine was being called
        # with one, so this function raised TypeError and was swallowed by the except
        # below on every read — the desk never once found a structure.
        result = ICTEngine().run(data)
        zones = (result.results.get("fvg") or {}).get("active") or []
        if not zones:
            return None
        price = float(bars[-1]["c"])
        nearest = None
        for zone in zones:
            low, high = zone.get("zone_low"), zone.get("zone_high")
            if not isinstance(low, (int, float)) or not isinstance(high, (int, float)):
                continue
            # A long rests on the near edge of a zone below price; a short above it.
            level = high if high < price else low if low > price else None
            if level is None:
                continue
            distance = abs(level - price)
            if nearest is None or distance < nearest[0]:
                nearest = (distance, level, zone.get("kind"))
        if nearest is None:
            return None
        return {"zone": {"kind": nearest[2] or "fvg", "level": float(nearest[1])}, "source": "ict.liquidity"}
    except Exception:
        return None


def higher_timeframe(timeframe: str) -> str:
    return HIGHER.get(timeframe, timeframe)


def _htf_block(symbol: str, timeframe: str, chart_timeframe: str) -> dict[str, Any]:
    """Does the higher timeframe agree with this one? Measured, never assumed.

    ``timeframe`` is already the higher one; ``chart_timeframe`` is the timeframe
    the picture was read on, used only to explain why there is nothing above it.
    """
    htf = timeframe
    if htf == chart_timeframe:
        return {
            "available": False,
            "timeframe": htf,
            "reason": f"{chart_timeframe} is the highest timeframe this desk carries.",
        }
    try:
        report, card = six_agents.technical_agent(symbol, htf)
    except Exception as exc:  # a refused HTF read is reported, not filled in
        return {
            "available": False,
            "timeframe": htf,
            "reason": f"the {htf} read failed ({type(exc).__name__}).",
        }
    direction = "NEUTRAL"
    if report.agent.direction == "BULLISH":
        direction = "BUY"
    elif report.agent.direction == "BEARISH":
        direction = "SELL"
    return {
        "available": report.agent.status == "ok",
        "timeframe": htf,
        "bias": report.agent.direction,
        "decision": direction,
        "trend": report.trend,
        "momentum": report.momentum,
        "confidence": report.agent.confidence,
        "summary": report.agent.summary,
        "engine_direction": card.direction if card else None,
        "key_level": (
            {"support": round(card.stop, 6), "resistance": round(card.tp1, 6)} if card and not card.refused else None
        ),
        "status": report.agent.status,
        "reason": None if report.agent.status == "ok" else "the higher timeframe series was not readable.",
    }


V25_MIN_STOP_ATR = 1.2


def symbol_alignment_guard(
    symbol: str, card: dict[str, Any], timeframe: str | None = None
) -> dict[str, Any]:
    """v25 symbol-wide precision guard (every symbol, every timeframe).

    The setup must agree with its next higher timeframe and its stop must clear
    the swing by at least 1.2x ATR. Missing fields are neutral, never a fail,
    so a card without a direction/trend still passes here.
    """
    side = str(card.get("direction") or "").upper()
    htf = str(card.get("htf_trend") or "").lower()
    wanted = "down" if side == "SELL" else "up" if side == "BUY" else ""
    htf_label = structural.htf_timeframe(timeframe) if timeframe else None
    htf_name = htf_label or "higher timeframe"
    reasons: list[str] = []
    if wanted and htf != wanted:
        reasons.append(
            f"{str(symbol).upper()} {timeframe or 'setup'} {side.lower()} needs the "
            f"{htf_name} trend {wanted}; it is {htf or 'undecided'}"
        )
    raw_stop_atr = card.get("stop_atr")
    try:
        stop_atr = float(raw_stop_atr) if raw_stop_atr is not None else None
    except (TypeError, ValueError):
        stop_atr = None
    if stop_atr is not None and stop_atr < V25_MIN_STOP_ATR:
        reasons.append(
            f"{str(symbol).upper()} {timeframe or 'setup'} stop below 1.2x ATR "
            f"({stop_atr:.2f}x) sits inside candle noise"
        )
    return {"passed": not reasons, "reasons": reasons, "stop_atr": stop_atr}


GOLD_PRECISION_PROFILE = "gold-precision-v26"
GOLD_PRECISION_LABEL = "Chart Analyzer v26 · Gold Precision"


def gold_precision_verdict(
    symbol: str, tier: str, card: dict[str, Any], timeframe: str | None = None
) -> dict[str, Any] | None:
    """Chart Analyzer's gold-only precision gate (v20).

    Built from the XAUUSD 5-timeframe step-1 provider replay (same grading/costs
    harness). v18 reached 15 raw fills / 100% win (+0.97R, 6 deduped) by keeping
    only gated grade-A setups (no 1h breakout) and readable-undecided aligned
    triggers at B+. v20 keeps that replay-proven rule and adds a six-check live
    guard that can only veto, never promote:

      * data quality must be usable;
      * the level audit / candidate selection must pass (SIGNAL);
      * the vision reading must not explicitly disagree (when a picture was read);
      * the six-agent final decision must not oppose the structural side;
      * the risk report must not be REJECTED;
      * the higher timeframe must not be an explicit conflict.

    Rules (Chart Analyzer only; Terminal/Chart keep the shared v16 gate):
      * **gated grade A** only; on 1h, gated gold requires a rejection trigger
      * **readable-undecided aligned trigger** at B+
    Every precision verdict carries its live-check reasons so the card explains
    why a gold setup is published or kept as a plan.
    """
    if str(symbol).upper() != "XAUUSD":
        return None
    base_ready = bool(card.get("trade_ready"))
    grade = card.get("grade")
    score = card.get("strength_score")
    if not base_ready:
        return {
            "profile": GOLD_PRECISION_PROFILE,
            "label": GOLD_PRECISION_LABEL,
            "trade_ready": False,
            "reason": "Gold Precision: the base B+ structural gate is not trade-ready.",
            "grade": grade,
            "score": score,
            "tier": tier,
        }
    if tier == structural.TIER_GATED:
        if grade != "A":
            ok = False
            reason = f"Gold Precision: gated gold needs grade A (measured 88.9% win); this read is grade {grade}."
        elif timeframe == "1h" and str(card.get("trigger") or "") == "breakout":
            ok = False
            reason = (
                "Gold Precision v18: 1h gold breakouts are excluded (measured losing cohort); "
                "wait for a rejection trigger or a lower timeframe."
            )
        else:
            ok = True
            reason = None
    elif tier == structural.TIER_ALIGNED_TRIGGER:
        ok = True
        reason = None
    else:
        ok = False
        reason = (
            "Gold Precision: only gated grade-A or readable-undecided aligned-trigger "
            f"setups publish; this is {tier} ({grade or 'ungraded'})."
        )
    # Gold Precision v25: the symbol-wide alignment/stop guard applies to gold
    # on every timeframe (5m, 15m, 30m, 1h, 4h). It is the same guard published
    # for every symbol by signal_from_setup.
    if ok and str(symbol).upper() == "XAUUSD":
        guard = symbol_alignment_guard(symbol, card, timeframe)
        if not guard["passed"]:
            ok = False
            reason = "Gold Precision v26: " + "; ".join(guard["reasons"]) + "."
        elif tier != structural.TIER_GATED or grade != "A":
            # v26 Gold Quality: the historical losers were momentum/C/D reads and
            # lower rungs published as trade-ready. On every timeframe gold now
            # needs a gated grade-A setup; anything else stays a watch-only plan.
            ok = False
            reason = (
                "Gold Quality v26: only gated grade-A setups are trade-ready on any "
                f"timeframe; this is {tier} ({grade or 'ungraded'}) — keep it as a plan."
            )
    return {
        "profile": GOLD_PRECISION_PROFILE,
        "label": GOLD_PRECISION_LABEL,
        "trade_ready": ok,
        "reason": reason,
        "grade": grade,
        "score": score,
        "tier": tier,
    }


def gold_precision_live_checks(
    signal: dict[str, Any],
    agent_outcome: Any,
    htf_state: str,
    *,
    data_usable: bool = True,
    audit_ok: bool = True,
    vision_agrees: bool | None = None,
) -> dict[str, Any]:
    """v19 live guard: explicit contradictions veto a gold precision signal.

    Missing commentary is neutral, never a fail - a dead agent must not promote
    or bury a valid structural read. Only an opposite final verdict, a REJECTED
    risk report, or an explicit higher-timeframe conflict vetoes it.
    """
    direction = str(signal.get("direction") or "")
    reasons: list[str] = []
    checks: dict[str, str] = {
        "data_quality": "usable" if data_usable else "unusable",
        "level_audit": "passed" if audit_ok else "objected",
        "vision": "aligned" if vision_agrees is True else "conflict" if vision_agrees is False else "not available",
        "agents": "not evaluated",
        "risk": "not evaluated",
        "higher_timeframe": "not available",
    }
    if not data_usable:
        reasons.append("the data quality gate is not usable")
    if not audit_ok:
        reasons.append("the level audit / candidate selection did not pass")
    if vision_agrees is False:
        reasons.append("the vision reading explicitly disagrees with the structural side")
    if agent_outcome is not None:
        final = getattr(agent_outcome, "final", None)
        decision = str(getattr(final, "decision", "") or "")
        if decision in {"BUY", "BUY_LIMIT"} and direction == "SELL":
            reasons.append(f"six-agent final decision {decision} opposes the SELL read")
            checks["agents"] = "conflict"
        elif decision in {"SELL", "SELL_LIMIT"} and direction == "BUY":
            reasons.append(f"six-agent final decision {decision} opposes the BUY read")
            checks["agents"] = "conflict"
        elif decision:
            checks["agents"] = "aligned" if decision != "NO_SETUP" else "neutral"
        risk = getattr(agent_outcome, "risk", None)
        status = str(getattr(risk, "status", "") or "")
        if status == "REJECTED":
            reasons.append("the risk report is REJECTED")
            checks["risk"] = "rejected"
        elif status:
            checks["risk"] = status.lower()
    if htf_state == "conflicts":
        reasons.append("the higher timeframe explicitly conflicts")
        checks["higher_timeframe"] = "conflicts"
    elif htf_state:
        checks["higher_timeframe"] = htf_state
    return {"passed": not reasons, "reasons": reasons, "checks": checks}


def non_actionable_reason(signal: dict[str, Any] | None, live_now: float | None) -> str | None:
    """Why a priced read may not be published as an order.

    Chart Analyzer publishes only two actionable forms: MARKET "TRADE NOW" and a
    true LIMIT (BUY below market / SELL above market). A weak plan, a market entry
    that drifted off price, or a stop entry masquerading as a limit is withheld.
    """
    if signal is None:
        return "No setup is available."
    side = str(signal.get("direction") or "").upper()
    order = str(signal.get("order_type") or "").upper()
    if side not in {"BUY", "SELL"} or order not in {"MARKET", "LIMIT"}:
        return "Only BUY/SELL market or limit entries are published."
    entry = signal.get("entry")
    if entry is None or live_now is None:
        return "No live price is available to verify the entry."
    try:
        entry_price = float(entry)
        tolerance = max(abs(float(live_now)) * 0.0005, 0.00000001)
    except (TypeError, ValueError):
        return "The entry price is not readable."
    if order == "MARKET":
        if not bool(signal.get("trade_ready")):
            return "The market entry did not pass every gate; no TRADE NOW is published."
        if abs(entry_price - float(live_now)) > tolerance:
            return "The market entry has drifted from live price; no entry is published."
        return None
    # A BUY above market is a BUY STOP, and a SELL below market is a SELL STOP.
    if side == "BUY" and entry_price > float(live_now) + tolerance:
        return "A BUY entry above live price is a buy stop, not a limit; no signal is published."
    if side == "SELL" and entry_price < float(live_now) - tolerance:
        return "A SELL entry below live price is a sell stop, not a limit; no signal is published."
    return None


def to_waiting_limit(
    signal: dict[str, Any], live_now: float | None, atr: float | None, digits: int
) -> dict[str, Any]:
    """Turn a non-trade-ready market read into a true waiting limit order."""
    side = str(signal.get("direction") or "").upper()
    if side not in {"BUY", "SELL"} or live_now is None or not atr or signal.get("entry") is None:
        return signal
    min_gap = float(atr) * structural.MIN_LIMIT_DISTANCE_ATR
    max_gap = float(atr) * structural.MAX_LIMIT_DISTANCE_ATR
    ema20 = signal.get("ema20")
    if side == "BUY":
        target = float(live_now) - min_gap
        try:
            if ema20 is not None and float(ema20) < target:
                target = max(float(ema20), float(live_now) - max_gap)
        except (TypeError, ValueError):
            pass
    else:
        target = float(live_now) + min_gap
        try:
            if ema20 is not None and float(ema20) > target:
                target = min(float(ema20), float(live_now) + max_gap)
        except (TypeError, ValueError):
            pass
    try:
        delta = target - float(signal["entry"])
    except (TypeError, ValueError):
        return signal
    for key in ("entry", "stop", "tp1", "tp2", "tp3"):
        if signal.get(key) is not None:
            signal[key] = round(float(signal[key]) + delta, digits)
    signal["order_type"] = "LIMIT"
    signal["kind"] = "WAIT_FOR_ENTRY"
    signal["trade_ready"] = False
    signal["entry_vs_price_pct"] = round((signal["entry"] - float(live_now)) / float(live_now) * 100, 4)
    signal["limit_guard"] = {
        "moved": True,
        "min_atr": structural.MIN_LIMIT_DISTANCE_ATR,
        "note": "a market entry that did not pass every gate became a waiting limit",
    }
    signal.setdefault("warnings", []).append(
        "No trade-ready market entry; published as a waiting limit at least "
        f"{structural.MIN_LIMIT_DISTANCE_ATR:.1f}x ATR from live price, never a stop order."
    )
    return signal


def signal_from_setup(
    setup: structural.Setup,
    *,
    symbol: str,
    timeframe: str,
    live_now: float | None,
    source: str,
) -> dict[str, Any]:
    """The published plan, with the rung of the ladder it came from named.

    Nothing is re-derived here: the structural card already carries the levels, the
    trigger, the stop in ATR and which higher timeframe read it was measured against.
    """
    card = setup.card or {}
    entry, stop, tp1, tp2 = card["entry"], card["stop"], card["tp1"], card["tp2"]
    if card.get("tp3") is not None:
        tp3 = card["tp3"]
    else:
        from app.engines.targets import TP_R, ladder_prices

        info = market.symbol_info(symbol)
        tp1, tp2, tp3 = (
            round(value, info.digits) for value in ladder_prices(card["direction"], entry, abs(entry - stop), TP_R)
        )
    risk_distance = abs(entry - stop)
    order_type = str(card.get("order_type") or "MARKET")
    precision = gold_precision_verdict(symbol, setup.tier, card, timeframe)
    guard = symbol_alignment_guard(symbol, card, timeframe)
    if precision is not None:
        trade_ready = bool(precision["trade_ready"]) and bool(guard["passed"])
    else:
        trade_ready = bool(card.get("trade_ready", True)) and bool(guard["passed"])
    signal_kind = "TRADE_NOW" if order_type == "MARKET" else "WAIT_FOR_ENTRY"
    gated_ready = setup.tier == structural.TIER_GATED and trade_ready
    aligned_ready = (
        precision is not None
        and bool(precision.get("trade_ready"))
        and setup.tier == structural.TIER_ALIGNED_TRIGGER
    )
    if signal_kind == "TRADE_NOW" and not (gated_ready or aligned_ready):
        signal_kind = "PLAN"
    return {
        "direction": card["direction"],
        "entry": entry,
        "stop": stop,
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "rr_tp1": round(abs(tp1 - entry) / risk_distance, 2) if risk_distance else None,
        "rr_tp2": round(abs(tp2 - entry) / risk_distance, 2) if risk_distance else None,
        "rr_tp3": round(abs(tp3 - entry) / risk_distance, 2) if risk_distance else None,
        "kind": signal_kind,
        # A structural setup is entered when it triggers, so a market plan is a
        # market order; the pullback rung names the level it waits for instead.
        "order_type": order_type,
        "entry_vs_price_pct": (round((entry - live_now) / live_now * 100, 4) if live_now else None),
        "source": source,
        "factors": {"met": 0, "total": 0},
        "reasoning": structural.reasoning(
            card,
            symbol=symbol,
            timeframe=timeframe,
            label=market.symbol_info(symbol).label,
            tier=setup.tier,
        ),
        "trigger": card["trigger"],
        "stop_atr": card["stop_atr"],
        "htf_trend": card["htf_trend"],
        "ema20": card.get("ema20"),
        "ema50": card.get("ema50"),
        "strategy": "structural",
        "tier": setup.tier,
        "tier_label": structural.TIER_LABELS.get(setup.tier, setup.tier),
        "engine": structural.GATE_ENGINE,
        "engine_version": structural.ENGINE_VERSION,
        "engine_label": structural.ENGINE_LABEL,
        "strength": card.get("strength"),
        "grade": card.get("grade"),
        "trade_ready": trade_ready,
        "gold_precision": precision,
        "strength_factors": card.get("strength_factors") or [],
        "warnings": [
            *(card.get("warnings") or []),
            *([precision["reason"]] if precision and precision.get("reason") else []),
            *([] if precision is not None else [f"v25 symbol guard: {r}" for r in guard["reasons"]]),
        ],
        "rsi14": card.get("rsi14"),
        "adx14": card.get("adx14"),
        "extension_atr": card.get("extension_atr"),
        "quality": structural.TIER_QUALITY.get(setup.tier, "low"),
        "quality_note": (
            None
            if setup.tier == structural.TIER_GATED
            else "This plan did not pass every gate; it is published from a lower rung and labelled as such."
        ),
    }


def _agreement(signal_direction: str | None, htf: dict[str, Any]) -> str:
    """How the higher timeframe sits against the read: agreed or not."""    
    if not htf.get("available") or signal_direction not in {"BUY", "SELL"}:
        return "unknown"
    if htf.get("decision") == signal_direction:
        return "confirms"
    if htf.get("decision") in {"BUY", "SELL"}:
        return "conflicts"
    return "neutral"


async def run(
    db: Session,
    user: User,
    *,
    image_base64: str | None,
    image_mime: str | None,
    platform: str,
    symbol: str,
    timeframe: str,
    risk: str = "Medium",
    progress: Progress | None = None,
    router: Any = None,
) -> dict[str, Any]:
    """Analyse one screenshot. Returns the same payload the analyzer page reads."""
    report = progress or _noop
    router = chart_router if router is None else router
    # The image may correct these; the audit still needs to know what was asked for.
    requested_symbol = symbol
    requested_timeframe = timeframe

    report("upload", "Screenshot received", {"symbol": symbol, "timeframe": timeframe})

    image_block: dict[str, Any] = {"read": False, "reason": "no image was sent"}
    stages: list[dict[str, object]] = []

    # ── one snapshot, cited by everything below ──────────────────────────
    # The live series a read is allowed to look at: closed bars only, with a
    # fingerprint and a data-quality verdict. Both the image cross-check and the
    # engine read below are measured against this object, not against each other.
    live_snapshot = snap_mod.snapshot(symbol, timeframe)
    quality = snap_mod.data_quality(live_snapshot)
    # The unified data-quality contract (decision.assess) is the same verdict the
    # broadcaster and the card publisher use: invalid/future/gapped bars, a stale
    # feed or a blocked quote state veto publication.
    dq = decision.assess(
        symbol,
        timeframe,
        bars=[dict(bar) for bar in live_snapshot.bars],
        now_ms=now_ms(),
        require_quote=cfg.env != "test",
    )
    quality["unified"] = {
        "usable": dq["usable"],
        "reasons": dq["reasons"],
        "warnings": dq["warnings"],
        "problems": dq["problems"],
        "closed_bars_only": dq["closed_bars_only"],
        "provider": dq["provider"],
        "quote_status": dq["quote_status"],
        "session": dq["session"],
    }
    if not dq["usable"]:
        quality["usable"] = False
        quality["reason"] = quality.get("reason") or "; ".join(dq["reasons"])
    evidence = snap_mod.registry_for(live_snapshot)
    # The quality verdict travels in the payload rather than the stage list: the
    # stage order is a contract the analyzer page and its tests already depend on,
    # and a progress rail that starts with a data check would renumber every step.

    image_bars: list[dict[str, Any]] = []
    vision_cache_hit = False

    if image_base64 and image_mime:
        digest = hashlib.sha1(f"{id(router)}:{image_base64}".encode()).hexdigest()
        cached_entry = _VISION_CACHE.get(digest)
        vision_cache_hit = cached_entry is not None and time.time() - cached_entry[0] < 900
        report("vision", "Vision model reads the chart", {"cached": vision_cache_hit})
        if vision_cache_hit and cached_entry is not None:
            vision = cached_entry[1]
        else:
            vision = (
                None
                if router is None
                else await read_candles(
                    router,
                    f"data:{image_mime};base64,{image_base64}",
                    platform=platform,
                    hint_symbol=symbol,
                    hint_timeframe=timeframe,
                )
            )
            if vision is not None:
                _VISION_CACHE[digest] = (time.time(), vision)

        if vision is None:
            stages.append({"name": "Image read", "status": "unavailable"})
            image_block = {
                "read": False,
                "reason": (
                    "No vision-capable model answered. Pick the symbol and timeframe yourself; "
                    "the card below is the engine reading live bars, not the picture."
                ),
            }
        else:
            reading = vision.reading
            label = vision.provider or "vision model"
            stages.append({"name": f"Image read ({label}{', cached' if vision_cache_hit else ''})", "status": "done"})
            from_image = False
            if reading.symbol and reading.symbol in market.SYMBOLS:
                symbol = reading.symbol
                from_image = True
            if reading.timeframe and reading.timeframe in market.TIMEFRAMES:
                timeframe = reading.timeframe
                from_image = True
            step = market.TIMEFRAME_MINUTES.get(timeframe, 15) * 60_000
            end = floor_candle(now_ms(), timeframe)

            def _bars_from(source: Any) -> list[dict[str, Any]]:
                return [
                    {
                        "t": end - (len(source.candles) - 1 - index) * step,
                        "o": candle["o"],
                        "h": candle["h"],
                        "l": candle["l"],
                        "c": candle["c"],
                        "v": 0.0,
                    }
                    for index, candle in enumerate(source.candles)
                ]

            image_bars = _bars_from(vision)
            evidence.add(
                "observed",
                "vision",
                f"screenshot transcribed to {len(image_bars)} candles",
                value={"candles": len(image_bars), "provider": vision.provider},
                refs=("image",),
            )
            evidence.add(
                "inferred",
                "vision",
                f"model bias on the picture is {reading.bias}",
                value=reading.bias,
                refs=("image",),
            )
            image_block = {
                "read": True,
                "provider": vision.provider,
                "model": vision.model,
                "latency_ms": vision.latency_ms,
                "reading": reading.model_dump(),
                "summary": reading.summary(),
                "resolved_from_image": from_image,
                "candles_read": len(image_bars),
                "price_range": {"min": vision.price_min, "max": vision.price_max},
                "source": "transcribed from the screenshot (approximate), not provider data",
            }
            report("candles", "Candles transcribed", {"count": len(image_bars), "provider": vision.provider})

            # A transcription can sit a few percent off the live market. The shape
            # is what the engines read; the level is what the trader trades.
            live_reference = market.quote(symbol, now_ms())

            # ── vision quality audit ─────────────────────────────────────
            # Arithmetic checks on what the model reported: inverted levels, a price
            # outside its own axis, candles that disagree with the quoted price. A
            # model cannot satisfy these by writing more confidently.
            from app.engines.llm.vision_audit import audit_reading, consensus

            tolerance_pct = 0.25 if (live_reference or 0) < 10 else 0.75
            audit = audit_reading(
                reading,
                candles=image_bars,
                live_price=live_reference,
                price_min=vision.price_min,
                price_max=vision.price_max,
                symbol_hint=requested_symbol,
                timeframe_hint=requested_timeframe,
                stale_tolerance_pct=tolerance_pct,
            )

            # Every read earns a second opinion from a different provider. Two
            # independent reads agreeing is worth more than either model's own
            # confidence number; a disagreement means the image itself was ambiguous.
            # When the first provider's candles fail the arithmetic audit, the
            # second provider's series is adopted instead of throwing the picture away.
            if router is not None:
                try:
                    report("vision", "Second vision read (consensus check)", None)
                    second = await read_candles(
                        router,
                        f"data:{image_mime};base64,{image_base64}",
                        platform=platform,
                        hint_symbol=requested_symbol,
                        hint_timeframe=requested_timeframe,
                        exclude_providers=(vision.provider or "",),
                    )
                except Exception:
                    second = None
                if second is not None:
                    verdict = consensus(vision, second)
                    image_block["consensus"] = verdict
                    if verdict["agrees"]:
                        audit.checks.append(
                            type(audit.checks[0])(
                                "consensus",
                                "pass",
                                f"a second provider ({second.provider}) reached the same reading",
                            )
                        )
                    else:
                        audit.checks.append(
                            type(audit.checks[0])(
                                "consensus",
                                "warn",
                                "a second provider disagreed on "
                                + (", ".join(verdict["disputed_fields"]) or "the price"),
                            )
                        )
                    if not audit.usable_series and second.candles:
                        second_bars = _bars_from(second)
                        second_audit = audit_reading(
                            second.reading,
                            candles=second_bars,
                            live_price=live_reference,
                            price_min=second.price_min,
                            price_max=second.price_max,
                            symbol_hint=requested_symbol,
                            timeframe_hint=requested_timeframe,
                            stale_tolerance_pct=tolerance_pct,
                        )
                        if second_audit.usable_series and second_audit.score >= audit.score:
                            vision = second
                            image_bars = second_bars
                            audit = second_audit
                            image_block.update(
                                provider=second.provider,
                                model=second.model,
                                latency_ms=second.latency_ms,
                                reading=second.reading.model_dump(),
                                summary=second.reading.summary(),
                                candles_read=len(image_bars),
                                price_range={"min": second.price_min, "max": second.price_max},
                                series_adopted_from=second.provider,
                            )
                            evidence.add(
                                "observed",
                                "vision",
                                f"second provider ({second.provider}) supplied {len(image_bars)} usable candles",
                                value={"candles": len(image_bars), "provider": second.provider},
                                refs=("image",),
                            )

            image_block["quality"] = audit.to_dict()
            if not audit.usable_levels:
                image_block["reading"]["support"] = None
                image_block["reading"]["resistance"] = None
                image_block["levels_ignored"] = (
                    "support/resistance failed the quality audit: "
                    + ", ".join(check.id for check in audit.failures)
                )
            if not audit.usable_series:
                image_bars = []
                image_block["candles_read"] = 0
                image_block["series_ignored"] = (
                    "the transcribed candles failed the quality audit: "
                    + ", ".join(check.id for check in audit.failures)
                )

            image_close = image_bars[-1]["c"] if image_bars else None
            if live_reference and image_close:
                offset = round((image_close - live_reference) / live_reference * 100, 2)
                image_block["raw_offset_pct"] = offset
                image_block["live_price"] = round(live_reference, 6)
                if abs(offset) <= 5.0:
                    shift = live_reference - image_close
                    for bar in image_bars:
                        bar["o"] = round(bar["o"] + shift, 6)
                        bar["h"] = round(bar["h"] + shift, 6)
                        bar["l"] = round(bar["l"] + shift, 6)
                        bar["c"] = round(bar["c"] + shift, 6)
                    image_block["anchored_to_live"] = True
                    image_block["anchor_shift"] = round(shift, 6)
                    image_block["series_offset_pct"] = 0.0
                    if abs(offset) >= 0.3:
                        image_block["accuracy_warning"] = (
                            f"The transcribed candles were {offset:+.2f}% away from the live price "
                            f"({image_close} vs {live_reference}). They were shifted by {shift:+.2f} so the "
                            "levels match the market; the shape, not the absolute prices, is the picture's."
                        )
                else:
                    image_block["series_offset_pct"] = offset
                    image_block["accuracy_warning"] = (
                        f"The transcribed candles are {offset:+.2f}% away from the live price "
                        f"({image_close} vs {live_reference}); that is too far to correct, so the read is "
                        "shown but no levels are quoted from it."
                    )
    else:
        stages.append({"name": "Image read", "status": "skipped"})

    # ── history behind the picture ──────────────────────────────────────
    # A screenshot shows ~24 candles, and a strategy that needs 60 closed bars says
    # "not enough data" on every one of them. The picture supplies the shape of the
    # recent window; the feed supplies the history behind it. Both are at the same
    # price scale (the transcribed part was anchored above) and the block says so.
    image_candles = len(image_bars)
    history_bars = 0
    if image_bars and len(image_bars) < MIN_SERIES_BARS:
        step = market.TIMEFRAME_MINUTES.get(timeframe, 15) * 60_000
        first_t = int(image_bars[0]["t"])
        wanted = MIN_SERIES_BARS - len(image_bars)
        # Real feed bars first: they are the series the engines are measured against
        # and they sit on the live price scale. The deterministic tape is only a
        # fallback when the feed cannot reach back far enough.
        pool: dict[int, dict[str, Any]] = {}
        for bar in live_snapshot.bars:
            if int(bar["t"]) < first_t:
                pool[int(bar["t"])] = {
                    "t": int(bar["t"]),
                    "o": float(bar["o"]),
                    "h": float(bar["h"]),
                    "l": float(bar["l"]),
                    "c": float(bar["c"]),
                    "v": 0.0,
                }
        if len(pool) < wanted:
            try:
                extra = market.candles(symbol, timeframe, wanted + 12, end_ts=first_t - step, allow_tape=False)
            except Exception:  # a missing history is reported, not filled in
                extra = []
            for bar in extra:
                if int(bar["t"]) < first_t:
                    pool.setdefault(int(bar["t"]), dict(bar))
        older = [pool[key] for key in sorted(pool)][-wanted:]
        if older:
            history_bars = len(older)
            image_bars = older + image_bars
            image_block["history_bars"] = history_bars
            image_block["series_note"] = (
                f"{image_candles} candles came from the picture, {history_bars} from the live feed before it."
            )

    # ── screenshot evidence for the decision agent ──────────────────────
    # The vision reading (visible structure, zones, patterns, indicator states)
    # is evidence the final model should reason over together with the
    # transcribed series, not only a post-hoc cross-check.
    chart_read: dict[str, Any] | None = None
    if image_block.get("read") and isinstance(image_block.get("reading"), dict):
        seen_read = image_block["reading"]
        chart_read = {
            key: seen_read[key]
            for key in (
                "symbol",
                "timeframe",
                "trend",
                "bias",
                "last_price",
                "support",
                "resistance",
                "structure",
                "key_levels",
                "zones",
                "patterns",
                "indicators",
                "indicator_reads",
                "candle_notes",
                "notes",
                "confidence",
            )
            if seen_read.get(key) not in (None, "", [], {})
        }
        if image_block.get("price_difference_pct") is not None:
            chart_read["price_difference_pct"] = image_block["price_difference_pct"]

    # ── six agents ───────────────────────────────────────────────────────
    agent_outcome = None
    if len(image_bars) >= 20:
        report(
            "agents",
            "Six agents analyse the picture",
            {"candles": len(image_bars), "source": "image", "from_picture": image_candles},
        )
        agent_outcome = await six_agents.analyze_six(
            symbol,
            timeframe,
            bars=image_bars,
            market_entry_only=True,
            memory=desk_memory(db, symbol, timeframe),
            chart_read=chart_read,
        )
        tail = f" + {history_bars} feed" if history_bars else ""
        stages.append({"name": f"Six agents ({image_candles} image candles{tail})", "status": "done"})
        image_block["analysis_source"] = "image candles" + (" + feed history" if history_bars else "")
    else:
        if image_bars:
            image_block["candles_ignored"] = (
                f"Only {len(image_bars)} candles were readable; at least 20 are needed to analyse the picture."
            )
            image_bars = []
        report("agents", "Six agents analyse live bars", {"source": "live"})
        agent_outcome = await six_agents.analyze_six(
            symbol,
            timeframe,
            market_entry_only=True,
            memory=desk_memory(db, symbol, timeframe),
            chart_read=chart_read,
        )
        stages.append({"name": "Six agents (live bars)", "status": "done"})
        image_block["analysis_source"] = "live bars (the picture could not be transcribed)"

    agents_payload: dict | None = None
    signal_block: dict[str, Any] | None = None
    card_payload: dict
    if agent_outcome is not None:
        final = agent_outcome.final
        card_payload = {
            "symbol": symbol,
            "timeframe": timeframe,
            "kind": "TRADE_NOW" if final.decision in {"BUY", "SELL"} else "REFUSED",
            "direction": (
                "BUY"
                if final.decision == "BUY"
                else "SELL"
                if final.decision == "SELL"
                else analysis.NO_SETUP
            ),
            "entry": final.entry,
            "stop": final.stop,
            "tp1": final.tp1,
            "tp2": final.tp2,
            "tp3": getattr(final, "tp3", None),
            "rr": final.rr_tp1,
            "confidence": final.confidence,
            "refused": final.decision == "NO_SETUP",
            "refusal_reason": final.no_setup_reason,
            "reasoning": final.technical_summary,
            "source": "six agents on the uploaded chart",
            "strategy": None,
        }
        agents_payload = agent_outcome.model_dump()
        image_block["agrees"] = (
            None
            if not image_block.get("read")
            else (
                final.direction == ("BULLISH" if image_block["reading"]["bias"] == "bullish" else "BEARISH")
                if image_block["reading"]["bias"] != "neutral"
                else None
            )
        )
    else:  # pragma: no cover - analyze_six always returns an outcome
        card, _cached, snap = plans.create_card(db, user, symbol=symbol, timeframe=timeframe, source="chart_analyzer")
        stages.append({"name": "Engine", "status": "done"})
        card_payload = plans.serialize_card(card, snapshot=snap)

    # ── higher timeframe confirmation ────────────────────────────────────
    report("htf", f"Confirming {higher_timeframe(timeframe)}", None)
    htf_timeframe = higher_timeframe(timeframe)
    htf = _htf_block(symbol, htf_timeframe, timeframe)
    stages.append(
        {
            "name": f"Higher timeframe ({htf_timeframe})",
            "status": "done" if htf.get("available") else "unavailable",
        }
    )

    # A screenshot can be old: report its own prices and say when it is stale.
    if image_block.get("read"):
        seen = image_block.get("reading") or {}
        reading_price = seen.get("last_price") if isinstance(seen, dict) else None
        live_price = market.quote(symbol, now_ms())
        difference = None
        if reading_price and live_price:
            difference = round(abs(reading_price - live_price) / live_price * 100, 2)
        tolerance = 0.25 if live_price < 10 else 0.75
        stale = difference is not None and difference > tolerance
        image_block["live_price"] = round(live_price, 6) if live_price else None
        image_block["price_difference_pct"] = difference
        image_block["stale"] = {
            "detected": stale,
            "tolerance_pct": tolerance,
            "message": (
                f"The screenshot is {difference}% away from the live price ({reading_price} vs {live_price})."
                if stale
                else None
            ),
        }

    # ── the desk's own signal, independent of the model ──────────────────
    report("signal", "Building the signal", None)
    offset = image_block.get("series_offset_pct")
    offset_value = float(offset) if isinstance(offset, (int, float)) else None
    too_far = offset_value is not None and abs(offset_value) >= 1.0
    live_now = market.quote(symbol, now_ms())
    if too_far:
        # A picture that far off the market cannot supply a level, but it must not
        # cost the read its plan: the live series below supplies the candles, and
        # the payload says so.
        evidence.add(
            "uncertain",
            "vision",
            f"the transcribed series sits {offset_value:+.2f}% from the live price"
            if offset_value is not None
            else "the transcribed series sits far from the live price",
            value=offset_value,
            detail="the plan is built on the live series instead of the picture",
        )
    # The signal slot used to carry engine.analyze()'s card straight through, even
    # when the desk's own candidate gate refused that card (three published cards on
    # 14 Dec were refused and all three stopped out in 1-2 bars). What is quoted now
    # is a structural card that has to survive the candidate audit before it is shown.
    #
    # The gate is a ladder, not a wall: the analyzer used to answer "no setup" whenever
    # one of trend / higher timeframe / trigger did not fire, which on a real chart is
    # most of the time. Each rung still names what it could not confirm, so the trader
    # sees the quality of the plan rather than a blank card.
    signal_bars = list(live_snapshot.bars) if (too_far or not image_bars) else image_bars
    if not signal_bars:
        signal_bars = list(live_snapshot.bars)
    digits = market.symbol_info(symbol).digits
    setup = None
    withheld_reason: str | None = None
    try:
        htf_live = decision.fetch_htf_bars(symbol, timeframe) if decision.higher_timeframe(timeframe) else None
        setup = structural.evaluate_any(
            symbol=symbol,
            timeframe=timeframe,
            bars=signal_bars,
            digits=digits,
            price=live_now,
            htf_bars=htf_live,
        )
        if setup.found:
            signal_block = signal_from_setup(
                setup,
                symbol=symbol,
                timeframe=timeframe,
                live_now=live_now,
                source=(
                    "live bars (the picture is too far from the market)"
                    if too_far
                    else image_block.get("analysis_source") or ("image candles" if image_bars else "live bars")
                ),
            )
            card = setup.card or {}
            evidence.add(
                "confirmed" if setup.tier == structural.TIER_GATED else "observed",
                "structural.setup",
                f"{card['direction']} {card['trigger']} at {card['entry']} ({setup.tier})",
                value={
                    "entry": card["entry"],
                    "stop": card["stop"],
                    "tp1": card["tp1"],
                    "tp2": card["tp2"],
                    "tp3": card.get("tp3"),
                    "rr_tp1": signal_block["rr_tp1"],
                    "stop_atr": card["stop_atr"],
                    "tier": setup.tier,
                    "quality": signal_block["quality"],
                },
                detail=card["trigger_note"],
            )
        else:
            withheld_reason = setup.reason
            evidence.add(
                "observed",
                "structural.setup",
                "no setup could be built on this series",
                detail=withheld_reason,
            )
    except Exception as exc:  # a structural failure is information, not a crash
        withheld_reason = f"The structural check could not run ({type(exc).__name__}: {exc})."
        stages.append({"name": "Desk signal", "status": f"unavailable ({type(exc).__name__})"})

    # The card the engine would have published stays available as context, clearly
    # labelled, so the read still shows what the desk's own model wanted.
    engine_card = None
    try:
        engine_card = engine.analyze(
            symbol=symbol,
            timeframe=timeframe,
            playbook="Auto (AI picks best)",
            risk=risk,
            mode="Intraday",
            candle_ts=int(signal_bars[-1]["t"]) if signal_bars else floor_candle(now_ms(), timeframe),
            # Only the series the plan was actually built on: a picture that was too
            # far from the market is already replaced by live bars above.
            bars=signal_bars if (image_bars and not too_far) else None,
            bars_source="image" if (image_bars and not too_far) else "feed",
        )
        evidence.add(
            "observed",
            "engine.analyze",
            (
                f"the desk card would be {engine_card.direction} {engine_card.kind} "
                f"at {engine_card.entry} (context only)"
            ),
            value={
                "entry": engine_card.entry,
                "stop": engine_card.stop,
                "tp1": engine_card.tp1,
                "tp2": engine_card.tp2,
                "tp3": engine_card.tp3,
            },
        )
    except Exception:  # context is optional; losing it must not cost the read
        engine_card = None

    # The bottom rung: the desk's own live card, only when the structural read could
    # not be built at all (too few bars, no ATR). It is repaired and audited like any
    # other plan, so the read is never left without a priced answer.
    if (
        signal_block is None
        and engine_card is not None
        and not engine_card.refused
        and engine_card.direction in {"BUY", "SELL"}
        and engine_card.entry
        and engine_card.stop
        and engine_card.tp1
        and engine_card.tp2
        and engine_card.tp3
    ):
        repaired = structural.repair(
            {
                "direction": engine_card.direction,
                "entry": engine_card.entry,
                "stop": engine_card.stop,
                "tp1": engine_card.tp1,
                "tp2": engine_card.tp2,
                "tp3": engine_card.tp3,
                "order_type": "MARKET",
            },
            price=live_now,
            atr=setup.atr if setup is not None and setup.atr else None,
            digits=digits,
        )
        engine_setup = structural.Setup(
            {
                **repaired,
                "trigger": "engine",
                "trigger_note": "the structural series was unreadable, so this is the desk engine's own card",
                "stop_atr": repaired.get("stop_atr") or 0.0,
                "htf_trend": "undecided",
                "range_high": repaired["entry"],
                "range_low": repaired["entry"],
                "swing": repaired["stop"],
                "stop_capped": False,
                "tier": structural.TIER_ENGINE,
                "tier_label": structural.TIER_LABELS[structural.TIER_ENGINE],
                "quality": structural.TIER_QUALITY[structural.TIER_ENGINE],
            },
            "",
            setup.atr if setup is not None else None,
            structural.TIER_ENGINE,
        )
        signal_block = signal_from_setup(
            engine_setup,
            symbol=symbol,
            timeframe=timeframe,
            live_now=live_now,
            source="desk engine (structural read unavailable)",
        )
        signal_block["strategy"] = "engine"
        evidence.add(
            "observed",
            "engine.analyze",
            f"published as the plan because no structural card could be built ({withheld_reason or 'no reason given'})",
            value={"entry": signal_block["entry"], "stop": signal_block["stop"], "tp1": signal_block["tp1"]},
        )

    # The floor of the ladder: the Chart Analyzer answers every read, so when no
    # series and no engine card survived, the plan is sized from the live price and
    # the last measured volatility. This is the only rung that can exist with no bars.
    if signal_block is None:
        floor_price = live_now or (float(live_snapshot.bars[-1]["c"]) if live_snapshot.bars else None)
        floor_setup = structural.evaluate_at(
            price=float(floor_price or 0.0),
            atr=atr_of(live_snapshot.bars) if live_snapshot.bars else None,
            digits=digits,
            side="BUY" if engine_card is None or engine_card.direction != "SELL" else "SELL",
            note="no closed series was readable, so the plan is sized from the live price",
        )
        if floor_setup.found:
            setup = floor_setup
            signal_block = signal_from_setup(
                floor_setup,
                symbol=symbol,
                timeframe=timeframe,
                live_now=live_now,
                source="live price (no closed series was readable)",
            )
            evidence.add(
                "uncertain",
                "structural.setup",
                "the plan is sized from the live price because no series could be read",
                value={"entry": signal_block["entry"], "stop": signal_block["stop"]},
                detail=withheld_reason,
            )

    if signal_block is not None:
        stages.append({
            "name": f"Desk signal ({signal_block.get('tier') or 'structural'})",
            "status": "done",
        })
    else:
        # The stage is always reported: a read that withheld its signal must say so
        # in the step list, not leave the trader guessing why there is no plan.
        stages.append({"name": "Desk signal", "status": "withheld"})

    # ── the four candidates, from this setup ────────────────────────────
    # BUY NOW / SELL NOW / BUY LIMIT / SELL LIMIT are all evaluated, and the
    # strongest survivor is published. A limit is only offered when a structure
    # supplies the level — the desk never invents a price to rest an order at.
    candidate_report: dict[str, Any] | None = None
    ict_now = (signal_block or {}).get("factors") or {}
    zone = None
    quality_source = "none"
    # The board is always ranked. With a gated setup it is the audit that decides
    # whether the setup may be published; without one it is the honest "why nothing
    # here is tradeable" table, and it never reaches the signal slot.
    candidate_audit: dict[str, Any] | None = signal_block
    if (
        candidate_audit is None
        and engine_card is not None
        and not engine_card.refused
        and engine_card.direction in {"BUY", "SELL"}
    ):
        candidate_audit = {
            "direction": engine_card.direction,
            "entry": engine_card.entry,
            "stop": engine_card.stop,
            "tp1": engine_card.tp1,
            "tp2": engine_card.tp2,
            "tp3": engine_card.tp3,
            "source": "engine context",
            "factors": {},
        }
    if candidate_audit and candidate_audit.get("direction") in {"BUY", "SELL"}:
        digits = market.symbol_info(symbol).digits
        atr_now = (setup.atr if setup is not None and setup.atr else None) or (
            abs(candidate_audit["stop"] - candidate_audit["entry"]) / 1.5
        )
        plan_ict = None
        try:
            plan_ict = engine_checks_zone(symbol, timeframe, live_snapshot.bars)
        except Exception:  # a zone lookup failing must not lose the whole read
            plan_ict = None
        if plan_ict:
            zone = plan_ict.get("zone")
            quality_source = plan_ict.get("source") or "engine"
        if zone is None and image_block.get("reading"):
            reading = image_block["reading"]
            for key in ("support", "resistance"):
                level = reading.get(key)
                if isinstance(level, (int, float)) and level > 0:
                    zone = {"kind": f"chart {key}", "level": float(level)}
                    quality_source = "vision"
                    break
        def _evaluate(levels: dict[str, Any]) -> dict[str, Any]:
            return candidate_engine.evaluate(
                direction=levels["direction"],
                price=live_now or levels["entry"],
                atr=atr_now,
                digits=digits,
                stop=levels["stop"],
                tp1=levels["tp1"],
                tp2=levels["tp2"],
                tp3=levels.get("tp3"),
                zone=zone,
                zone_quality=0.6 if quality_source == "vision" else 1.0,
                range_position=(ict_now or {}).get("range_position"),
            )

        candidate_report = _evaluate(candidate_audit)
        if signal_block is not None and candidate_report.get("status") != "SIGNAL":
            # One repair, then the audit is final. Geometry goes stale for one reason
            # in practice — the entry drifted off the live price when the picture was
            # anchored — and moving the entry to the price now keeps the risk distance
            # and the R multiples, which is what the audit is actually checking.
            repaired = structural.repair(
                {
                    "direction": candidate_audit["direction"],
                    "entry": candidate_audit["entry"],
                    "stop": candidate_audit["stop"],
                    "tp1": candidate_audit["tp1"],
                    "tp2": candidate_audit["tp2"],
                    "tp3": candidate_audit.get("tp3"),
                    "order_type": "MARKET",
                },
                price=live_now,
                atr=atr_now,
                digits=digits,
            )
            if repaired != candidate_audit:
                for key in ("entry", "stop", "tp1", "tp2", "tp3"):
                    signal_block[key] = repaired[key]
                risk_distance = abs(signal_block["entry"] - signal_block["stop"])
                for index in range(1, 4):
                    level = signal_block.get(f"tp{index}")
                    signal_block[f"rr_tp{index}"] = (
                        round(abs(level - signal_block["entry"]) / risk_distance, 2)
                        if risk_distance and level is not None
                        else None
                    )
                signal_block["entry_vs_price_pct"] = (
                    round((signal_block["entry"] - live_now) / live_now * 100, 4) if live_now else None
                )
                signal_block["repaired"] = True
                signal_block["stop_atr"] = repaired.get("stop_atr") or signal_block.get("stop_atr")
                evidence.add(
                    "observed",
                    "candidates",
                    "the entry was moved to the price now to satisfy the level audit",
                    value={"entry": signal_block["entry"], "stop": signal_block["stop"]},
                )
                candidate_report = _evaluate(signal_block)
        if signal_block is None:
            candidate_report["enforced"] = False
            candidate_report["note"] = (
                f"{candidate_report.get('note') or ''} (context only: no gated setup to publish)".strip()
            )
    if signal_block is not None and candidate_report is not None:
        signal_block["signal_type"] = candidate_report.get("signal_type")
        signal_block["candidate_note"] = candidate_report.get("note")
        if candidate_report.get("status") != "SIGNAL":
            # The plan is not deleted. The analyzer answers every read, so the audit's
            # objection travels with the plan instead: the card is marked weak and the
            # note names the check that failed. Silence here would be the bug this
            # desk was built to stop repeating.
            signal_block["audit_refused"] = True
            signal_block["quality"] = "low"
            signal_block["quality_note"] = (
                "The desk's level audit objects to this geometry: "
                f"{candidate_report.get('note') or 'no candidate survived'}. Published anyway, at low quality."
            )
            evidence.add(
                "uncertain",
                "candidates",
                "the level audit objected to the published geometry; the plan is kept and marked weak",
                value={"status": candidate_report.get("status")},
                detail=candidate_report.get("note"),
            )
        elif candidate_report.get("order_type") == "LIMIT" and signal_block.get("strategy") != "structural":
            # An adopted limit keeps the card's stop and targets and moves only the
            # entry, exactly what the ranking compared. A structural card is entered
            # at its trigger, so only the engine's own card may be re-priced.
            signal_block["order_type"] = "LIMIT"
            signal_block["entry"] = candidate_report["entry"]
            for key in ("tp1", "tp2", "tp3"):
                if candidate_report.get(key) is not None:
                    signal_block[key] = candidate_report[key]
            risk_distance = abs(signal_block["entry"] - signal_block["stop"])
            for index in range(1, 4):
                level = signal_block.get(f"tp{index}")
                signal_block[f"rr_tp{index}"] = (
                    round(abs(level - signal_block["entry"]) / risk_distance, 2)
                    if risk_distance and level is not None
                    else None
                )
    # Any limit order (structural or adopted from a candidate) must rest far
    # enough from the live price to be a real waiting order. If it is closer
    # than MIN_LIMIT_DISTANCE_ATR, move the plan away from price as a block so
    # the R multiples stay intact instead of filling the moment MT5 opens.
    if (
        signal_block is not None
        and str(signal_block.get("order_type") or "").upper() == "LIMIT"
        and live_now
        and atr_now
    ):
        direction = str(signal_block.get("direction") or "").upper()
        min_gap = float(atr_now) * structural.MIN_LIMIT_DISTANCE_ATR
        entry = float(signal_block["entry"])
        gap = (live_now - entry) if direction == "BUY" else (entry - live_now)
        if direction in {"BUY", "SELL"} and gap < min_gap:
            delta = min_gap - gap
            shift = -delta if direction == "BUY" else delta
            for key in ("entry", "stop", "tp1", "tp2", "tp3"):
                if signal_block.get(key) is not None:
                    signal_block[key] = round(float(signal_block[key]) + shift, digits)
            signal_block["entry_vs_price_pct"] = (
                round((signal_block["entry"] - live_now) / live_now * 100, 4) if live_now else None
            )
            signal_block["limit_guard"] = {
                "moved": True,
                "min_atr": structural.MIN_LIMIT_DISTANCE_ATR,
                "note": "limit entry was moved away from live price to avoid an instant fill",
            }
            signal_block.setdefault("warnings", []).append(
                f"Limit entry moved away from live price to at least "
                f"{structural.MIN_LIMIT_DISTANCE_ATR:.1f}x ATR: a limit too close to price fills too fast."
            )
            candidate_report = _evaluate(signal_block)
    # v26 publication rule: every scan yields a signal, but only two forms.
    # A market read that failed a gate becomes a true waiting limit (never a
    # buy/sell stop); a correctly-sided limit may always be published.
    if signal_block is not None:
        order = str(signal_block.get("order_type") or "").upper()
        if order == "MARKET" and not bool(signal_block.get("trade_ready")):
            signal_block = to_waiting_limit(signal_block, live_now, atr_now, digits)
            candidate_report = _evaluate(signal_block)
        reason = non_actionable_reason(signal_block, live_now)
        if reason:
            withheld_reason = reason
            signal_block = None
            for stage in stages:
                if str(stage.get("name") or "").startswith("Desk signal"):
                    stage["status"] = "withheld"
            evidence.add("uncertain", "publication", reason, value=None)

    if candidate_report is not None:
        evidence.add(
            "inferred",
            "candidates",
            (
                f"{candidate_report.get('signal_type')} chosen from four candidates"
                if candidate_report.get("status") == "SIGNAL"
                else "WAITING FOR VALID ENTRY: no candidate survived"
            ),
            value={
                "status": candidate_report.get("status"),
                "best": (candidate_report.get("best") or {}).get("kind"),
                "evaluated": candidate_report.get("evaluated"),
            },
            detail=candidate_report.get("note"),
        )

    # ── what the model drew vs what the engines measured ─────────────────
    # The offset check catches a bad transcription; this catches a confident drawing
    # of levels that no engine can find anywhere near the quoted price.
    cross_report = None
    if image_block.get("read") and image_block.get("reading"):
        from app.engines.llm.vision_cross import cross_check as _cross_check

        zone_block = None
        try:
            zone_block = engine_checks_zone(symbol, timeframe, tuple(live_snapshot.bars))
        except Exception:
            zone_block = None
        zones = [float(zone_block["zone"]["level"])] if zone_block and zone_block.get("zone") else []
        references = (
            [
                float(signal_block[key])
                for key in ("stop", "tp1", "tp2", "tp3")
                if signal_block.get(key) is not None
            ]
            if signal_block
            else []
        )
        cross_report = _cross_check(
            reading=image_block["reading"],
            price=live_now,
            atr=atr_of(live_snapshot.bars),
            zones=zones,
            reference_levels=references,
            engine_bias=(signal_block or {}).get("direction"),
        )
        evidence.add(
            "confirmed" if cross_report.agreement == "agrees" else "uncertain",
            "vision.cross",
            f"vision levels cross-checked: {cross_report.corroborated} corroborated (score {cross_report.score})",
            value=cross_report.score,
            detail="; ".join(cross_report.notes[:2]) or None,
        )
        image_block["cross_check"] = cross_report.as_payload()

    # ── the case against the read, and the intel behind it ───────────────
    # Built from evidence the read already recorded, never from a prompt: a counter
    # view that cannot be traced to a row is worse than none.
    htf_state = _agreement((signal_block or {}).get("direction"), htf)

    # ── real providers, and an honest report when one is silent ──────────
    headline_rows: list[dict[str, Any]] = []
    try:
        feed = desk_llm_service.symbol_news(symbol) or {}
        for row in feed.get("items") or []:
            headline_rows.append(
                {
                    "title": row.get("title"),
                    "source": row.get("source"),
                    "url": row.get("url"),
                    "published_at": row.get("published_at") or row.get("ts"),
                    "category": row.get("category") or "economic",
                    "impact": row.get("impact"),
                }
            )
    except Exception:  # a dead headline feed must not cost the read
        feed = None
    try:
        macro_rows = desk_llm_service.macro_context(symbol) or {}
    except Exception:
        macro_rows = {}

    intel_news = intel.news_intel(headline_rows, now=now_ms(), asset=symbol)
    intel_fundamentals = intel.fundamentals(asset_class_for(symbol), macro_rows)
    feeling = macro_rows.get("fear_greed") or {}
    intel_sentiment = intel.sentiment_view(
        fear_greed=feeling.get("value") if feeling.get("available") else None,
    )
    intel.record_on(
        evidence,
        news=intel_news,
        fundamentals_block=intel_fundamentals,
        sentiment=intel_sentiment,
    )
    counter_block = counter_engine.counter_view(
        direction=(signal_block or {}).get("direction") or analysis.NO_SETUP,
        evidence=[
            {"label": row.claim.split(" at ")[0], "state": ""} for row in evidence.items if row.kind == "observed"
        ],
        conflicts=list((signal_block or {}).get("conflicts") or []),
        htf_agreement=htf_state,
        market_closed=bool(quality.get("market_closed")),
        news_fresh=intel_news["fresh"],
    )

    htf["agreement"] = _agreement(signal_block["direction"] if signal_block else None, htf)
    if signal_block is not None:
        gold_precision = signal_block.get("gold_precision")
        if isinstance(gold_precision, dict) and gold_precision.get("trade_ready"):
            audit_ok = candidate_report is None or candidate_report.get("status") == "SIGNAL"
            vision_agrees = image_block.get("agrees") if image_block.get("read") else None
            live_guard = gold_precision_live_checks(
                signal_block,
                agent_outcome,
                htf_state,
                data_usable=bool(quality.get("usable")),
                audit_ok=bool(audit_ok),
                vision_agrees=vision_agrees,
            )
            gold_precision["live"] = live_guard
            if not live_guard["passed"]:
                gold_precision["trade_ready"] = False
                gold_precision["reason"] = "Gold Precision v19 live guard: " + "; ".join(live_guard["reasons"])
                signal_block["trade_ready"] = False
                signal_block["kind"] = "PLAN"
                signal_block["warnings"] = [
                    *(signal_block.get("warnings") or []),
                    gold_precision["reason"],
                ]
    # One decider: the structural ladder owns kind, side and levels. The LLM/six-agent
    # verdict is commentary — a disagreement is recorded as a conflict, never shown as
    # a second plan or a refusal next to a live structural setup.
    if signal_block is not None:
        tier = signal_block.get("tier")
        order_type = signal_block.get("order_type")
        card_payload.update(
            {
                "kind": "TRADE_NOW"
                if str(signal_block.get("order_type") or "").upper() == "MARKET"
                else "LIMIT",
                "direction": signal_block.get("direction"),
                "entry": signal_block.get("entry"),
                "stop": signal_block.get("stop"),
                "tp1": signal_block.get("tp1"),
                "tp2": signal_block.get("tp2"),
                "tp3": signal_block.get("tp3"),
                "rr": signal_block.get("rr_tp1"),
                "confidence": signal_block.get("confidence"),
                "refused": False,
                "refusal_reason": None,
                "tier": tier,
                "tier_label": structural.TIER_LABELS.get(tier) if isinstance(tier, str) else None,
                "engine": structural.GATE_ENGINE,
                "engine_version": structural.ENGINE_VERSION,
                "engine_label": structural.ENGINE_LABEL,
                "order_type": order_type,
                "strength": signal_block.get("strength"),
                "grade": signal_block.get("grade"),
                "trade_ready": signal_block.get("trade_ready", True),
                "strength_factors": signal_block.get("strength_factors", []),
                "warnings": signal_block.get("warnings", []),
                "source": "shared structural gate ladder",
            }
        )
        if agent_outcome is not None:
            final_decision = agent_outcome.final
            llm_side = (
                "BUY"
                if final_decision.decision in {"BUY", "BUY_LIMIT"}
                else "SELL"
                if final_decision.decision in {"SELL", "SELL_LIMIT"}
                else analysis.NO_SETUP
            )
            signal_block["llm_verdict"] = {
                "decision": final_decision.decision,
                "side": llm_side,
                "confidence": final_decision.confidence,
                "agrees": llm_side == signal_block.get("direction"),
                "provenance": (final_decision.validation or {}).get("provenance"),
            }
            if llm_side != signal_block.get("direction"):
                signal_block["llm_conflict"] = True
                existing_conflicts = list(signal_block.get("conflicts") or [])
                existing_conflicts.append(
                    f"LLM verdict {final_decision.decision} disagrees with the structural "
                    f"{signal_block.get('direction')} plan; the structural plan is authoritative."
                )
                signal_block["conflicts"] = existing_conflicts
                card_payload["llm_conflict"] = True
            else:
                card_payload["llm_conflict"] = False
    else:
        # No priced order is shown when the read is not actionable. Keep the
        # commentary but clear the levels so no PLAN/buy-stop can be traded.
        refusal = (
            withheld_reason
            or card_payload.get("refusal_reason")
            or "No trade-ready market or limit setup on this bar."
        )
        card_payload.update(
            {
                "kind": "REFUSED",
                "direction": analysis.NO_SETUP,
                "entry": None,
                "stop": None,
                "tp1": None,
                "tp2": None,
                "tp3": None,
                "rr": None,
                "confidence": None,
                "refused": True,
                "refusal_reason": refusal,
                "tier": None,
                "tier_label": None,
                "order_type": None,
                "trade_ready": False,
            }
        )
    if signal_block is not None and not dq["usable"]:
        signal_block["publication_blocked"] = list(dq["reasons"] or ["data quality"])
        signal_block["quality"] = "low"
        signal_block["quality_note"] = "data quality blocks publication: " + "; ".join(
            signal_block["publication_blocked"]
        )
        quality["usable"] = False

    # The structural evidence is recorded before candidate repair, limit clamping
    # and the market->waiting-limit conversion. Refresh its level block once from
    # the final order so the evidence cannot cite a stale rr_tp1/entry.
    if signal_block is not None:
        from dataclasses import replace as _replace

        final_level_value = {
            "entry": signal_block.get("entry"),
            "stop": signal_block.get("stop"),
            "tp1": signal_block.get("tp1"),
            "tp2": signal_block.get("tp2"),
            "tp3": signal_block.get("tp3"),
            "rr_tp1": signal_block.get("rr_tp1"),
        }
        for index, item in enumerate(evidence.items):
            value = getattr(item, "value", None)
            if item.source == "structural.setup" and isinstance(value, dict) and "rr_tp1" in value:
                evidence.items[index] = _replace(item, value={**value, **final_level_value})

    # Persist the final, post-audit order as an ordinary desk Signal so Chart
    # Analyzer reads appear in the Signals feed, grading and track record. The
    # helper owns dedupe and must degrade to no persistence for db=None/stubs.
    signal_id: str | None = None
    if signal_block is not None:
        analyzer_source = "chart_analyzer_image" if image_bars else "chart_analyzer_live"
        persisted_signal = plans.publish_chart_signal(
            db,
            user,
            signal_block,
            symbol=symbol,
            timeframe=timeframe,
            analyzer_source=analyzer_source,
        )
        if persisted_signal is not None:
            signal_id = str(getattr(persisted_signal, "id", "") or "") or None
            signal_block["signal_id"] = signal_id
            card_payload["signal_id"] = signal_id

    history_id: str | None = None
    if agent_outcome is not None:
        history_id = agent_history.from_outcome(
            db,
            agent_outcome,
            symbol=symbol,
            timeframe=timeframe,
            source="chart_analyzer_image" if image_bars else "chart_analyzer_live",
            user_id=user.id,
            card_id=None,
        ).id

    report("verdict", "Verdict", {"decision": agent_outcome.final.decision if agent_outcome else None})
    stages.append({"name": "Verdict", "status": "done"})

    return {
        "engine": structural.GATE_ENGINE,
        "engine_version": structural.ENGINE_VERSION,
        "engine_label": structural.ENGINE_LABEL,
        "analyzer_version": "26.0.0",
        "analyzer_label": GOLD_PRECISION_LABEL if symbol.upper() == "XAUUSD" else "Chart Analyzer v26",
        "stages": stages,
        "snapshot": live_snapshot.as_payload(),
        "data_quality": quality,
        "evidence": evidence.as_payload(),
        "evidence_summary": evidence.summary(),
        "checked": f"{platform} screenshot · {symbol} · {timeframe}",
        "symbol": symbol,
        "timeframe": timeframe,
        "image": image_block,
        "screenshot_stored": False,
        "card": card_payload,
        "signal": signal_block,
        "candidates": candidate_report,
        "counter": counter_block.as_payload(),
        "sections": sections_from(outcome=agent_outcome, htf=htf, vision_cross=cross_report),
        "vision_cross": cross_report.as_payload() if cross_report else None,
        "intel": {
            "news": intel_news,
            "fundamentals": intel_fundamentals,
            "sentiment": intel_sentiment.as_payload(),
        },
        "signal_withheld": (
            f"The transcribed series is {offset:+.2f}% away from the live price, so no entry is quoted "
            "from it. Upload a chart with a readable price axis, or read the live bars."
            if too_far
            else (None if signal_block is not None else (withheld_reason or "No gated setup on this bar."))
        ),
        "htf": htf,
        "agents": agents_payload,
        "history_id": history_id,
        "signal_id": signal_id,
        "usage": usage.snapshot(db, user).as_dict() if user is not None else None,
    }


def consume_quota(db: Session, user: User) -> None:
    """Charge the read before the slow work starts, never after it fails."""
    usage.consume_screenshot(db, user)
    usage.consume_analyzer_read(db, user)
    usage.charge_credits(db, user, cfg.credit_analyzer_read, "a chart read")
