"""Grading and the track record.

The rules are deliberately unflattering, because a track record is only worth
reading if it is hard to flatter:

* An entry that never filled is **not** a result. It is listed, never counted.
* A filled trade that reaches the horizon is marked to market and counted as
  ``timed_out``; an unfilled plan remains outside the result set.
* When one bar touches both the stop and a target, the **stop** wins.
* The current ladder scales out in thirds: TP1 banks one third and moves the stop
  to entry, TP2 banks the next third and leaves a runner to TP3. A runner stopped
  after TP1 books ``tp1_sl``; after TP2 it books ``tp2_sl``. Legacy two-target
  rows bank half at TP1 and grade the runner to TP2.
* Anything we cannot decide from price data is reported *beside* the rate, never
  inside it, in either direction.
* Older signals recorded without TP2/TP3 keep their legacy single/two-target rule.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session as DBSession

from app.core.config import settings as cfg
from app.core.timeutil import now_ms
from app.models import Signal
from app.services import market

log = logging.getLogger("spt.grading")

HORIZON_MS = 24 * 60 * 60 * 1000  # legacy default; every timeframe uses horizon_ms()
#: Bars a trade may stay open before it is marked to market and closed.
HORIZON_BARS = 30
RESULT_STATES = ("tp3", "tp2", "tp2_sl", "tp1_sl", "sl", "timed_out")
#: Signal kinds that are market orders (filled at the publication quote).
MARKET_KINDS = {"TRADE_NOW", "SIGNAL", "BUY", "SELL"}


def horizon_ms(timeframe: str) -> int:
    """Timeframe-aware evaluation horizon: at least 24h, 30 bars, capped at 30 days.

    15m -> 24h, 1h -> 30h, 4h -> 5 days, 1d -> 30 days. A fixed 24h horizon closed
    4h/1d trades before their own bar count could resolve them.
    """
    minutes = market.TIMEFRAME_MINUTES.get(timeframe, 15)
    step = minutes * 60_000
    return max(HORIZON_MS, min(30 * 86_400_000, HORIZON_BARS * step))


def _order_mode(signal: Signal, order_type: str | None) -> str:
    explicit = (order_type or getattr(signal, "order_type", None) or "").strip().upper()
    if explicit in {"MARKET", "LIMIT"}:
        return explicit
    kind = str(getattr(signal, "kind", "") or "").strip().upper()
    return "MARKET" if kind in MARKET_KINDS else "LIMIT"


def friction_r(
    symbol: str, entry: float, stop: float, *, spread: float | None = None, slippage: float | None = None
) -> float:
    """Round-trip friction in R: spread once plus slippage on both fills.

    Defaults come from the instrument's own pip (one pip spread, half a pip of
    slippage per side), so costs scale with the instrument instead of assuming
    gold-sized ticks on an FX pair.
    """
    risk = abs(float(entry) - float(stop))
    if risk <= 0:
        return 0.0
    info = market.symbol_info(symbol)
    pip = float(getattr(info, "pip", 0.0) or 0.0)
    if pip <= 0:
        return 0.0
    spread_cost = pip if spread is None else max(0.0, float(spread))
    slip = pip * 0.5 if slippage is None else max(0.0, float(slippage))
    return round((spread_cost + 2.0 * slip) / risk, 4)


def _bars(signal: Signal, start_ms: int, end_ms: int) -> list[dict]:
    minutes = market.TIMEFRAME_MINUTES.get(signal.timeframe, 15)
    step = minutes * 60_000
    count = max(1, min(1500, int((end_ms - start_ms) // step) + 2))
    # Production grades on real provider history only. In SPT_ENV=test the explicit
    # deterministic tape fixture is allowed (test-only; never in dev/prod) so grading
    # unit tests do not depend on provider availability.
    return market.candles(signal.symbol, signal.timeframe, count, end_ts=end_ms, allow_tape=None)


def _forward_bars(forward_bars: list[dict] | None, signal: Signal, start_ms: int, end_ms: int) -> list[dict]:
    """Closed bars for the episode, filtered to (publication, horizon].

    The window filter applies to bars fetched from the provider too, not only to
    an injected list. The live candle cache (and some providers) hand back the
    last N bars regardless of the requested end, and while the market is closed
    those are the bars of the *previous* session. Grading those as forward bars
    filled plans and booked stops against price action that happened before the
    signal was published (every weekend plan came back ``sl`` with a
    ``closed_at`` earlier than ``opened_at``). A bar that started before
    publication but closes after it is kept: that is the bar the publication
    quote lives in.
    """
    bars = _bars(signal, start_ms, end_ms) if forward_bars is None else forward_bars
    step = market.TIMEFRAME_MINUTES.get(signal.timeframe, 15) * 60_000
    out: list[dict] = []
    seen: set[int] = set()
    for bar in bars:
        try:
            t = int(bar["t"])
        except (KeyError, TypeError, ValueError):
            continue
        if t in seen or t + step > end_ms + 1000 or t + step <= start_ms:
            continue
        seen.add(t)
        out.append(bar)
    return sorted(out, key=lambda b: int(b["t"]))


def grade_signal(
    signal: Signal,
    at_ms: int | None = None,
    *,
    forward_bars: list[dict] | None = None,
    order_type: str | None = None,
    apply_costs: bool = True,
    spread: float | None = None,
    slippage: float | None = None,
    target2: float | None = None,
    target3: float | None = None,
) -> dict[str, Any]:
    """Replay one signal against price and decide what happened. Pure function.

    Execution rules:
    * MARKET orders fill at the publication quote on the first bar that closes
      after publication — they do not require price to trade back to the entry
      (that rule dropped every winner that ran without looking back).
    * LIMIT orders fill only when a bar trades through the limit price, within
      the plan's validity window.
    * Anything not filled before the horizon is ``not_filled`` (never a result).
    * Filled trades that reach the horizon without touching stop or target are
      closed at the last close (``timed_out``) and ARE counted in results.
    * A bar touching both stop and target is a stop (conservative).
    * Friction (spread + slippage in R) is subtracted from every filled result.
    * A three-target signal (``target2`` TP2 + ``target3`` TP3) banks one third at
      each level, moves the stop to entry after TP1, and keeps the final third to
      TP3. A legacy two-target signal (only ``target2``) keeps the original
      half-at-TP1 / runner-to-TP2 scale-out.
    """
    now = at_ms if at_ms is not None else now_ms()
    horizon = horizon_ms(signal.timeframe)
    step = market.TIMEFRAME_MINUTES.get(signal.timeframe, 15) * 60_000
    window_end = min(now, signal.opened_at + horizon)
    bars = _forward_bars(forward_bars, signal, signal.opened_at, window_end)
    if not bars:
        return {
            "state": signal.state,
            "filled": signal.filled,
            "closed_at": signal.closed_at,
            "r_multiple": signal.r_multiple,
        }

    buy = signal.direction == "BUY"
    entry, stop, target = float(signal.entry), float(signal.stop), float(signal.target)
    if not (entry > 0 and stop > 0 and target > 0):
        return {"state": "pending", "filled": False, "closed_at": None, "r_multiple": None}
    mode = _order_mode(signal, order_type)
    cost_r = friction_r(signal.symbol, entry, stop, spread=spread, slippage=slippage) if apply_costs else 0.0

    # 1) fill
    filled = False
    fill_index: int | None = None
    eval_start: int | None = None
    if mode == "MARKET":
        for index, bar in enumerate(bars):
            if int(bar["t"]) + step > signal.opened_at:
                filled = True
                fill_index = index
                # A spanning bar contains pre-publication action. Fill at the
                # publication quote, but grade exits from the next clean bar on.
                eval_start = index if int(bar["t"]) >= signal.opened_at else index + 1
                break
        if not filled:
            state = "not_filled" if now >= signal.opened_at + horizon else "pending"
            return {"state": state, "filled": False, "closed_at": None, "r_multiple": None}
    else:
        plan_ttl = market.plan_ttl_ms(signal.timeframe, cfg.plan_ttl_minutes)
        fill_deadline = signal.opened_at + min(horizon, plan_ttl)
        for index, bar in enumerate(bars):
            # A limit cannot fill on the pre-publication part of a spanning bar.
            if int(bar["t"]) < signal.opened_at:
                continue
            if int(bar["t"]) > fill_deadline:
                break
            touched = (float(bar["l"]) <= entry) if buy else (float(bar["h"]) >= entry)
            if touched:
                filled = True
                fill_index = index
                eval_start = index
                break
        if not filled:
            state = "not_filled" if now >= signal.opened_at + min(horizon, plan_ttl) else "pending"
            return {"state": state, "filled": False, "closed_at": None, "r_multiple": None}

    assert fill_index is not None and eval_start is not None
    fill_at = max(int(bars[fill_index]["t"]), int(signal.opened_at))
    risk = abs(entry - stop)
    runner = _runner_target(entry, stop, target, target2, buy)
    tp3 = _runner_target(entry, stop, runner, target3, buy) if runner is not None and target3 is not None else None
    tp1 = entry + (target - entry) * 0.5
    tp1_r = abs(tp1 - entry) / risk if risk else 0.0
    target_r = abs(target - entry) / risk if risk else 0.0
    first_r = abs(target - entry) / risk if risk else 0.0
    runner_r = abs(runner - entry) / risk if (runner is not None and risk) else 0.0
    tp3_r = abs(tp3 - entry) / risk if (tp3 is not None and risk) else 0.0

    def excursions(upto_index: int) -> tuple[float | None, float | None]:
        if not risk or upto_index < eval_start:
            return None, None
        window = bars[eval_start : max(eval_start + 1, upto_index + 1)]
        if not window:
            return None, None
        if buy:
            best = max(float(b["h"]) for b in window)
            worst = min(float(b["l"]) for b in window)
            return round((best - entry) / risk, 2), round((worst - entry) / risk, 2)
        best = min(float(b["l"]) for b in window)
        worst = max(float(b["h"]) for b in window)
        return round((entry - best) / risk, 2), round((entry - worst) / risk, 2)

    def book(gross_r: float, state: str, closed_ts: int, upto_index: int) -> dict[str, Any]:
        mfe, mae = excursions(upto_index)
        return {
            "state": state,
            "filled": True,
            "closed_at": closed_ts,
            "r_multiple": round(gross_r - cost_r, 2),
            "gross_r": round(gross_r, 2),
            "friction_r": cost_r,
            "order_type": mode,
            "filled_at": fill_at,
            "mfe_r": mfe,
            "mae_r": mae,
        }

    # 2a) three-target scale-out: one third at TP1, one third at TP2, one third to TP3
    if runner is not None and tp3 is not None:
        stage = 0
        p1 = p2 = 1.0 / 3.0
        for index in range(eval_start, len(bars)):
            bar = bars[index]
            high, low = float(bar["h"]), float(bar["l"])
            if stage == 0:
                stop_hit = (low <= stop) if buy else (high >= stop)
                tp1_hit = (high >= target) if buy else (low <= target)
                if stop_hit:
                    return book(-1.0, "sl", int(bar["t"]), index)
                if tp1_hit:
                    stage = 1
                    if (low <= entry) if buy else (high >= entry):
                        return book(target_r * p1, "tp1_sl", int(bar["t"]), index)
            elif stage == 1:
                stop_hit = (low <= entry) if buy else (high >= entry)
                tp2_hit = (high >= runner) if buy else (low <= runner)
                if stop_hit:
                    return book(target_r * p1, "tp1_sl", int(bar["t"]), index)
                if tp2_hit:
                    stage = 2
                    if (low <= entry) if buy else (high >= entry):
                        return book(target_r * p1 + runner_r * p2, "tp2_sl", int(bar["t"]), index)
            else:
                stop_hit = (low <= entry) if buy else (high >= entry)
                tp3_hit = (high >= tp3) if buy else (low <= tp3)
                if stop_hit:
                    return book(target_r * p1 + runner_r * p2, "tp2_sl", int(bar["t"]), index)
                if tp3_hit:
                    return book(target_r * p1 + runner_r * p2 + tp3_r / 3.0, "tp3", int(bar["t"]), index)
        if now >= signal.opened_at + horizon:
            last = bars[-1]
            mark = float(last["c"])
            mark_r = ((mark - entry) if buy else (entry - mark)) / risk if risk else 0.0
            if stage == 0:
                gross = mark_r
            elif stage == 1:
                gross = target_r * p1 + max(0.0, mark_r) * (1.0 - p1)
            else:
                gross = target_r * p1 + runner_r * p2 + max(0.0, mark_r) / 3.0
            result = book(gross, "timed_out", window_end, len(bars) - 1)
            result["exit_price"] = round(mark, 6)
            return result
        return {
            "state": "open" if stage == 0 else "tp1" if stage == 1 else "tp2_hit",
            "filled": True,
            "closed_at": None,
            "r_multiple": None,
            "order_type": mode,
            "filled_at": fill_at,
            "targets": {"tp1": target, "tp2": runner, "tp3": tp3},
        }

    # 2b) legacy two-target scale-out: half at TP1, stop to entry, runner to TP2
    if runner is not None:
        partial = False
        for index in range(eval_start, len(bars)):
            bar = bars[index]
            high, low = float(bar["h"]), float(bar["l"])
            was_partial = partial
            if not partial:
                stop_hit = (low <= stop) if buy else (high >= stop)
                tp1_hit = (high >= target) if buy else (low <= target)
                if stop_hit and tp1_hit:
                    return book(-1.0, "sl", int(bar["t"]), index)
                if stop_hit:
                    return book(-1.0, "sl", int(bar["t"]), index)
                if tp1_hit:
                    partial = True
                    # Conservative: a bar that spans TP1 and back through entry is
                    # booked as the partial only. Same-bar runner is not credited.
            else:
                be_stop = entry
                stop_hit = (low <= be_stop) if buy else (high >= be_stop)
                runner_hit = (high >= runner) if buy else (low <= runner)
                if stop_hit and runner_hit:
                    return book(first_r * 0.5, "tp1_sl", int(bar["t"]), index)
                if stop_hit:
                    return book(first_r * 0.5, "tp1_sl", int(bar["t"]), index)
                if runner_hit:
                    return book(first_r * 0.5 + runner_r * 0.5, "tp2", int(bar["t"]), index)
            # The bar that reached TP1 also traded back through entry: book the
            # partial only (conservative; same-bar runner is never credited).
            if not was_partial and partial and ((low <= entry) if buy else (high >= entry)):
                return book(first_r * 0.5, "tp1_sl", int(bar["t"]), index)
        if now >= signal.opened_at + horizon:
            last = bars[-1]
            mark = float(last["c"])
            mark_r = ((mark - entry) if buy else (entry - mark)) / risk if risk else 0.0
            gross = first_r * 0.5 + max(0.0, mark_r) * 0.5 if partial else mark_r
            result = book(gross, "timed_out", window_end, len(bars) - 1)
            result["exit_price"] = round(mark, 6)
            return result
        return {
            "state": "tp1" if partial else "open",
            "filled": True,
            "closed_at": None,
            "r_multiple": None,
            "order_type": mode,
            "filled_at": fill_at,
            "runner_target": runner,
        }

    # 2c) legacy single-target policy (kept for signals recorded without TP2)
    hit_tp1 = False
    for index in range(eval_start, len(bars)):
        bar = bars[index]
        stop_hit = (float(bar["l"]) <= stop) if buy else (float(bar["h"]) >= stop)
        target_hit = (float(bar["h"]) >= target) if buy else (float(bar["l"]) <= target)
        tp1_hit = (float(bar["h"]) >= tp1) if buy else (float(bar["l"]) <= tp1)
        if stop_hit and (target_hit or tp1_hit):
            gross = (tp1_r * 0.5) if hit_tp1 else -1.0
            return book(gross, "tp1_sl" if hit_tp1 else "sl", int(bar["t"]), index)
        if target_hit:
            return book(target_r, "tp2", int(bar["t"]), index)
        if stop_hit:
            gross = (tp1_r * 0.5) if hit_tp1 else -1.0
            return book(gross, "tp1_sl" if hit_tp1 else "sl", int(bar["t"]), index)
        if tp1_hit:
            hit_tp1 = True

    # 3) horizon reached: mark to market, never drop a filled trade from the record
    if now >= signal.opened_at + horizon:
        last = bars[-1]
        mark = float(last["c"])
        mark_r = ((mark - entry) if buy else (entry - mark)) / risk if risk else 0.0
        if hit_tp1:
            # the stated policy moves the stop to entry after the first target
            mark_r = max(0.0, mark_r)
        result = book(mark_r, "timed_out", window_end, len(bars) - 1)
        result["exit_price"] = round(mark, 6)
        return result
    return {
        "state": "tp1" if hit_tp1 else "open",
        "filled": True,
        "closed_at": None,
        "r_multiple": None,
        "order_type": mode,
        "filled_at": fill_at,
    }


def _runner_target(
    entry: float, stop: float, target: float, target2: float | None, buy: bool
) -> float | None:
    """The valid TP2 runner level, or None when absent/mis-ordered."""
    if target2 is None or not (entry > 0 and stop > 0 and target > 0):
        return None
    try:
        value = float(target2)
    except (TypeError, ValueError):
        return None
    if not value > 0:
        return None
    ordered = value > target if buy else value < target
    return value if ordered else None


def _signal_tp2(signal: Signal) -> float | None:
    """Second/runner target recorded in ``why_json``.

    Current rows store TP2 separately and TP3 as the final target. A few legacy
    or final-only rows only carry ``tp3``; use that as the runner level when no
    explicit TP2 exists so those rows still grade under the two-target policy.
    """
    try:
        meta = json.loads(signal.why_json or "{}")
    except (TypeError, ValueError):
        return None
    if not isinstance(meta, dict):
        return None
    for key in ("tp2", "tp3"):
        value = meta.get(key)
        if value is None or isinstance(value, bool):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if number > 0:
            return number
    return None


def _signal_tp3(signal: Signal) -> float | None:
    """TP3 final target recorded in why_json, when present."""
    try:
        meta = json.loads(signal.why_json or "{}")
    except (TypeError, ValueError):
        return None
    if not isinstance(meta, dict):
        return None
    value = meta.get("tp3")
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def persist_grade(db: DBSession, signal: Signal, at_ms: int | None = None) -> Signal:
    outcome = grade_signal(
        signal, at_ms, target2=_signal_tp2(signal), target3=_signal_tp3(signal)
    )
    signal.filled = bool(outcome["filled"])
    signal.state = str(outcome["state"])
    signal.closed_at = outcome["closed_at"]
    signal.r_multiple = outcome["r_multiple"]
    # Only terminal graded states become learning outcomes. ``tp1`` and
    # ``tp2_hit`` are open milestones: recording them here would freeze the
    # investigation at a partial and prevent the final result from replacing it.
    if signal.state in RESULT_STATES:
        try:
            from app.engines import learning

            learning.record_from_desk_signal(db, signal)
        except Exception:
            pass
    # Excursions explain *how* a trade ended, not whether it did. A database that
    # predates these columns keeps working: the values are simply not stored.
    for column, key in (("mfe_r", "mfe_r"), ("mae_r", "mae_r")):
        if hasattr(signal, column) and key in outcome:
            setattr(signal, column, outcome[key])
    db.flush()
    return signal


def sweep_signals(db: DBSession, user_id: str | None = None) -> int:
    stmt = select(Signal).where(Signal.state.in_(("not_filled", "pending", "open", "tp1", "tp2_hit")))
    if user_id:
        stmt = stmt.where(Signal.user_id == user_id)
    changed = 0
    now = now_ms()
    for signal in db.scalars(stmt).all():
        if signal.state == "not_filled":
            ttl = min(
                horizon_ms(signal.timeframe),
                market.plan_ttl_ms(signal.timeframe, cfg.plan_ttl_minutes),
            )
            if now >= int(signal.opened_at or 0) + ttl:
                # Terminal unfilled plan: do not re-fetch its bars on every sweep.
                continue
        before = signal.state
        persist_grade(db, signal)
        if signal.state != before:
            changed += 1
    if changed:
        # Self-learning: a new outcome changes what the desk knows about itself, so
        # the lessons are recomputed here rather than waiting for someone to ask.
        # Derivation reads counts only — it never changes a rule or a threshold.
        from app.engines.llm import memory as desk_memory

        desk_memory.derive(db)
    return changed


def _sweep_once() -> int:
    from app.core.db import SessionLocal

    with SessionLocal() as db:
        changed = sweep_signals(db)
        db.commit()
        return changed


async def run_forever(stop: asyncio.Event, interval: float = 60.0) -> None:
    """Background grader: outcomes are written here, never on a GET request."""
    while not stop.is_set():
        try:
            await asyncio.to_thread(_sweep_once)
        except Exception as exc:  # pragma: no cover - loop must survive a bad sweep
            log.warning("grading sweep failed: %s", exc)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except TimeoutError:
            continue


def _lane_rows(rows: list[Any]) -> list[dict[str, Any]]:
    from app.services.lanes import table

    lanes = table(rows)
    return [
        {"lane": key, **stats}
        for key, stats in sorted(
            lanes.items(),
            key=lambda item: (
                item[1]["expectancy_r"] is None,
                item[1]["expectancy_r"] if item[1]["expectancy_r"] is not None else 0,
            ),
            reverse=True,
        )
    ]


def _break_even(rr: float) -> float:
    """Win rate needed to break even at a given reward:risk, as a percentage."""
    if rr <= 0:
        return 100.0
    return round(100.0 / (1.0 + rr), 1)


def _is_gated_row(row: Any) -> bool:
    """Published through the gate ladder (tagged in why_json by the publishers)."""
    import json

    try:
        meta = json.loads(getattr(row, "why_json", None) or "{}")
    except (TypeError, ValueError):
        return False
    # v1 rows stamped "gate-ladder"; v2 rows stamp "gate-ladder-v2".
    return str(meta.get("engine") or "").startswith("gate-ladder")


def _summary(rows: list[Any]) -> dict[str, Any]:
    """Closed-result summary for one set of signals. No filtering by source here."""
    results = [s for s in rows if s.filled and s.state in RESULT_STATES]
    wins = [s for s in results if (s.r_multiple or 0) > 0]
    total_r = round(sum(s.r_multiple or 0 for s in results), 2)
    return {
        "closed_results": len(results),
        "wins": len(wins),
        "losses": len(results) - len(wins),
        "win_rate": round(len(wins) / len(results) * 100, 1) if results else 0.0,
        "total_r": total_r,
        "expectancy_r": round(total_r / len(results), 2) if results else 0.0,
    }


def track_record(db: DBSession, window: str = "all", symbol: str | None = None) -> dict[str, Any]:
    from app.services.lanes import is_demo

    now = now_ms()
    spans = {"7d": 7 * 86_400_000, "30d": 30 * 86_400_000}
    # Every row is loaded: results need filled rows, but "unfilled" and "pending"
    # are counts *of* the things that are not results, so filtering them out first
    # would make them impossible to report.
    all_rows = db.scalars(select(Signal)).all()
    symbol_filter = (symbol or "").strip().upper() or None
    if symbol_filter:
        # A symbol-scoped record: every number below counts only this instrument,
        # so picking XAUUSD shows XAUUSD's win rate, closed, open and published
        # counts instead of the desk-wide totals.
        all_rows = [s for s in all_rows if (s.symbol or "").upper() == symbol_filter]
    if window in spans:
        all_rows = [s for s in all_rows if (s.closed_at or s.opened_at) >= now - spans[window]]
    # Demo/seed history is a fixture, not a record. Leaving it in the headline let
    # 60 invented trades at 60% win mask a live record of 27% — the number on the
    # page has to be the one the desk actually produced, so demo is reported apart.
    demo_rows = [s for s in all_rows if is_demo(s)]
    live_rows = [s for s in all_rows if not is_demo(s)]
    # Only a TRADE_NOW (or the legacy ``signal`` kind written before the ladder) is a
    # published trade. Plans recorded in the Signals feed are reported apart, so a
    # plan can never flatter — or drag down — the published record.
    plan_kinds = {"PLAN", "RESTING"}
    plan_rows = [s for s in live_rows if s.kind in plan_kinds]
    rows = [s for s in live_rows if s.kind not in plan_kinds]

    filled_rows = [s for s in rows if s.filled]
    results = [s for s in filled_rows if s.state in RESULT_STATES]
    # A win is a positive result, not a full target. ``tp1_sl`` / ``tp2_sl`` book
    # the banked partials; only a negative realized R is a loss.
    wins = [s for s in results if (s.r_multiple or 0) > 0]
    losses = [s for s in results if (s.r_multiple or 0) <= 0]
    full_targets = [s for s in results if s.state in {"tp2", "tp3"}]
    undecidable = [s for s in filled_rows if s.state == "undecidable"]
    unfilled = [s for s in rows if s.state == "not_filled"]
    timed_out = [s for s in filled_rows if s.state == "timed_out"]

    n = len(results)
    win_rate = round((len(wins) / n) * 100, 1) if n else 0.0
    avg_r = round(sum(s.r_multiple or 0 for s in results) / n, 2) if n else 0.0
    gross_win = sum(s.r_multiple or 0 for s in wins)
    gross_loss = abs(sum(s.r_multiple or 0 for s in losses))
    profit_factor = round(gross_win / gross_loss, 2) if gross_loss else None

    # The advertised planning floor is 1:1.35 (``settings.min_rr``); keep the
    # break-even reference tied to that contract instead of a stale 2.0 constant.
    rr_reference = float(getattr(cfg, "min_rr", 1.35) or 1.35)
    avg_win = round(sum(s.r_multiple or 0 for s in wins) / len(wins), 2) if wins else 0.0
    avg_loss = round(abs(sum(s.r_multiple or 0 for s in losses) / len(losses)), 2) if losses else 0.0
    # The real break-even uses this record's own average win and loss, which is
    # stricter than quoting the nominal planning floor when the sample differs.
    actual_needed = round(avg_loss / (avg_win + avg_loss) * 100, 1) if (avg_win + avg_loss) else 0.0

    # The curve behind the three headline numbers, and where the R came from.
    # Same rows, same window, same live-only rule as everything above: a panel
    # that quietly mixed the demo fixture back in would flatter the desk.
    ordered = sorted(results, key=lambda s: s.closed_at or s.opened_at or 0)
    equity, running = [], 0.0
    for s in ordered:
        running += s.r_multiple or 0
        equity.append(round(running, 2))
    by_symbol: dict[str, dict] = {}
    for s in results:
        bucket = by_symbol.setdefault(s.symbol, {"symbol": s.symbol, "trades": 0, "wins": 0, "total_r": 0.0})
        bucket["trades"] += 1
        bucket["wins"] += 1 if (s.r_multiple or 0) > 0 else 0
        bucket["total_r"] = round(bucket["total_r"] + (s.r_multiple or 0), 2)

    return {
        "window": window,
        "symbol": symbol_filter or "all",
        # How many live published trades this scope has, and how many are still
        # running (filled, not yet in a result state).
        "published": len(rows),
        "open": len([s for s in filled_rows if s.state in ("open", "tp1", "tp2_hit")]),
        "closed_results": n,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": win_rate,
        "full_targets": len(full_targets),
        "full_target_rate": (
            round(len(full_targets) / n * 100, 1) if n else 0.0
        ),
        "avg_win_r": avg_win,
        "avg_loss_r": avg_loss,
        "break_even_at_rr": {"rr": rr_reference, "needed_win_rate": _break_even(rr_reference)},
        "break_even_actual": {"avg_win_r": avg_win, "avg_loss_r": avg_loss, "needed_win_rate": actual_needed},
        "above_break_even": win_rate >= actual_needed if actual_needed else win_rate >= _break_even(rr_reference),
        "total_r": round(sum(s.r_multiple or 0 for s in results), 2),
        # Cumulative R after each closed result, in close order. Empty until the
        # book has graded rows; the Overview draws it as a sparkline.
        "equity": equity,
        # Per-instrument totals over the same window.
        "by_symbol": [
            {**v, "win_rate": round(v["wins"] / v["trades"] * 100, 1)} for v in by_symbol.values()
        ],
        "expectancy_r": avg_r,
        "profit_factor": profit_factor,
        "undecidable": len(undecidable),
        "unfilled": len(unfilled),
        "timed_out": len(timed_out),
        "pending": len([s for s in rows if s.state in ("open", "tp1", "tp2_hit", "pending") and not s.filled]),
        # Per (timeframe, playbook): where the desk actually earns or loses. This is
        # what benches a lane, so it is reported rather than left implicit.
        # Published signals only: the demo fixture is shown beside the record, never
        # inside it.
        "live_only": True,
        "demo": _summary(demo_rows),
        "plans": _summary(plan_rows),
        # The gate-era cohort: what the desk has published since every publisher
        # started going through the structural ladder. Reported beside the all-time
        # record so the old ungated population cannot hide the new one.
        "since_gate": _summary([s for s in rows if _is_gated_row(s)]),
        "by_lane": _lane_rows(list(rows)),
        "recent": [
            {
                "id": s.id,
                "symbol": s.symbol,
                "timeframe": s.timeframe,
                "direction": s.direction,
                "entry": s.entry,
                "target": s.target,
                "stop": s.stop,
                "state": s.state,
                "r_multiple": s.r_multiple,
                "opened_at": s.opened_at,
                "closed_at": s.closed_at,
            }
            for s in sorted(rows, key=lambda x: x.opened_at, reverse=True)[:12]
        ],
        # The last closed results, newest close first — the honest "last 5" strip
        # under the headline numbers (open and pending rows are not in it).
        "recent_closed": [
            {
                "id": s.id,
                "symbol": s.symbol,
                "timeframe": s.timeframe,
                "direction": s.direction,
                "entry": s.entry,
                "target": s.target,
                "stop": s.stop,
                "state": s.state,
                "r_multiple": s.r_multiple,
                "opened_at": s.opened_at,
                "closed_at": s.closed_at,
            }
            for s in sorted(results, key=lambda x: x.closed_at or x.opened_at or 0, reverse=True)[:5]
        ],
        "rule": (
            "filled trades only; market orders fill at the publication quote and limit "
            "orders only on a touch; a bar touching both stop and target is a stop; "
            "friction (spread + slippage) is charged in R; filled timeouts are marked "
            "to market and counted"
        ),
    }


def pivot_markers(bars: list[dict[str, Any]], left: int = 2, right: int = 2) -> list[dict[str, Any]]:
    """Markers at real swing pivots in the bar series.

    A pivot low is a bar whose low is below the `left` bars before it and the
    `right` bars after it; a pivot high mirrors that on highs. The marker sits
    on the pivot bar itself, so the list only ever contains bars that printed.
    """
    out: list[dict[str, Any]] = []
    if len(bars) < left + right + 1:
        return out
    for i in range(left, len(bars) - right):
        window = bars[i - left : i + right + 1]
        bar = bars[i]
        if bar["l"] <= min(w["l"] for w in window):
            out.append({"t": bar["t"], "side": "BUY", "price": bar["l"]})
        elif bar["h"] >= max(w["h"] for w in window):
            out.append({"t": bar["t"], "side": "SELL", "price": bar["h"]})
    return out


def market_marker_record(symbol: str, timeframe: str, last_candle_ts: int) -> dict[str, Any]:
    """Marker statistics for the Indicators page.

    Markers sit on real swing pivots in the series. A marker counts only if the
    next bar moved in its direction — that is the honest version of "hit rate":
    it says nothing about what happens two hours later, and it is never
    presented as a win probability.
    """
    bars = market.candles(symbol, timeframe, 240, end_ts=last_candle_ts + 1)
    marks = {m["t"]: m["side"] for m in pivot_markers(bars)}
    buys = sells = hits = 0
    for i, bar in enumerate(bars[:-1]):
        side = marks.get(bar["t"])
        if side is None:
            continue
        nxt = bars[i + 1]
        if side == "BUY":
            buys += 1
            hits += 1 if nxt["c"] > bar["c"] else 0
        else:
            sells += 1
            hits += 1 if nxt["c"] < bar["c"] else 0
    total = buys + sells
    return {
        "markers": total,
        "buys": buys,
        "sells": sells,
        "hit_rate": round(hits / total * 100, 1) if total else 0.0,
        "note": "Markers are swing pivots; each is counted on candle close and the next bar must agree for a hit.",
    }
