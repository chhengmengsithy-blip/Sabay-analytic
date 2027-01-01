"""Lane performance: bench the combinations that measurably lose.

A "lane" is (timeframe, playbook). Aggregated by family or by symbol the desk
looked fine; split by lane, 4h + Trending was 6 trades and 6 stops. That is not
variance at six samples — it is a systematically wrong card on that horizon.

The rule is deliberately narrow and self-cancelling:

* only closed, graded outcomes count (``tp3`` / ``tp2`` / ``tp2_sl`` /
  ``tp1_sl`` / ``sl`` / ``timed_out``); open milestones do not;
* a lane is benched only with at least :data:`MIN_LANE_SAMPLE` outcomes,
  expectancy below :data:`BENCH_EXPECTANCY_R`, and a hit rate below
  :data:`BENCH_WIN_RATE`;
* a benched lane returns as soon as its record clears those thresholds, because
  nothing is stored — the verdict is recomputed from the history every time.

Benching stops *publication*, not analysis: the card is still built and shown,
with the lane's record attached, so the trader can see why it was not taken.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

VERSION = "1.0.0"

#: Closed outcomes a lane needs before its record may bench it.
MIN_LANE_SAMPLE = 6
#: Below this expectancy (R per trade) the lane is losing.
BENCH_EXPECTANCY_R = -0.10
#: And below this hit rate it is not merely unlucky with big winners.
BENCH_WIN_RATE = 0.40

_RESULTS = {"tp3", "tp2", "tp2_sl", "tp1_sl", "sl", "timed_out"}


def is_demo(row: Any) -> bool:
    """Demo/seed history. Never allowed to bench a live lane or weight a family.

    Only an explicit marker counts. Rows written before the column existed were
    migrated to ``source='seed'`` at startup, so no guessing is needed here — and a
    guessed rule would have mislabelled any test or imported row as demo.
    """
    return str(getattr(row, "source", None) or "") == "seed"


def lane_key(timeframe: str | None, playbook: str | None) -> str:
    return f"{(timeframe or '?').strip()}|{(playbook or '?').strip()}"


def _stats(rows: list[Any]) -> dict[str, Any]:
    closed = [r for r in rows if r.state in _RESULTS and r.r_multiple is not None]
    if not closed:
        return {"trades": 0, "expectancy_r": None, "win_rate": None}
    wins = [r for r in closed if (r.r_multiple or 0) > 0]
    return {
        "trades": len(closed),
        "expectancy_r": round(sum(r.r_multiple for r in closed) / len(closed), 3),
        "win_rate": round(len(wins) / len(closed), 3),
    }


def table(rows: list[Any], *, include_demo: bool = False) -> dict[str, dict[str, Any]]:
    """Every lane's record, whether it can bench anything or not.

    Demo history is excluded by default: a synthetic record must not bench a lane
    that real trading has not yet judged.
    """
    grouped: dict[str, list[Any]] = defaultdict(list)
    for row in rows:
        if not include_demo and is_demo(row):
            continue
        grouped[lane_key(row.timeframe, row.playbook)].append(row)

    out: dict[str, dict[str, Any]] = {}
    for key, lane_rows in grouped.items():
        stats = _stats(lane_rows)
        benched, reason = _verdict(stats, key)
        out[key] = {**stats, "benched": benched, "reason": reason}
    return out


def _verdict(stats: dict[str, Any], key: str) -> tuple[bool, str | None]:
    trades = stats.get("trades") or 0
    expectancy = stats.get("expectancy_r")
    win_rate = stats.get("win_rate")
    if trades < MIN_LANE_SAMPLE or expectancy is None or win_rate is None:
        return False, None
    if expectancy <= BENCH_EXPECTANCY_R and win_rate <= BENCH_WIN_RATE:
        return True, (
            f"{trades} closed trades at {expectancy:+.2f}R average and "
            f"{win_rate:.0%} hit rate — below the {BENCH_EXPECTANCY_R}R / "
            f"{BENCH_WIN_RATE:.0%} floor"
        )
    return False, None


def verdict_for(db_or_rows: Any, timeframe: str | None, playbook: str | None) -> dict[str, Any]:
    """The lane's verdict, or a permissive default when nothing is known.

    Accepts either a session or an already-loaded list of signals, so the caller
    that publishes can pass its own query without this module depending on the ORM.
    """
    key = lane_key(timeframe, playbook)
    try:
        rows = db_or_rows
        if hasattr(db_or_rows, "scalars"):
            from sqlalchemy import select

            from app.models import Signal

            rows = list(db_or_rows.scalars(select(Signal)).all())
        stats = table(list(rows)).get(key)
        if stats is None:
            return {"lane": key, "benched": False, "reason": None, **{"trades": 0}}
        return {"lane": key, **stats}
    except Exception as exc:  # never let a stats read block publication
        return {"lane": key, "benched": False, "reason": None, "error": str(exc)[:120]}
