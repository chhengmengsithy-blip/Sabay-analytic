"""What the desk has measured about itself, written for a model to read.

This is the honest half of "self-learning": no weights are trained and no rule
changes silently. Instead every closed, non-seeded read is counted, a few
statements are derived from those counts with their sample size attached, and the
result is handed to the model as **evidence about its own past** — labelled as
such, so a 3-sample pattern can never read like a law.

Two rules hold everything together:

* **Nothing is invented.** A statement only exists when the rows behind it exist,
  and it always carries `n=`. With no closed reads the block is simply empty.
* **Demo rows never teach.** Signals with ``source = "seed"`` are excluded, so a
  seeded history cannot flatter the record the model is told about.

Derived lessons are upserted on a stable key (``overall``, ``symbol:XAUUSD``,
``mistake:BUY:BEARISH``), so re-deriving after a new outcome updates the numbers
instead of piling up near-duplicate rows.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session as DBSession

from app.core.timeutil import now_ms
from app.engines.learning_models import EngineLesson
from app.models import AgentRead, Signal

#: A read is finished when the market took it somewhere and the grader said where.
CLOSED_STATES = ("tp1", "tp2_hit", "tp2_sl", "tp2", "tp3", "sl", "tp1_sl", "timed_out")
#: Below this, a lesson is shown but not marked validated.
LESSON_MAX_AGE_MS = 120 * 24 * 3600 * 1000
MIN_VALIDATED = 8


def _closed_signals(db: DBSession, *, symbol: str | None = None, timeframe: str | None = None) -> list[Signal]:
    # NULL source is a real desk/card signal (cards never set ``source``); only the
    # seeded demo rows are excluded. ``!= "seed"`` alone drops NULL in SQL, which is
    # how every Terminal/card signal used to be hidden from the desk's own memory.
    stmt = select(Signal).where(
        Signal.state.in_(CLOSED_STATES),
        or_(Signal.source.is_(None), Signal.source != "seed"),
        Signal.r_multiple.is_not(None),
    )
    if symbol:
        stmt = stmt.where(Signal.symbol == symbol.upper())
    if timeframe:
        stmt = stmt.where(Signal.timeframe == timeframe)
    return list(db.scalars(stmt.order_by(Signal.closed_at.desc())).all())


def stats(rows: list[Signal]) -> dict[str, Any]:
    """Counts a reader can check: how many, how many reached the first target, mean R."""
    total = len(rows)
    if not total:
        return {
            "closed": 0,
            "hits": 0,
            "hit_rate": None,
            "wins": 0,
            "win_rate": None,
            "expectancy_r": None,
            "profit_factor": None,
            "avg_win_r": None,
            "avg_loss_r": None,
            "max_drawdown_r": None,
            "max_loss_streak": 0,
        }
    # Win/loss is defined on realised R: a win is r_multiple > 0. "Reached TP1 or
    # better" is reported separately because tp1_sl closed positive after a partial,
    # not as a TP1 hit, and timed_out at market is not a target hit at all.
    hits = sum(1 for row in rows if row.state in ("tp1", "tp2_hit", "tp2_sl", "tp2", "tp3", "tp1_sl"))
    wins = sum(1 for row in rows if float(row.r_multiple or 0.0) > 0)
    rs = [float(row.r_multiple or 0.0) for row in rows]
    gross_profit = sum(r for r in rs if r > 0)
    gross_loss = abs(sum(r for r in rs if r < 0))
    win_rs = [r for r in rs if r > 0]
    loss_rs = [r for r in rs if r < 0]
    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    streak = 0
    max_streak = 0
    for r in reversed(rs):
        equity += r
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
        if r < 0:
            streak += 1
            max_streak = max(max_streak, streak)
        else:
            streak = 0
    return {
        "closed": total,
        "hits": hits,
        "hit_rate": round(hits / total, 4),
        "wins": wins,
        "win_rate": round(wins / total, 4),
        "expectancy_r": round(sum(rs) / total, 3),
        "profit_factor": round(gross_profit / gross_loss, 2) if gross_loss > 0 else None,
        "avg_win_r": round(sum(win_rs) / len(win_rs), 2) if win_rs else None,
        "avg_loss_r": round(sum(loss_rs) / len(loss_rs), 2) if loss_rs else None,
        "max_drawdown_r": round(-max_dd, 2),
        "max_loss_streak": max_streak,
        "last_outcomes": [row.state for row in rows[:5]],
    }


def _session_of(opened_at: int | None) -> str | None:
    if not opened_at:
        return None
    from datetime import UTC, datetime

    hour = datetime.fromtimestamp(int(opened_at) / 1000, tz=UTC).hour
    if 0 <= hour < 7:
        return "asia"
    if 7 <= hour < 12:
        return "london"
    if 12 <= hour < 21:
        return "new_york"
    return "late"


def _fmt(scope: str, data: dict[str, Any]) -> str:
    text = (
        f"{scope}: {data['wins']} of {data['closed']} closed reads were winners "
        f"({round((data['win_rate'] or 0) * 100)}% win rate, r>0), "
        f"{data['hits']} reached TP1 or better, mean {data['expectancy_r']:+.2f}R"
    )
    if data.get("profit_factor") is not None:
        text += f", profit factor {data['profit_factor']:.2f}"
    if data.get("max_drawdown_r") is not None:
        text += f", max drawdown {data['max_drawdown_r']:.2f}R"
    if data.get("max_loss_streak"):
        text += f", longest losing streak {data['max_loss_streak']}"
    return text


def _upsert(db: DBSession, *, key: str, category: str, statement: str, sample: int, tags: str) -> None:
    row = db.scalar(select(EngineLesson).where(EngineLesson.dedupe_key == key))
    validated = sample >= MIN_VALIDATED
    if row is None:
        db.add(
            EngineLesson(
                category=category,
                statement=statement,
                validated=validated,
                sample_size=sample,
                tags=tags,
                created_at=now_ms(),
                dedupe_key=key,
            )
        )
        return
    row.statement = statement
    row.sample_size = sample
    row.validated = validated
    row.tags = tags
    row.category = category
    # Refresh the timestamp so stale lessons age out; numbers stay current.
    row.created_at = now_ms()


def derive(db: DBSession) -> list[dict[str, Any]]:
    """Recompute the lessons from the graded record. Idempotent by design."""
    rows = _closed_signals(db)
    if not rows:
        return []
    fresh_keys: set[str] = set()

    _upsert(
        db,
        key="overall",
        category="trade_memory",
        statement=_fmt("the desk overall", stats(rows)),
        sample=len(rows),
        tags="scope:overall",
    )

    by_symbol: dict[str, list[Signal]] = {}
    by_pair: dict[tuple[str, str], list[Signal]] = {}
    by_mistake: dict[tuple[str, str], list[Signal]] = {}
    fresh_keys.update({"overall"})
    for row in rows:
        by_symbol.setdefault(row.symbol, []).append(row)
        by_pair.setdefault((row.symbol, row.timeframe), []).append(row)
        regime = (row.regime or "").upper()
        if regime in ("TRENDING_UP", "TRENDING_DOWN", "RANGE", "BEARISH", "BULLISH"):
            # Only where the trade fought the regime: that is the mistake worth
            # remembering, and it is the one a model keeps repeating.
            # BUY into a falling regime, or SELL into a rising one. Both halves
            # must be parenthesised: without them `or "BEAR" in regime` applies
            # to every row, so a SELL in a bearish regime was recorded as a
            # mistake it is not.
            against = (row.direction == "BUY" and ("DOWN" in regime or "BEAR" in regime)) or (
                row.direction == "SELL" and ("UP" in regime or "BULL" in regime)
            )
            if against:
                by_mistake.setdefault((row.direction, regime), []).append(row)

    for symbol, bucket in by_symbol.items():
        if len(bucket) < 3:
            continue
        fresh_keys.add(f"symbol:{symbol}")
        _upsert(
            db,
            key=f"symbol:{symbol}",
            category="market_memory",
            statement=_fmt(symbol, stats(bucket)),
            sample=len(bucket),
            tags=f"scope:symbol,symbol:{symbol.lower()}",
        )

    for (symbol, timeframe), bucket in by_pair.items():
        if len(bucket) < 3:
            continue
        fresh_keys.add(f"pair:{symbol}:{timeframe}")
        _upsert(
            db,
            key=f"pair:{symbol}:{timeframe}",
            category="market_memory",
            statement=_fmt(f"{symbol} {timeframe}", stats(bucket)),
            sample=len(bucket),
            tags=f"scope:pair,symbol:{symbol.lower()},tf:{timeframe}",
        )

    for (side, regime), bucket in by_mistake.items():
        if len(bucket) < 3:
            continue
        data = stats(bucket)
        fresh_keys.add(f"mistake:{side}:{regime}")
        _upsert(
            db,
            key=f"mistake:{side}:{regime}",
            category="mistake_memory",
            statement=(
                f"{side} reads taken while the regime was {regime}: "
                f"{data['wins']} of {data['closed']} were winners "
                f"({round((data['win_rate'] or 0) * 100)}% win rate), "
                f"{data['hits']} reached TP1 or better, mean {data['expectancy_r']:+.2f}R"
            ),
            sample=len(bucket),
            tags=f"scope:mistake,side:{side.lower()},regime:{regime.lower()}",
        )

    # --- playbook, regime, timeframe, session and conviction memory --------
    # Aggregated only when at least three closed reads exist, so a bucket is a
    # hint with a stated sample, never a fabricated rule.
    buckets: dict[str, dict[str, list[Any]]] = {
        "playbook": {},
        "regime": {},
        "tf": {},
        "session": {},
        "conviction": {},
    }
    for row in rows:
        if row.playbook:
            buckets["playbook"].setdefault(str(row.playbook), []).append(row)
        if row.regime:
            buckets["regime"].setdefault(str(row.regime), []).append(row)
        if row.timeframe:
            buckets["tf"].setdefault(str(row.timeframe), []).append(row)
        session = _session_of(row.opened_at)
        if session:
            buckets["session"].setdefault(session, []).append(row)
        if row.conviction:
            buckets["conviction"].setdefault(str(row.conviction), []).append(row)

    scope_category = {
        "playbook": "strategy_memory",
        "regime": "market_memory",
        "tf": "market_memory",
        "session": "market_memory",
        "conviction": "trade_memory",
    }
    scope_label = {
        "playbook": "playbook",
        "regime": "regime",
        "tf": "timeframe",
        "session": "session",
        "conviction": "conviction",
    }
    for scope, groups in buckets.items():
        for name, bucket in groups.items():
            if len(bucket) < 3:
                continue
            key = f"{scope}:{name}"
            fresh_keys.add(key)
            data = stats(bucket)
            _upsert(
                db,
                key=key,
                category=scope_category[scope],
                statement=_fmt(f"{scope_label[scope]} {name}", data),
                sample=len(bucket),
                tags=f"scope:{scope},{scope}:{name.lower()}",
            )

    # --- MAE/MFE excursion mining -----------------------------------------
    # Excursions explain *how* a trade ended, not whether it did. Rows created
    # before the columns existed simply do not contribute; nothing is imputed.
    excursion_rows = [
        row
        for row in rows
        if getattr(row, "mfe_r", None) is not None and getattr(row, "mae_r", None) is not None
    ]
    if len(excursion_rows) >= 3:
        def _mean(values: list[float]) -> float:
            return sum(values) / len(values) if values else 0.0

        gave_back = [
            row
            for row in excursion_rows
            if float(row.mfe_r or 0.0) >= 1.0 and float(row.r_multiple or 0.0) <= 0.5
        ]
        if len(gave_back) >= 3:
            fresh_keys.add("excursion:gave_back")
            _upsert(
                db,
                key="excursion:gave_back",
                category="mistake_memory",
                statement=(
                    f"{len(gave_back)} of {len(excursion_rows)} closed reads that reached at least "
                    f"+1.0R in favour gave it back and closed at or below +0.5R "
                    f"(mean MFE +{_mean([float(r.mfe_r or 0.0) for r in gave_back]):.2f}R, "
                    f"mean MAE {_mean([float(r.mae_r or 0.0) for r in gave_back]):.2f}R)"
                ),
                sample=len(gave_back),
                tags="scope:excursion,excursion:gave_back",
            )
        stopped_from_profit = [
            row
            for row in excursion_rows
            if row.state == "sl" and float(row.mfe_r or 0.0) >= 0.5
        ]
        if len(stopped_from_profit) >= 3:
            fresh_keys.add("excursion:stopped_from_profit")
            _upsert(
                db,
                key="excursion:stopped_from_profit",
                category="mistake_memory",
                statement=(
                    f"{len(stopped_from_profit)} stop-outs were at least +0.5R in favour first "
                    f"(mean MFE +{_mean([float(r.mfe_r or 0.0) for r in stopped_from_profit]):.2f}R); "
                    "a partial at TP1 is the desk's protection against giving that back"
                ),
                sample=len(stopped_from_profit),
                tags="scope:excursion,excursion:stopped_from_profit",
            )
        deep_heat_winners = [
            row
            for row in excursion_rows
            if float(row.r_multiple or 0.0) > 0 and float(row.mae_r or 0.0) <= -0.75
        ]
        if len(deep_heat_winners) >= 3:
            fresh_keys.add("excursion:deep_heat_winners")
            _upsert(
                db,
                key="excursion:deep_heat_winners",
                category="trade_memory",
                statement=(
                    f"{len(deep_heat_winners)} winners endured at least -0.75R of heat before "
                    f"working (mean MAE {_mean([float(r.mae_r or 0.0) for r in deep_heat_winners]):.2f}R)"
                ),
                sample=len(deep_heat_winners),
                tags="scope:excursion,excursion:deep_heat_winners",
            )
        fast_fail = [
            row
            for row in excursion_rows
            if row.state == "sl" and float(row.mfe_r or 0.0) < 0.25
        ]
        if len(fast_fail) >= 3:
            fresh_keys.add("excursion:fast_fail")
            _upsert(
                db,
                key="excursion:fast_fail",
                category="mistake_memory",
                statement=(
                    f"{len(fast_fail)} of {len(excursion_rows)} closed reads stopped out without ever "
                    f"being +0.25R in favour (mean MFE +{_mean([float(r.mfe_r or 0.0) for r in fast_fail]):.2f}R): "
                    "entries were immediately wrong"
                ),
                sample=len(fast_fail),
                tags="scope:excursion,excursion:fast_fail",
            )

    # Stale derived lessons (keys no longer produced by the current record) are
    # removed so old thresholds cannot keep advising the model after the data changed.
    stale_lessons = db.scalars(
        select(EngineLesson).where(EngineLesson.dedupe_key.is_not(None))
    ).all()
    for lesson in stale_lessons:
        if lesson.dedupe_key not in fresh_keys:
            db.delete(lesson)
    db.flush()
    return lessons(db)


def lessons(db: DBSession, *, symbol: str | None = None, timeframe: str | None = None) -> list[dict[str, Any]]:
    """The stored lessons, most useful first: this pair, this symbol, then the desk."""
    cutoff = now_ms() - LESSON_MAX_AGE_MS
    rows = list(
        db.scalars(
            select(EngineLesson)
            .where(EngineLesson.created_at >= cutoff)
            .order_by(EngineLesson.created_at.desc())
        ).all()
    )
    pair_key = f"pair:{symbol.upper()}:{timeframe}" if symbol and timeframe else None
    symbol_key = f"symbol:{symbol.upper()}" if symbol else None

    def rank(row: EngineLesson) -> tuple[int, int]:
        if row.dedupe_key == pair_key:
            return (0, -row.sample_size)
        if row.dedupe_key == symbol_key:
            return (1, -row.sample_size)
        if (row.dedupe_key or "").startswith("mistake:"):
            return (2, -row.sample_size)
        return (3, -row.sample_size)

    out = []
    for row in sorted(rows, key=rank):
        out.append(
            {
                "id": row.id,
                "key": row.dedupe_key,
                "category": row.category,
                "statement": row.statement,
                "sample_size": row.sample_size,
                "validated": row.validated,
                "tags": [tag for tag in (row.tags or "").split(",") if tag],
            }
        )
    return out


def prompt_block(db: DBSession, symbol: str, timeframe: str, *, limit: int = 4) -> str | None:
    """The text handed to the model. ``None`` when the desk has nothing measured."""
    picked = [row for row in lessons(db, symbol=symbol, timeframe=timeframe) if row["sample_size"] >= 3][:limit]
    if not picked:
        return None
    pair_rows = _closed_signals(db, symbol=symbol, timeframe=timeframe)[:5]
    lines = [
        "DESK MEMORY — measured from this desk's own closed reads. It is evidence,",
        "not a rule: weigh it, never cite it as a number you were not given, and say",
        "so if it contradicts the evidence in front of you.",
    ]
    lines += [f"- {row['statement']} [n={row['sample_size']}]" for row in picked]
    # Compact memory of the dimensions the pair line does not cover (playbook,
    # regime, session, conviction). One line each, only when n >= 3.
    all_lessons = lessons(db, symbol=symbol, timeframe=timeframe)
    seen: set[str] = {str(row.get("key")) for row in picked}
    for prefix in ("playbook:", "regime:", "session:", "conviction:", "excursion:"):
        extra_row = next(
            (
                row
                for row in all_lessons
                if str(row.get("key") or "").startswith(prefix)
                and row["sample_size"] >= 3
                and str(row.get("key")) not in seen
            ),
            None,
        )
        if extra_row is not None:
            lines.append(f"- {extra_row['statement']} [n={extra_row['sample_size']}]")
            seen.add(str(extra_row.get("key")))
    if pair_rows:
        states = ", ".join(row.state.upper() for row in pair_rows)
        lines.append(f"- last {len(pair_rows)} closed on this pair: {states}")
    # What the desk has been declining to trade is memory too: a model that keeps
    # producing setups where the desk has learned to wait is repeating a mistake.
    reads = list(
        db.scalars(
            select(AgentRead)
            .where(AgentRead.symbol == symbol.upper(), AgentRead.timeframe == timeframe)
            .order_by(AgentRead.created_at.desc())
            .limit(40)
        ).all()
    )
    if reads:
        no_setup = sum(1 for row in reads if row.decision in ("NO_SETUP", "NO_TRADE"))
        lines.append(
            f"- of the last {len(reads)} reads on this pair the desk declined {no_setup} "
            f"({round(100 * no_setup / len(reads))}%)"
        )
    return "\n".join(lines)


def demo_stats(db: DBSession, *, symbol: str | None = None, timeframe: str | None = None) -> dict[str, Any]:
    """The seeded history, counted separately and never used to teach.

    A demo account carries invented outcomes. They are shown with their own label so
    a reader can see the desk has history at all, but they never enter a lesson or a
    prompt — otherwise the model would be taught the seed file.
    """
    stmt = select(Signal).where(
        Signal.state.in_(CLOSED_STATES),
        Signal.source == "seed",
        Signal.r_multiple.is_not(None),
    )
    if symbol:
        stmt = stmt.where(Signal.symbol == symbol.upper())
    if timeframe:
        stmt = stmt.where(Signal.timeframe == timeframe)
    return stats(list(db.scalars(stmt).all()))


def snapshot(db: DBSession, symbol: str | None = None, timeframe: str | None = None) -> dict[str, Any]:
    """Everything the page needs to show what the model is being told."""
    rows = _closed_signals(db, symbol=symbol, timeframe=timeframe)
    return {
        "stats": stats(rows),
        "demo": demo_stats(db, symbol=symbol, timeframe=timeframe),
        "lessons": lessons(db, symbol=symbol, timeframe=timeframe),
        "prompt": prompt_block(db, symbol, timeframe) if symbol and timeframe else None,
        "min_validated": MIN_VALIDATED,
    }
