"""Desk-wide broadcasting: any symbol, any timeframe, one message per setup.

The chart sweep already analyses every pair on the desk for free. This service turns
those findings into the two messages a chat actually wants:

1. **the entry** — symbol, timeframe, side, entry, stop, TP1, TP2, why, and the
   strength that justified it;
2. **the result** — what happened (TP1 / TP2 / stop / timed out) and the R multiple,
   sent once the grade exists.

Nothing is invented and nothing is a second authority:

* a desk signal is stored as a normal ``Signal`` with ``source="desk"``, so the
  existing grader (`grading.persist_grade`) decides its outcome — the same code that
  grades card signals, not a parallel truth;
* demo rows never enter this path;
* a pair gets at most one post per :data:`PAIR_COOLDOWN_MS`, so a 1 m pair cannot
  flood the chat while a 4 h pair is asleep;
* one message per setup and one per outcome (`notified_at`, `result_notified_at`).
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from sqlalchemy import or_, select

from app.core.config import settings as cfg
from app.core.db import SessionLocal
from app.core.security import new_id
from app.core.timeutil import now_ms
from app.engines.strategies import scan as sweep
from app.models import Signal
from app.services import broadcast, decision, grading, market, notify, structural

log = logging.getLogger("spt.desk_broadcast")

SWEEP_SECONDS = 60.0
#: Only a setup this strong is worth waking a phone for. Measured, not chosen: the
#: walk-forward in scripts/measure_signal_quality.py put every cohort below 0.68 in
#: the red (26-28% win, E[R] -0.27), 0.70 at break-even (41-51% win) and 0.72 as the
#: strongest cohort in all three samples (58-65% win, E[R] +0.44..+0.56).
MIN_STRENGTH = 0.72
#: A pair repeats at most this often, whatever its timeframe.
PAIR_COOLDOWN_MS = 20 * 60_000
#: Cap per sweep so a quiet hour arriving all at once is still readable.
MAX_POSTS_PER_SWEEP = 5
#: The pairs the desk watches. Overridable for tests and for a one-pair replay.
SYMBOLS: tuple[str, ...] = ("XAUUSD", "BTCUSDT", "ETHUSDT", "EURUSD", "GBPUSD", "NAS100", "USO")
TIMEFRAMES: tuple[str, ...] = ("5m", "15m", "30m", "1h", "4h")


def _conviction(score: float) -> str:
    """Anything that clears the posting floor is at least Standard by definition.

    Labelling a 0.66 setup "low" while the desk chose to send it would contradict the
    message it is attached to.
    """
    return "High" if score >= 0.78 else "Standard"


def _gated_setup(symbol: str, timeframe: str, side: str) -> structural.Setup | None:
    """The shared gate, applied to the sweep's own pair.

    A strategy score is not an edge on its own. This broadcast used to store every
    score above the floor, ungated, at the strategy's TP1 (1.5R) — 190 signals in
    five days, 23% win, -93R. v16 announces any structural rung that passed the
    desk's trade-ready gate at grade B+ (gated, readable-undecided aligned trigger,
    or aligned/undecided-HTF pullback) for the same direction; the levels are the
    ladder's own, not the scan's.
    """
    try:
        bars = market.candles(symbol, timeframe, 260)
        info = market.symbol_info(symbol)
        # Data quality is a hard precondition: stale/closed/invalid markets do not
        # publish, and no synthetic history can enter this path.
        gate = decision.publication_gate(symbol, timeframe, bars=bars)
        if not gate["allowed"]:
            return None
        quote = market.quote(symbol, now_ms())
        htf_bars = decision.fetch_htf_bars(symbol, timeframe) if decision.higher_timeframe(timeframe) else None
        setup = structural.evaluate_any(
            symbol=symbol,
            timeframe=timeframe,
            bars=bars,
            digits=info.digits,
            price=quote,
            htf_bars=htf_bars,
        )
    except Exception:  # a dead feed is not a reason to invent a signal
        return None
    allowed = {structural.TIER_GATED, structural.TIER_ALIGNED_TRIGGER, structural.TIER_PULLBACK}
    if not setup.found or setup.tier not in allowed or setup.card is None:
        return None
    if setup.card.get("direction") != side:
        return None
    if setup.card.get("trade_ready") is not True:
        return None
    return setup


def publish_from_scan(db: Any, rows: list[dict[str, Any]]) -> list[Signal]:
    """Store strong, new **trade-ready B+** setups as desk signals. Returns what was created."""
    created: list[Signal] = []
    now = now_ms()
    for row in rows:
        if len(created) >= MAX_POSTS_PER_SWEEP:
            break
        if not row.get("drawable"):
            continue
        score = row.get("score")
        if not isinstance(score, (int, float)) or float(score) < MIN_STRENGTH:
            continue
        symbol = str(row["symbol"])
        timeframe = str(row["timeframe"])
        bar = int(row.get("bar_ms") or 0)
        side = str(row.get("side") or "")
        if side not in ("BUY", "SELL") or bar <= 0:
            continue

        # Same bar, same pair, same side: one signal, no matter how often we look.
        # `opened_at` is the *publication* time (that is what the chat promises), so
        # the bar identity is kept in `why_json` and compared here.
        recent_rows = db.scalars(
            select(Signal)
            .where(Signal.symbol == symbol, Signal.timeframe == timeframe)
            .order_by(Signal.opened_at.desc())
            .limit(8)
        ).all()
        already = False
        for row_signal in recent_rows:
            try:
                meta = json.loads(row_signal.why_json or "{}")
            except ValueError:
                meta = {}
            if int(meta.get("bar_ms") or 0) == bar and row_signal.direction == side:
                already = True
                break
        if already:
            continue

        # One active trade signal per symbol: an open desk signal on this symbol
        # (any timeframe) blocks a new one until it resolves.
        from app.services import plans as plans_service

        if plans_service.active_trade_signal(db, symbol, timeframe=timeframe, user_id=None) is not None:
            continue

        # Measured family reliability from closed outcomes now feeds the live scan:
        # a family with a sufficient sample and a poor measured expectancy is not
        # published even when a geometry setup appears.
        try:
            from app.engines.strategies import reliability as rel

            family = row.get("family") or "gate-ladder"
            _, family_id = rel.resolve_playbook(family)
            lookup = family_id or family
            closed_rows = db.scalars(
                select(Signal)
                .where(Signal.state.in_(("tp3", "tp2", "tp2_hit", "tp2_sl", "tp1", "tp1_sl", "sl", "timed_out")))
                .order_by(Signal.closed_at.desc())
                .limit(2000)
            ).all()
            outcomes = rel.from_signals(closed_rows)
            family_rows = [o for o in outcomes if o.family_id == lookup]
            stats = rel.compute(family_rows, key=lookup)
            weight = rel.ranking_weight(stats)
            if stats.sufficient and weight < 0.30:
                continue
        except Exception:
            weight = None

        # Flip-flop guard: an opposite-direction desk signal on this symbol inside
        # the cooldown blocks a new publication even if the last trade is closed.
        flip_cutoff = now - int(cfg.signal_flip_cooldown_minutes) * 60_000
        opposite = db.scalar(
            select(Signal)
            .where(
                Signal.symbol == symbol,
                Signal.direction != side,
                Signal.opened_at >= flip_cutoff,
                Signal.kind.in_(("TRADE_NOW", "signal")),
                Signal.user_id.is_(None),
                or_(Signal.source.is_(None), Signal.source != "seed"),
            )
            .limit(1)
        )
        if opposite is not None:
            continue

        # A pair that just spoke stays quiet for the cooldown, even on a new bar.
        if recent_rows:
            last = recent_rows[0]
            if now - int(last.opened_at or 0) < PAIR_COOLDOWN_MS:
                continue

        # The gate decides: no trade-ready B+ setup on this pair/timeframe, no signal.
        gated = _gated_setup(symbol, timeframe, side)
        allowed = {structural.TIER_GATED, structural.TIER_ALIGNED_TRIGGER, structural.TIER_PULLBACK}
        if gated is None or gated.card is None or gated.tier not in allowed:
            continue
        card = gated.card

        signal = Signal(
            id=new_id("sig"),
            card_id=None,
            user_id=None,
            symbol=symbol,
            timeframe=timeframe,
            kind="signal",
            direction=side,
            # The ladder's levels. Target is TP1 (0.5-1R); TP2 (1-1.5R) and TP3 (2R)
            # ride along in why_json for the runner and final target of the scale-out policy.
            entry=float(card["entry"]),
            target=float(card["tp1"]),
            stop=float(card["stop"]),
            conviction=_conviction(float(score)),
            cautions_json=json.dumps(
                [
                    f"Trade-ready setup ({gated.tier}): {card['trigger']} trigger, grade "
                    f"{card.get('grade', '?')} (strength {card.get('strength_score', '?')}/100)",
                    *(row.get("invalidations") or []),
                ][:3]
            ),
            playbook=str(row.get("family") or "auto"),
            regime=row.get("regime"),
            source="desk",
            order_type=str(card.get("order_type") or "MARKET"),
            # A market setup waits for the first post-publication bar; a limit
            # setup is unfilled until price touches its resting level.
            state="pending" if str(card.get("order_type") or "MARKET").upper() == "MARKET" else "not_filled",
            # Publication time, not bar time: a 4 h bar is hours old, and a message
            # about it must still count as new when it is sent.
            opened_at=now,
            why_json=json.dumps(
                {
                    "bar_ms": bar,
                    "why": row.get("why") or [],
                    "score": round(float(score), 3),
                    "rr": round(
                        abs(card["tp1"] - card["entry"]) / max(abs(card["entry"] - card["stop"]), 1e-9), 2
                    ),
                    "family": row.get("family"),
                    "tp1": card["tp1"],
                    "tp2": card["tp2"],
                    "tp3": card.get("tp3"),
                    "exit_policy": "scale out TP1, runner to TP2, final target TP3",
                    "tier": gated.tier,
                    "tier_label": structural.TIER_LABELS.get(gated.tier, gated.tier),
                    "strength": card.get("strength_score"),
                    "grade": card.get("grade"),
                    "trade_ready": card.get("trade_ready"),
                    "warnings": list(card.get("warnings") or []),
                    "engine": structural.GATE_ENGINE,
                    "engine_version": structural.ENGINE_VERSION,
                    "engine_label": structural.ENGINE_LABEL,
                }
            ),
        )
        db.add(signal)
        created.append(signal)
    if created:
        db.flush()
    return created


#: Every milestone worth waking a phone for. TP1 is a milestone, not a final state:
#: a trade that hits TP1 and later TP2 must produce two messages.
RESULT_STATES: tuple[str, ...] = (
    "tp1",
    "tp2_hit",
    "tp2_sl",
    "tp3",
    "tp2",
    "tp1_sl",
    "sl",
    "timed_out",
    "not_filled",
)


def result_rows(db: Any, limit: int = 10) -> list[Signal]:
    """Graded signals carrying a milestone that has not been announced yet."""
    stmt = (
        select(Signal)
        # Card signals and desk signals alike: a stop is a stop.
        .where((Signal.source.is_(None)) | (Signal.source != "seed"))
        .where(Signal.notified_at.is_not(None))
        .where(Signal.state.in_(RESULT_STATES))
        .where(
            (Signal.result_state.is_(None)) | (Signal.result_state != Signal.state)
        )
        .order_by(Signal.closed_at.is_(None), Signal.closed_at.asc())
        # Fetch a larger candidate set because the not_filled TTL is timeframe
        # dependent and is filtered in Python below.
        .limit(max(100, limit * 10))
    )
    now = now_ms()
    rows: list[Signal] = []
    for signal in db.scalars(stmt).all():
        if signal.state == "not_filled":
            ttl = min(
                grading.horizon_ms(signal.timeframe),
                market.plan_ttl_ms(signal.timeframe, cfg.plan_ttl_minutes),
            )
            if now < int(signal.opened_at or 0) + ttl:
                continue
        rows.append(signal)
        if len(rows) >= limit:
            break
    return rows


def format_result(signal: Signal) -> str:
    """What happened, in the same shape as the entry message."""
    from app.services.broadcast import _digits, _money  # shared formatting

    digits = _digits(signal.symbol)
    state = str(signal.state)
    label = {
        "tp1": "TP1 hit - partial banked, stop to entry",
        "tp2_hit": "TP2 hit - runner toward TP3",
        "tp2": "TP2 hit - full target",
        "tp3": "TP3 hit - full target",
        "tp2_sl": "TP2 hit, then stopped at entry",
        "tp1_sl": "TP1 hit, then stopped at entry",
        "sl": "stopped out",
        "timed_out": "timed out at market",
        "not_filled": "never filled",
    }.get(state, state)
    r = signal.r_multiple
    lines = [
        f"SABAY RESULT | {signal.direction} {signal.symbol} {signal.timeframe}",
        label,
        f"entry {_money(signal.entry, digits)} | stop {_money(signal.stop, digits)}"
        f" | target {_money(signal.target, digits)}",
    ]
    if r is not None:
        lines.append(f"{r:+.2f}R")
    return "\n".join(lines)


async def announce_results(db: Any) -> int:
    """Send one result message per graded desk signal."""
    if not notify.telegram_configured():
        return 0
    sent = 0
    for signal in result_rows(db):
        chats = broadcast.recipients(db, signal)
        if not chats:
            continue
        text = format_result(signal)
        delivered = 0
        for chat in chats:
            result = await notify.send_telegram(chat, text)
            if result.get("delivered"):
                delivered += 1
        if delivered:
            signal.result_notified_at = now_ms()
            # Remember *which* milestone went out, so the next one still sends.
            signal.result_state = str(signal.state)
            sent += 1
    if sent:
        db.flush()
    return sent


def publish_once() -> dict[str, int]:
    """One desk pass: analyse every pair, store new setups, grade, report results."""
    summary = {"created": 0, "graded": 0, "results": 0}
    rows: list[dict[str, Any]] = []
    try:
        rows = sweep.scan(SYMBOLS, TIMEFRAMES, min_score=MIN_STRENGTH, budget_seconds=20.0)["rows"]
    except Exception as exc:  # the loop must survive a bad sweep
        log.warning("sweep failed: %s", exc)
        return summary

    with SessionLocal() as db:
        created = publish_from_scan(db, rows)
        summary["created"] = len(created)
        summary["graded"] = grading.sweep_signals(db)
        db.commit()
    return summary


async def sweep_once() -> dict[str, int]:
    """Full pass: publish, deliver entries, grade, deliver results."""
    # Scanning every pair is CPU-bound and can take up to the 20 s budget. Run it
    # off the event loop so startup and HTTP requests are not starved while the
    # first sweep runs (the alerts/grading loops already do this).
    summary = await asyncio.to_thread(publish_once)
    counts = await broadcast.sweep_once()
    summary.update({f"entry_{key}": value for key, value in counts.items()})
    with SessionLocal() as db:
        summary["results"] = await announce_results(db)
        db.commit()
    return summary


async def run_forever(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            summary = await sweep_once()
            if summary.get("created") or summary.get("entry_sent") or summary.get("results"):
                log.info("desk broadcast: %s", summary)
        except Exception as exc:  # pragma: no cover
            log.warning("desk broadcast failed: %s", exc)
        try:
            await asyncio.wait_for(stop.wait(), timeout=SWEEP_SECONDS)
        except TimeoutError:
            continue
