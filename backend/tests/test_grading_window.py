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
