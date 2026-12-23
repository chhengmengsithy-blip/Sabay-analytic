"""Repair signals that were graded against bars from before publication.

The grader used to replay limit plans on whatever bars the live cache held,
including the last session's bars when the market was closed. Those rows show
``closed_at < opened_at`` (a stop cannot be hit before the plan existed) or were
filled on pre-publication bars. This resets them to their pre-grade state so the
fixed grader (``grading._forward_bars`` now filters the window) can decide them
again — or leave them unfilled when no bar ever traded inside the window.

Usage:
    python scripts/repair_grading_window.py            # dry run
    python scripts/repair_grading_window.py --apply     # write (backs up first)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import Signal

BACKUPS = Path(__file__).resolve().parents[2] / "backups"


def _invalid(signal: Signal) -> bool:
    """Closed before it was published: impossible under a correct grader."""
    if signal.closed_at is None or signal.opened_at is None:
        return False
    return int(signal.closed_at) < int(signal.opened_at)


def _row(signal: Signal) -> dict:
    return {
        "id": signal.id,
        "symbol": signal.symbol,
        "timeframe": signal.timeframe,
        "kind": signal.kind,
        "direction": signal.direction,
        "state": signal.state,
        "filled": signal.filled,
        "r_multiple": signal.r_multiple,
        "opened_at": signal.opened_at,
        "closed_at": signal.closed_at,
        "mfe_r": getattr(signal, "mfe_r", None),
        "mae_r": getattr(signal, "mae_r", None),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="write the reset (default is a dry run)")
    args = parser.parse_args()

    with SessionLocal() as db:
        rows = [s for s in db.scalars(select(Signal)).all() if _invalid(s)]
        print(f"signals closed before publication: {len(rows)}")
        for s in rows:
            print(
                f"  {s.id} {s.symbol:8} {s.timeframe:4} {s.kind:8} {s.direction:4} "
                f"{s.state:5} R={s.r_multiple} opened={s.opened_at} closed={s.closed_at}"
            )
        if not args.apply or not rows:
            print("dry run — pass --apply to reset these rows")
            return 0

        BACKUPS.mkdir(parents=True, exist_ok=True)
        backup = BACKUPS / f"grading-window-repair-{time.strftime('%Y%m%d-%H%M%S')}.json"
        backup.write_text(json.dumps([_row(s) for s in rows], indent=2), encoding="utf-8")
        print(f"backup: {backup}")

        for s in rows:
            s.state = "pending" if s.order_type == "MARKET" else "not_filled"
            s.filled = False
            s.closed_at = None
            s.r_multiple = None
            s.result_notified_at = None
            s.result_state = None
            for column in ("mfe_r", "mae_r"):
                if hasattr(s, column):
                    setattr(s, column, None)
        db.commit()
        print(f"reset {len(rows)} rows; the next grading sweep will re-evaluate them")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
