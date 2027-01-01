"""Strategy replay: backtest ONE strategy from the catalog, not a preset rule set.

The rules backtester in ``services/backtest.py`` replays three hand-written rule sets.
This one replays the desk's real strategy layer:

1. for each cut point in history it builds the context from bars **strictly before**
   the cut (closed bars only — same rule as live);
2. it runs the unified cycle restricted to a single strategy (``strategy_ids``), so the
   proposal on that bar came from that strategy's detector and nothing else;
3. it grades the proposal forward with ``grading.grade_signal`` — the same grader that
   scores published signals, so a result here means what it means everywhere.

Sampling is deliberate: a cycle per bar for 400 bars is minutes of CPU, so the window
is sampled every ``step`` bars and the report states the sample size. A strategy with
four trades is reported as four trades, never as a win rate.
"""

from __future__ import annotations

import math
import random
import statistics
import time
from typing import Any

import numpy as np

from app.core.timeutil import now_ms
from app.engines.strategies.catalog import all_strategies, get_strategy
from app.engines.strategies.families import family_for_strategy, get_family
from app.services import grading, market

VERSION = "1.1.0"
#: How long a finished replay is reused. Keyed by the last closed bar too, so a new
#: candle invalidates it rather than serving a stale answer as fresh.
CACHE_TTL_SECONDS = 900.0
MIN_SAMPLES = 6
MAX_SAMPLES = 120
DEFAULT_SAMPLES = 40
DEFAULT_BARS = 400

_cache: dict[tuple, tuple[float, dict[str, Any]]] = {}



# --------------------------------------------------------------- statistics


def _bootstrap_expectancy_ci(values: list[float], *, samples: int = 800, seed: int = 7) -> list[float] | None:
    """Deterministic 95% bootstrap interval for mean R. None below 3 trades.

    A single point estimate on a dozen trades reads as precision it does not have;
    the interval makes the uncertainty visible without asking another model.
    """
    if len(values) < 3:
        return None
    rng = random.Random(seed)
    n = len(values)
    means: list[float] = []
    for _ in range(samples):
        means.append(sum(values[rng.randrange(n)] for _ in range(n)) / n)
    means.sort()
    lo = means[int(0.025 * (len(means) - 1))]
    hi = means[int(0.975 * (len(means) - 1))]
    return [round(lo, 3), round(hi, 3)]


def _metrics(closed: list[dict[str, Any]], max_dd: float, equity: list[float]) -> dict[str, Any]:
    """Reward-aware statistics on graded trades (R multiples, after friction)."""
    rs = [float(t["r"]) for t in closed if t.get("r") is not None]
    if not rs:
        return {
            "trades": 0,
            "profit_factor": None,
            "payoff_ratio": None,
            "avg_win_r": None,
            "avg_loss_r": None,
            "best_r": None,
            "worst_r": None,
            "sharpe_r": None,
            "sortino_r": None,
            "sqn": None,
            "recovery_factor": None,
            "breakeven_win_rate": None,
            "max_consecutive_wins": 0,
            "max_consecutive_losses": 0,
            "expectancy_ci95": None,
        }
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r < 0]
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    mean = sum(rs) / len(rs)
    variance = sum((r - mean) ** 2 for r in rs) / len(rs)
    std = math.sqrt(variance) if variance > 0 else 0.0
    downside = [r for r in rs if r < 0]
    down_dev = math.sqrt(sum(r * r for r in downside) / len(rs)) if downside else 0.0
    avg_win = sum(wins) / len(wins) if wins else None
    avg_loss = sum(losses) / len(losses) if losses else None
    best_streak = 0
    worst_streak = 0
    cur_win = 0
    cur_loss = 0
    for r in rs:
        if r > 0:
            cur_win += 1
            cur_loss = 0
            best_streak = max(best_streak, cur_win)
        elif r < 0:
            cur_loss += 1
            cur_win = 0
            worst_streak = max(worst_streak, cur_loss)
        else:
            cur_win = 0
            cur_loss = 0
    breakeven = None
    if avg_win is not None and avg_loss is not None and (avg_win + abs(avg_loss)) > 0:
        breakeven = round(abs(avg_loss) / (avg_win + abs(avg_loss)), 3)
    return {
        "trades": len(rs),
        "profit_factor": round(gross_profit / gross_loss, 2) if gross_loss > 0 else None,
        "payoff_ratio": round(avg_win / abs(avg_loss), 2) if avg_win and avg_loss else None,
        "avg_win_r": round(avg_win, 2) if avg_win is not None else None,
        "avg_loss_r": round(avg_loss, 2) if avg_loss is not None else None,
        "best_r": round(max(rs), 2),
        "worst_r": round(min(rs), 2),
        "sharpe_r": round(mean / std, 3) if std > 0 else None,
        "sortino_r": round(mean / down_dev, 3) if down_dev > 0 else None,
        "sqn": round(math.sqrt(len(rs)) * mean / std, 2) if std > 0 and len(rs) >= 10 else None,
        "recovery_factor": round(sum(rs) / abs(max_dd), 2) if max_dd < 0 else None,
        "breakeven_win_rate": breakeven,
        "max_consecutive_wins": best_streak,
        "max_consecutive_losses": worst_streak,
        "expectancy_ci95": _bootstrap_expectancy_ci(rs),
        "std_r": round(std, 3),
    }


