"""The grader only ever looks at bars that close after a signal is published.

Regression pin for the weekend SL bug: the live candle cache (and some
providers) answer with the last N bars regardless of ``end_ts``. While the
market is closed those bars belong to the previous session, so every plan
published on a weekend was graded against Friday's price action: it "filled"
and hit its stop with a ``closed_at`` *earlier* than ``opened_at``
(12 of 12 closed PLAN/RESTING rows, 0 wins, -12.17R).
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.core.security import new_id
from app.models import Signal
from app.services import grading

TF_MS = 15 * 60_000
WED = int(datetime(2026, 12, 16, 12, 0, tzinfo=UTC).timestamp() * 1000)
FRIDAY = int(datetime(2026, 12, 18, 13, 0, tzinfo=UTC).timestamp() * 1000)
SATURDAY = FRIDAY + 21 * 3600_000 + 5 * 60_000  # market closed all day


def _bar(t: int, h: float, low: float, c: float = 100.0) -> dict:
    return {"t": t, "o": c, "h": h, "l": low, "c": c, "v": 1.0}


def _signal(**overrides) -> Signal:
    base = dict(
        id=new_id("sig"),
        symbol="XAUUSD",
        timeframe="15m",
        kind="PLAN",
        direction="BUY",
        entry=100.0,
        stop=98.0,
        target=103.2,
        opened_at=SATURDAY,
        state="not_filled",
        filled=False,
        order_type="LIMIT",
    )
    base.update(overrides)
    return Signal(**base)


def test_bars_from_before_publication_never_fill_or_stop_a_plan(monkeypatch):
    # Friday bars: a bar dips to the entry and the next one takes the stop.
    stale = [
        _bar(FRIDAY, 101.0, 99.5, 100.0),
        _bar(FRIDAY + TF_MS, 100.4, 97.4, 99.0),
    ]
    monkeypatch.setattr(grading, "_bars", lambda *args, **kwargs: stale)
    signal = _signal()
    outcome = grading.grade_signal(signal, at_ms=SATURDAY + TF_MS)
    assert outcome["state"] == "not_filled"
    assert outcome["filled"] is False
    assert outcome["closed_at"] is None
    assert outcome["r_multiple"] is None


def test_bars_inside_the_window_still_grade(monkeypatch):
    # A real forward bar that closes after publication fills the limit and runs
    # to TP1; the grader must keep working once the bars are in the window.
    live = [
        _bar(SATURDAY - TF_MS, 101.0, 99.5, 100.0),  # closes after publication
        _bar(SATURDAY, 101.2, 97.4, 99.2),  # fills at 100, takes the stop
    ]
    monkeypatch.setattr(grading, "_bars", lambda *args, **kwargs: live)
    signal = _signal()
    outcome = grading.grade_signal(signal, at_ms=SATURDAY + 2 * TF_MS)
    assert outcome["filled"] is True
    assert outcome["state"] == "sl"
    assert outcome["closed_at"] == SATURDAY
    assert outcome["r_multiple"] < 0


def test_limit_fill_window_scales_with_timeframe():
    """A 4h limit lives at least 6 bars (24h), not a fixed 90 minutes."""
    from app.services import market

    assert market.plan_ttl_ms("15m", 90) == 90 * 60_000
    assert market.plan_ttl_ms("1h", 90) == 6 * 60 * 60_000
    assert market.plan_ttl_ms("4h", 90) == 24 * 60 * 60_000

    opened = WED
    four_h = 4 * 60 * 60_000
    signal = _signal(
        timeframe="4h",
        order_type="LIMIT",
        opened_at=opened,
        entry=100.0,
        stop=98.0,
        target=103.2,
    )
    bars = [
        _bar(opened + four_h, 101.0, 99.5, 100.5),
        _bar(opened + 2 * four_h, 100.6, 98.5, 100.0),
    ]
    result = grading.grade_signal(
        signal, at_ms=opened + 2 * four_h + 1, forward_bars=bars, apply_costs=False
    )
    assert result["filled"] is True
    assert result["state"] == "open"


def test_market_spanning_bar_fills_at_publication_but_is_not_used_for_exits():
    # The 15m bar opened 10 minutes before publication and closes 5 minutes after.
    spanning_t = SATURDAY - 10 * 60_000
    bars = [
        # Its full-bar range spans both stop and target; the pre-publication part
        # must not decide the trade.
        _bar(spanning_t, 104.0, 97.0, 100.0),
        _bar(spanning_t + TF_MS, 100.6, 99.4, 100.0),
    ]
    signal = _signal(kind="TRADE_NOW", order_type="MARKET")
    outcome = grading.grade_signal(
        signal,
        at_ms=SATURDAY + 30 * 60_000,
        forward_bars=bars,
        apply_costs=False,
    )
    assert outcome["filled"] is True
    assert outcome["state"] == "open"
    assert outcome["filled_at"] == SATURDAY

    stopped = grading.grade_signal(
        signal,
        at_ms=SATURDAY + 30 * 60_000,
        forward_bars=[
            _bar(spanning_t, 104.0, 97.0, 100.0),
            _bar(spanning_t + TF_MS, 99.0, 97.5, 98.0),
        ],
        apply_costs=False,
    )
    assert stopped["state"] == "sl"
    assert stopped["closed_at"] == spanning_t + TF_MS


def test_limit_spanning_bar_cannot_fill_from_its_pre_publication_range():
    spanning_t = SATURDAY - 10 * 60_000
    signal = _signal()  # PLAN/LIMIT at 100
    outcome = grading.grade_signal(
        signal,
        at_ms=spanning_t + TF_MS + 1,
        forward_bars=[_bar(spanning_t, 100.5, 99.5, 100.0)],
        apply_costs=False,
    )
    assert outcome["filled"] is False
    assert outcome["state"] == "pending"


def test_sweep_skips_expired_unfilled_plans_without_grading(monkeypatch, tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.core.db import Base
    from app.core.timeutil import now_ms

    engine = create_engine(f"sqlite:///{tmp_path / 'grading-window.db'}")
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()

    graded_ids: list[str] = []

    def fake_persist(_db, signal, _at_ms=None):
        graded_ids.append(signal.id)
        return signal

    monkeypatch.setattr(grading, "persist_grade", fake_persist)
    row_id = new_id("sig")
    db.add(
        Signal(
            id=row_id,
            symbol="XAUUSD",
            timeframe="15m",
            kind="PLAN",
            direction="BUY",
            entry=100.0,
            target=103.2,
            stop=98.0,
            conviction="Standard",
            cautions_json="[]",
            playbook="test",
            state="not_filled",
            filled=False,
            order_type="LIMIT",
            opened_at=now_ms() - 10 * 86_400_000,
        )
    )
    db.commit()
    try:
        assert grading.sweep_signals(db) == 0
        assert graded_ids == []
    finally:
        db.close()
        engine.dispose()


def test_forward_bars_drop_anything_that_closed_before_publication():
    signal = _signal()
    spanning = SATURDAY - 5 * 60_000  # bar in progress when the signal printed
    bars = [
        _bar(SATURDAY - 2 * TF_MS, 101.0, 97.0),  # closed before publication
        _bar(spanning, 100.5, 99.0),  # spans publication -> kept
        _bar(SATURDAY + 4 * TF_MS, 100.5, 99.0),  # beyond the horizon -> dropped
    ]
    kept = grading._forward_bars(bars, signal, signal.opened_at, signal.opened_at + 2 * TF_MS)
    assert [bar["t"] for bar in kept] == [spanning]