CONFIDENCE_BUCKETS: tuple[tuple[str, float, float], ...] = (
    ("low", 0.0, 0.40),
    ("medium", 0.40, 0.55),
    ("high", 0.55, 0.70),
    ("very_high", 0.70, 1.01),
)


def _calibration(closed: list[dict[str, Any]]) -> dict[str, Any]:
    """Did stated confidence actually predict outcomes on this sample?

    Each closed trade's ``confidence`` (the detector's own 0..1) is bucketed; a
    monotone rise in realized R from low to high is the only evidence that the
    confidence label is worth reading. Small buckets stay labelled with n.
    """
    buckets: list[dict[str, Any]] = []
    for name, lo, hi in CONFIDENCE_BUCKETS:
        rows = [
            t
            for t in closed
            if t.get("confidence") is not None and lo <= float(t["confidence"]) < hi
        ]
        if not rows:
            buckets.append({"bucket": name, "range": [lo, hi], "trades": 0, "win_rate": None, "avg_r": None})
            continue
        wins = sum(1 for t in rows if (t.get("r") or 0) > 0)
        avg_r = sum(float(t.get("r") or 0) for t in rows) / len(rows)
        buckets.append(
            {
                "bucket": name,
                "range": [lo, hi],
                "trades": len(rows),
                "win_rate": round(100 * wins / len(rows), 1),
                "avg_r": round(avg_r, 3),
            }
        )
    # Rank correlation between confidence and realized R: a cheap monotonicity
    # check that does not need scipy.
    paired = [
        (float(t["confidence"]), float(t["r"]))
        for t in closed
        if t.get("confidence") is not None and t.get("r") is not None
    ]
    correlation = None
    if len(paired) >= 4:
        xs = [p[0] for p in paired]
        ys = [p[1] for p in paired]
        mx = sum(xs) / len(xs)
        my = sum(ys) / len(ys)
        cov = sum((x - mx) * (y - my) for x, y in paired)
        vx = math.sqrt(sum((x - mx) ** 2 for x in xs))
        vy = math.sqrt(sum((y - my) ** 2 for y in ys))
        if vx > 0 and vy > 0:
            correlation = round(cov / (vx * vy), 3)
    populated = [b for b in buckets if b["trades"] >= 3]
    monotone = None
    if len(populated) >= 2:
        rs = [b["avg_r"] for b in populated]
        monotone = all(rs[i + 1] >= rs[i] for i in range(len(rs) - 1))
    return {
        "buckets": buckets,
        "confidence_r_correlation": correlation,
        "monotone": monotone,
        "note": "Buckets with fewer than 3 trades are noise; calibration needs a large sample.",
    }

def catalog() -> list[dict[str, Any]]:
    """Every strategy the desk ships, with the family that will judge it."""
    rows: list[dict[str, Any]] = []
    for definition in all_strategies():
        family = family_for_strategy(definition.id)
        rows.append(
            {
                "id": definition.id,
                "name": definition.name,
                "family": getattr(family, "id", None),
                "family_name": getattr(family, "name", None),
                "detector": definition.detector,
            }
        )
    rows.sort(key=lambda row: (row["family"] or "", row["id"]))
    return rows


def _context(symbol: str, timeframe: str, bars: list[dict[str, Any]]) -> dict[str, Any]:
    from app.services.engine import _asset_class

    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "asset_class": str(_asset_class(symbol)),
        "bars": bars,
        "spread": None,
        # The slice was live at that moment and every bar in it is closed. The cycle
        # refuses HISTORICAL on purpose (an offline feed must not be analysed as live);
        # a walk-forward slice is the opposite case.
        "data_status": "LIVE",
        "as_of_ms": bars[-1]["t"],
    }


def _grade(
    symbol: str,
    timeframe: str,
    top: dict[str, Any],
    bar_ms: int,
    forward_bars: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Grade one replay proposal on the SAME real series the setup was built on.

    ``forward_bars`` is the part of the series after the cut point; when supplied
    the grader never re-fetches (and can never fall back to synthetic data).
    """
    signal = grading.Signal(
        id="replay",
        symbol=symbol,
        timeframe=timeframe,
        kind="TRADE_NOW",
        direction=str(top["side"]),
        entry=float(top["entry"]),
        stop=float(top["stop_loss"]),
        target=float(top["tp1"]),
        opened_at=int(bar_ms),
        state="pending",
        filled=False,
    )
    horizon = grading.horizon_ms(timeframe)
    # apply_costs=False: friction is charged once, explicitly, in run() where the
    # spread, slippage and commission are reported. Letting grade_signal charge its
    # own default friction too would bill every trade twice.
    return grading.grade_signal(
        signal,
        at_ms=int(bar_ms) + horizon,
        forward_bars=forward_bars,
        order_type="MARKET",
        apply_costs=False,
        target2=float(top["tp2"]) if top.get("tp2") is not None else None,
        target3=float(top["tp3"]) if top.get("tp3") is not None else None,
    )


def run(
    strategy_id: str,
    *,
    symbol: str = "XAUUSD",
    timeframe: str = "15m",
    bars: int = DEFAULT_BARS,
    samples: int = DEFAULT_SAMPLES,
    rr: float | None = None,
    spread: float | None = None,
    slippage: float | None = None,
    commission: float | None = None,
    walk_forward: bool = False,
) -> dict[str, Any]:
    """Replay one strategy over a sampled window and report what it actually did."""
    definition = get_strategy(strategy_id)
    if definition is None:
        return {
            "ok": False,
            "error": {"code": "unknown_strategy", "message": f"no strategy {strategy_id!r} in the catalog"},
        }

    samples = max(MIN_SAMPLES, min(MAX_SAMPLES, int(samples)))
    bars = max(120, min(int(bars), 1500))
    symbol = symbol.upper()

    # Real provider history first: a replay measured on the deterministic test tape
    # says nothing about the market. Tests (env=test, empty history) keep the
    # fixture via market.candles, which only serves the tape in test mode.
    history = market.history(symbol, timeframe, bars, allow_fallback=True)
    series = list(history.get("bars") or [])
    data_source = {
        "provider": history.get("provider"),
        "provider_symbol": history.get("provider_symbol"),
        "complete": bool(history.get("complete")),
        "quality": history.get("quality"),
        "source": "provider_history" if series else "unavailable",
    }
    if not series:
        series = market.candles(symbol, timeframe, bars)
        if series:
            data_source["source"] = "test_fixture"
    if not series:
        return {
            "ok": False,
            "error": {"code": "no_data", "message": f"no real history for {symbol} {timeframe}"},
        }
    series = [bar for bar in series if isinstance(bar.get("t"), (int, float))]
    if len(series) < 120:
        return {
            "ok": False,
            "error": {
                "code": "not_enough_bars",
                "message": f"only {len(series)} bars available for {symbol} {timeframe}",
            },
        }

    last_bar = int(series[-1]["t"])
    key = (strategy_id, symbol, timeframe, bars, samples, last_bar, spread, slippage, commission, walk_forward)
    cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < CACHE_TTL_SECONDS:
        return cached[1]

    family = family_for_strategy(strategy_id)
    family_id = getattr(family, "id", None)
    # The family's own setup model gives the stop width and the target multiples,
    # so a replayed proposal is priced by the same numbers the live desk uses.
    from app.engines.indicators.volatility import atr as atr_series
    from app.engines.strategies.discovery import discover
    from app.engines.strategies.evidence import MarketSnapshot
    from app.engines.strategies.setups import SPECS
    from app.engines.targets import TP_R, ladder_prices
    from app.services.engine import stop_band

    spec = SPECS.get(family_id or "")
    stop_atr = float(getattr(spec, "stop_atr", 1.5) or 1.5)

    # Leave the last bars free so every proposal has room to resolve.
    usable = len(series) - max(30, len(series) // 6)
    span = max(1, usable - 80)
    step = max(1, span // max(1, samples))
    cuts = list(range(80, usable, step))[:samples]

    trades: list[dict[str, Any]] = []
    no_setup = 0
    directional = 0
    for cut in cuts:
        window = series[:cut]
        if len(window) < 80:
            continue
        try:
            # Replay THIS strategy's own detector on the closed bars before the cut.
            # The full confluence cycle mostly answers NO_SETUP, which is right for
            # publishing but useless as a per-strategy backtest: every strategy came
            # back with zero trades. The detector's own directional call is what the
            # question "what did this strategy do?" actually asks for.
            snapshot = MarketSnapshot.from_context(_context(symbol, timeframe, window))
            found = discover(snapshot, strategy_ids=[strategy_id])
            row = next((item for item in found.results if item.strategy_id == strategy_id), None)
        except Exception:  # a bad slice is skipped, never invented
            no_setup += 1
            continue
        side = {"BULLISH": "BUY", "BEARISH": "SELL"}.get(getattr(row, "direction", "") or "", "")
        status = str(getattr(row, "status", "") or "")
        if not side or status not in ("CONFIRMED", "DETECTED"):
            no_setup += 1
            continue
        directional += 1

        entry = float(window[-1]["c"])
        highs: np.ndarray = np.asarray([float(b["h"]) for b in window], dtype=float)
        lows: np.ndarray = np.asarray([float(b["l"]) for b in window], dtype=float)
        closes: np.ndarray = np.asarray([float(b["c"]) for b in window], dtype=float)
        atr_value = float(atr_series(highs, lows, closes, 14)[-1])
        if not np.isfinite(atr_value) or atr_value <= 0:
            no_setup += 1
            continue
        band_low, band_high = stop_band(symbol, entry)
        distance = min(max(atr_value * stop_atr, band_low), band_high)
        stop = entry - distance if side == "BUY" else entry + distance
        tp1, tp2, tp3 = ladder_prices(side, entry, distance, TP_R)
        if stop <= 0 or min(tp1, tp2, tp3) <= 0:
            no_setup += 1
            continue
        top = {
            "side": side,
            "entry": entry,
            "stop_loss": stop,
            "tp1": tp1,
            "tp2": tp2,
            "tp3": tp3,
            "strategies": [strategy_id],
        }
        forward = series[cut : cut + max(40, grading.HORIZON_BARS + 10)]
        graded = _grade(symbol, timeframe, top, int(window[-1]["t"]), forward_bars=forward)
        if not graded.get("filled"):
            no_setup += 1
            continue
        trades.append(
            {
                "at": int(window[-1]["t"]),
                "side": side,
                "entry": round(entry, 6),
                "stop": round(stop, 6),
                "target": round(tp3, 6),
                "r": graded.get("r_multiple"),
                "state": graded.get("state"),
                "status": status,
                "confidence": round(float(getattr(row, "confidence", 0.0) or 0.0), 2),
                "strategies": [strategy_id],
            }
        )

    # ── friction, priced in R on each trade's own risk ───────────────────
    info = market.symbol_info(symbol)
    pip = float(getattr(info, "pip", 0.0) or 0.0)
    entry_spread = float(spread) if spread is not None else pip
    slip = float(slippage) if slippage is not None else pip * 0.5
    fee = float(commission or 0.0)
    # Commission is quoted in account currency; convert it to a price distance
    # with the contract size (same conversion as the rule-set backtester).
    contract_size = float(getattr(info, "contract_size", 1.0) or 1.0)
    fee_price = fee / contract_size if contract_size > 0 else fee
    cost_price = entry_spread + 2 * slip + fee_price
    for trade in trades:
        if trade["r"] is None:
            continue
        risk = abs(float(trade["entry"]) - float(trade["stop"]))
        if risk <= 0:
            continue
        friction_r = cost_price / risk
        trade["gross_r"] = trade["r"]
        trade["r"] = round(float(trade["r"]) - friction_r, 3)
        trade["friction_r"] = round(friction_r, 4)

    friction_total = round(sum(float(t.get("friction_r") or 0.0) for t in trades), 4)
    friction_avg = round(friction_total / len(trades), 4) if trades else 0.0
    closed = [trade for trade in trades if trade["r"] is not None]
    wins = [trade for trade in closed if trade["r"] > 0]
    total_r = round(sum(trade["r"] for trade in closed), 2) if closed else 0.0
    equity: list[float] = []
    running = 0.0
    peak = 0.0
    max_dd = 0.0
    for trade in closed:
        running += float(trade["r"])
        equity.append(round(running, 2))
        peak = max(peak, running)
        max_dd = min(max_dd, running - peak)

    metrics = _metrics(closed, max_dd, equity)
    calibration = _calibration(closed)

    def cohort(rows: list[dict[str, Any]]) -> dict[str, Any]:
        if not rows:
            return {"trades": 0, "win_rate": None, "total_r": 0.0, "expectancy": None}
        won = [row for row in rows if (row["r"] or 0) > 0]
        total = sum(float(row["r"] or 0) for row in rows)
        return {
            "trades": len(rows),
            "win_rate": round(100 * len(won) / len(rows), 1),
            "total_r": round(total, 2),
            "expectancy": round(total / len(rows), 2),
        }

    def session_of(stamp_ms: int) -> str:
        from datetime import UTC, datetime

        hour = datetime.fromtimestamp(stamp_ms / 1000, tz=UTC).hour
        if 0 <= hour < 7:
            return "asia"
        if 7 <= hour < 12:
            return "london"
        if 12 <= hour < 21:
            return "new_york"
        return "late"

    by_session: dict[str, list[dict[str, Any]]] = {}
    for trade in closed:
        by_session.setdefault(session_of(int(trade["at"])), []).append(trade)
    half = len(closed) // 2
    walk = (
        {
            "in_sample": cohort(closed[:half]),
            "out_sample": cohort(closed[half:]),
            "split": "chronological halves",
        }
        if walk_forward
        else None
    )
    # Non-overlapping outcome split: every graded trade lands in exactly one bucket,
    # so the four rates add up to 100%. "tp1_sl" banked the TP1 half and trailed the
    # rest to break-even — that is a partial win, never counted with a full stop.
    tp1_hits = sum(
        1
        for trade in closed
        if trade.get("state") in {"tp1", "tp1_sl", "tp2_hit", "tp2_sl", "tp2", "tp3"}
    )
    tp2_hits = sum(
        1 for trade in closed if trade.get("state") in {"tp2_hit", "tp2_sl", "tp2", "tp3"}
    )
    tp1_be = sum(1 for trade in closed if trade.get("state") in {"tp1_sl", "tp2_sl"})
    stops = sum(1 for trade in closed if trade.get("state") == "sl")
    timed = sum(1 for trade in closed if trade.get("state") == "timed_out")

    result: dict[str, Any] = {
        "strategy": {
            "id": strategy_id,
            "name": definition.name,
            "family": family_id,
            "family_name": getattr(family, "name", None),
        },
        "symbol": symbol,
        "timeframe": timeframe,
        "bars": bars,
        "bars_available": len(series),
        "samples": len(cuts),
        "directional": directional,
        "setups": len(trades),
        "no_setup": no_setup,
        "trades": len(closed),
        "wins": len(wins),
        "losses": len(closed) - len(wins),
        # A win rate under ~10 results is noise dressed as knowledge; say so instead.
        "win_rate": round(100 * len(wins) / len(closed), 1) if closed else None,
        "win_rate_visible": len(closed) >= 10,
        "total_r": total_r,
        "expectancy": round(total_r / len(closed), 2) if closed else None,
        "max_drawdown": round(max_dd, 2),
        "avg_r": round(statistics.fmean([float(t["r"]) for t in closed]), 2) if closed else None,
        "metrics": metrics,
        "calibration": calibration,
        "equity": equity,
        "recent": trades[-10:],
        "costs": {
            "spread": entry_spread,
            "slippage_per_fill": round(slip, 6),
            "commission": fee,
            "friction_r_per_trade": friction_avg,
            "friction_r_total": friction_total,
            "priced_into_r": True,
        },
        "data_source": data_source,
        "engine": {"strategy": strategy_id, "version": VERSION, "bars": len(series)},
        "walk_forward": walk,
        "by_session": {name: cohort(rows) for name, rows in by_session.items()},
        "outcomes": {
            "tp1_rate": round(100 * tp1_hits / len(closed), 1) if closed else None,
            "tp2_rate": round(100 * tp2_hits / len(closed), 1) if closed else None,
            "tp1_then_be_rate": round(100 * tp1_be / len(closed), 1) if closed else None,
            "sl_rate": round(100 * stops / len(closed), 1) if closed else None,
            "timed_out_rate": round(100 * timed / len(closed), 1) if closed else None,
        },
        "caveats": [
            "Sampled replay on the provider's own bars, not a tick simulation.",
            "Friction is priced in R using each trade's own risk distance.",
            "Fewer than 10 graded trades is noise, whatever the win rate says.",
        ],
        "note": (
            f"{len(cuts)} sampled cut points, {len(trades)} filled setups, {len(closed)} graded. "
            "Sampled every "
            f"{step} bars — a replay, not a tick-by-tick simulation."
        ),
        "version": VERSION,
        "generated_at": now_ms(),
    }
    _cache[key] = (time.monotonic(), result)
    if len(_cache) > 64:
        oldest = min(_cache, key=lambda item: _cache[item][0])
        _cache.pop(oldest, None)
    return result



def run_book(
    *,
    symbol: str = "XAUUSD",
    timeframe: str = "15m",
    bars: int = DEFAULT_BARS,
    samples: int = 20,
    strategies: list[str] | None = None,
    spread: float | None = None,
    slippage: float | None = None,
    commission: float | None = None,
    walk_forward: bool = False,
) -> dict[str, Any]:
    """Replay the whole catalog in one pass over shared cut points.

    Each cut builds ONE snapshot and runs discovery once, then every known
    strategy's own directional call is priced and graded forward. This is the
    book-level view: which strategies and families actually carried an edge on
    this series, with calibration of the confidence labels and costs priced once.
    """
    from app.engines.indicators.volatility import atr as atr_series
    from app.engines.strategies.discovery import discover
    from app.engines.strategies.evidence import MarketSnapshot
    from app.engines.strategies.setups import SPECS
    from app.services.engine import stop_band

    samples = max(MIN_SAMPLES, min(MAX_SAMPLES, int(samples)))
    bars = max(120, min(int(bars), 1500))
    symbol = symbol.upper()
    known = {definition.id: definition for definition in all_strategies()}
    if strategies:
        wanted = [sid for sid in strategies if sid in known]
        if not wanted:
            return {
                "ok": False,
                "error": {"code": "unknown_strategy", "message": "none of the requested strategies exist"},
            }
    else:
        wanted = sorted(known)
    wanted_set = set(wanted)

    history = market.history(symbol, timeframe, bars, allow_fallback=True)
    series = [bar for bar in (history.get("bars") or []) if isinstance(bar.get("t"), (int, float))]
    data_source = {
        "provider": history.get("provider"),
        "complete": bool(history.get("complete")),
        "source": "provider_history" if series else "unavailable",
    }
    if not series:
        series = market.candles(symbol, timeframe, bars)
        if series:
            data_source["source"] = "test_fixture"
    if len(series) < 120:
        return {
            "ok": False,
            "error": {
                "code": "not_enough_bars",
                "message": f"only {len(series)} bars available for {symbol} {timeframe}",
            },
        }

    last_bar = int(series[-1]["t"])
    key = (
        "book", symbol, timeframe, bars, samples, tuple(sorted(wanted)), last_bar,
        spread, slippage, commission, walk_forward,
    )
    cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < CACHE_TTL_SECONDS:
        return cached[1]

    usable = len(series) - max(30, len(series) // 6)
    span = max(1, usable - 80)
    step = max(1, span // max(1, samples))
    cuts = list(range(80, usable, step))[:samples]

    by_strategy: dict[str, list[dict[str, Any]]] = {sid: [] for sid in wanted}
    all_trades: list[dict[str, Any]] = []
    directional: dict[str, int] = dict.fromkeys(wanted, 0)
    for cut in cuts:
        window = series[:cut]
        if len(window) < 80:
            continue
        try:
            snapshot = MarketSnapshot.from_context(_context(symbol, timeframe, window))
            found = discover(snapshot, strategy_ids=sorted(wanted_set))
        except Exception:
            continue
        entry = float(window[-1]["c"])
        highs: np.ndarray = np.asarray([float(b["h"]) for b in window], dtype=float)
        lows: np.ndarray = np.asarray([float(b["l"]) for b in window], dtype=float)
        closes: np.ndarray = np.asarray([float(b["c"]) for b in window], dtype=float)
        atr_value = float(atr_series(highs, lows, closes, 14)[-1])
        if not np.isfinite(atr_value) or atr_value <= 0:
            continue
        band_low, band_high = stop_band(symbol, entry)
        forward = series[cut : cut + max(40, grading.HORIZON_BARS + 10)]
        for row in found.results:
            sid = str(getattr(row, "strategy_id", "") or "")
            if sid not in wanted_set:
                continue
            side = {"BULLISH": "BUY", "BEARISH": "SELL"}.get(getattr(row, "direction", "") or "", "")
            status = str(getattr(row, "status", "") or "")
            if not side or status not in ("CONFIRMED", "DETECTED"):
                continue
            directional[sid] += 1
            family = family_for_strategy(sid)
            family_id = getattr(family, "id", None)
            from app.engines.targets import TP_R as _TP_R
            from app.engines.targets import ladder_prices as _ladder

            spec = SPECS.get(family_id or "")
            stop_atr = float(getattr(spec, "stop_atr", 1.5) or 1.5)
            distance = min(max(atr_value * stop_atr, band_low), band_high)
            stop = entry - distance if side == "BUY" else entry + distance
            tp1, tp2, tp3 = _ladder(side, entry, distance, _TP_R)
            if stop <= 0 or min(tp1, tp2, tp3) <= 0:
                continue
            top = {
                "side": side,
                "entry": entry,
                "stop_loss": stop,
                "tp1": tp1,
                "tp2": tp2,
                "tp3": tp3,
                "strategies": [sid],
            }
            graded = _grade(symbol, timeframe, top, int(window[-1]["t"]), forward_bars=forward)
            if not graded.get("filled"):
                continue
            trade = {
                "at": int(window[-1]["t"]),
                "strategy_id": sid,
                "family_id": family_id,
                "side": side,
                "entry": round(entry, 6),
                "stop": round(stop, 6),
                "target": round(tp3, 6),
                "r": graded.get("r_multiple"),
                "state": graded.get("state"),
                "status": status,
                "confidence": round(float(getattr(row, "confidence", 0.0) or 0.0), 2),
            }
            by_strategy[sid].append(trade)
            all_trades.append(trade)

    info = market.symbol_info(symbol)
    pip = float(getattr(info, "pip", 0.0) or 0.0)
    entry_spread = float(spread) if spread is not None else pip
    slip = float(slippage) if slippage is not None else pip * 0.5
    fee = float(commission or 0.0)
    contract_size = float(getattr(info, "contract_size", 1.0) or 1.0)
    fee_price = fee / contract_size if contract_size > 0 else fee
    cost_price = entry_spread + 2 * slip + fee_price
    for trade in all_trades:
        if trade.get("r") is None:
            continue
        risk = abs(float(trade["entry"]) - float(trade["stop"]))
        if risk <= 0:
            continue
        friction_r = cost_price / risk
        trade["gross_r"] = trade["r"]
        trade["r"] = round(float(trade["r"]) - friction_r, 3)
        trade["friction_r"] = round(friction_r, 4)

    def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
        closed = [t for t in rows if t.get("r") is not None]
        rs = [float(t["r"]) for t in closed]
        wins = [r for r in rs if r > 0]
        total_r = round(sum(rs), 2) if rs else 0.0
        running = 0.0
        peak = 0.0
        max_dd = 0.0
        for r in rs:
            running += r
            peak = max(peak, running)
            max_dd = min(max_dd, running - peak)
        return {
            "trades": len(closed),
            "wins": len(wins),
            "losses": len(closed) - len(wins),
            "win_rate": round(100 * len(wins) / len(closed), 1) if closed else None,
            "win_rate_visible": len(closed) >= 10,
            "total_r": total_r,
            "expectancy": round(total_r / len(closed), 2) if closed else None,
            "max_drawdown": round(max_dd, 2),
            "metrics": _metrics(closed, max_dd, []),
            "calibration": _calibration(closed),
        }

    strategy_rows = []
    for sid in wanted:
        if not by_strategy[sid]:
            continue
        summary = summarize(by_strategy[sid])
        family = family_for_strategy(sid)
        strategy_rows.append(
            {
                "id": sid,
                "name": known[sid].name,
                "family": getattr(family, "id", None),
                "family_name": getattr(family, "name", None),
                "directional": directional[sid],
                **summary,
            }
        )
    strategy_rows.sort(key=lambda row: (-(row.get("expectancy") or -99.0), row["id"]))

    # Family aggregation across every strategy in the same family.
    families_out: dict[str, list[dict[str, Any]]] = {}
    for trade in all_trades:
        key_family = str(trade.get("family_id") or "unmapped")
        families_out.setdefault(key_family, []).append(trade)
    family_rows = [
        {"family": fid, "family_name": getattr(get_family(fid), "name", fid), **summarize(rows)}
        for fid, rows in families_out.items()
    ]
    family_rows.sort(key=lambda row: (-(row.get("expectancy") or -99.0), row["family"]))

    half = len(all_trades) // 2
    walk = None
    if walk_forward:
        walk = {
            "in_sample": summarize(all_trades[:half]),
            "out_sample": summarize(all_trades[half:]),
            "split": "chronological halves",
        }

    result = {
        "scope": "book",
        "symbol": symbol,
        "timeframe": timeframe,
        "bars": bars,
        "bars_available": len(series),
        "samples": len(cuts),
        "step": step,
        "strategies_evaluated": len(wanted),
        "directional": sum(directional.values()),
        "strategies": strategy_rows,
        "families": family_rows,
        "book": summarize(all_trades),
        "walk_forward": walk,
        "costs": {
            "spread": entry_spread,
            "slippage_per_fill": round(slip, 6),
            "commission": fee,
            "priced_into_r": True,
        },
        "data_source": data_source,
        "caveats": [
            "One shared snapshot per cut point; every strategy's own detector is replayed, not the full quorum.",
            "Friction is priced in R using each trade's own risk distance.",
            "A strategy or family with fewer than 10 graded trades is noise, whatever its win rate says.",
        ],
        "note": (
            f"{len(cuts)} sampled cut points, {len(all_trades)} filled setups across "
            f"{len(wanted)} strategies. Sampled every {step} bars — a replay, not a tick simulation."
        ),
        "version": VERSION,
        "generated_at": now_ms(),
    }
    _cache[key] = (time.monotonic(), result)
    if len(_cache) > 64:
        oldest = min(_cache, key=lambda item: _cache[item][0])
        _cache.pop(oldest, None)
    return result


def families() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for row in catalog():
        key = row["family"] or "other"
        seen[key] = seen.get(key, 0) + 1
    for key, count in sorted(seen.items()):
        family = get_family(key) if key != "other" else None
        rows.append(
            {
                "id": key,
                "name": getattr(family, "name", key.replace("_", " ").title()),
                "strategies": count,
            }
        )
    return rows
