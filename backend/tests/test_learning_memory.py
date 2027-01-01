"""Self-learning memory: derived lessons, and the exact block the model is given.

The point of these tests is the discipline, not the math:

* a lesson only exists when the rows behind it exist, and always carries `n=`;
* seeded (demo) rows are counted separately and never teach;
* a small sample is stored but not marked validated;
* re-deriving updates a lesson instead of appending near-duplicates;
* the prompt block is `None` when the desk has measured nothing.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.db import Base
from app.engines.llm import memory
from app.models import Signal


@pytest.fixture()
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'memory.db'}")
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()


def _signal(db, *, symbol="XAUUSD", timeframe="15m", state="tp1", direction="BUY", regime=None, r=1.0, source="live", idx=0):
    row = Signal(
        id=f"sig-{symbol}-{timeframe}-{idx}-{state}-{regime}-{direction}",
        symbol=symbol,
        timeframe=timeframe,
        kind="LIVE",
        direction=direction,
        entry=2400.0,
        target=2410.0,
        stop=2390.0,
        conviction="HIGH",
        playbook="trend",
        regime=regime,
        source=source,
        state=state,
        opened_at=1_700_000_000_000 + idx,
        closed_at=1_700_000_100_000 + idx,
        r_multiple=r,
        filled=True,
    )
    db.add(row)
    return row


def _clear(db):
    db.query(Signal).delete()
    db.flush()


def test_no_history_means_no_prompt(db):
    _clear(db)
    block = memory.prompt_block(db, "XAUUSD", "15m")
    assert block is None, "an empty memory must never produce a block"
    assert memory.derive(db) == []


def test_lessons_carry_their_sample_size(db):
    _clear(db)
    for i in range(4):
        _signal(db, state="tp1" if i < 3 else "sl", r=2.0 if i < 3 else -1.0, idx=i)
    db.flush()

    memory.derive(db)
    lesson = next(row for row in memory.lessons(db, symbol="XAUUSD", timeframe="15m") if row["key"] == "pair:XAUUSD:15m")

    assert lesson["sample_size"] == 4
    assert "3 of 4" in lesson["statement"]
    assert lesson["validated"] is False, "four samples is not a validated lesson"


def test_validated_from_eight(db):
    _clear(db)
    for i in range(9):
        _signal(db, state="tp1", r=1.0, idx=i)
    db.flush()

    memory.derive(db)
    lesson = next(row for row in memory.lessons(db) if row["key"] == "overall")
    assert lesson["sample_size"] == 9
    assert lesson["validated"] is True


def test_seed_rows_never_teach(db):
    _clear(db)
    for i in range(12):
        _signal(db, state="tp1", source="seed", idx=i)
    db.flush()

    assert memory.derive(db) == []
    assert memory.prompt_block(db, "XAUUSD", "15m") is None
    assert memory.snapshot(db, "XAUUSD", "15m")["demo"]["closed"] == 12


def test_derive_is_idempotent(db):
    _clear(db)
    for i in range(5):
        _signal(db, state="tp1", idx=i)
    db.flush()

    memory.derive(db)
    first = len(memory.lessons(db))
    for i in range(5, 8):
        _signal(db, state="sl", r=-1.0, idx=i)
    db.flush()
    memory.derive(db)

    keys = [row["key"] for row in memory.lessons(db)]
    assert len(keys) == len(set(keys)), f"duplicate lessons after re-derive: {keys}"
    assert first >= 1
    overall = next(row for row in memory.lessons(db) if row["key"] == "overall")
    assert overall["sample_size"] == 8, "the lesson must update, not freeze at the old count"


def test_prompt_block_is_labelled_and_scoped(db):
    _clear(db)
    for i in range(6):
        _signal(db, state="tp1" if i < 4 else "sl", r=1.5 if i < 4 else -1.0, idx=i)
    # A mistake worth remembering: longs while the regime was falling.
    for i in range(4):
        _signal(db, state="sl", direction="BUY", regime="TRENDING_DOWN", r=-1.0, idx=100 + i)
    db.flush()

    memory.derive(db)
    block = memory.prompt_block(db, "XAUUSD", "15m")

    assert block is not None
    assert block.startswith("DESK MEMORY")
    assert "XAUUSD 15m:" in block, "the pair the model is trading comes first"
    assert "n=10" in block, "every line carries its sample size"
    assert "TRENDING_DOWN" in block, "the mistake this desk keeps making is reported"
    assert "not a rule" in block, "the model must be told this is evidence, not an instruction"
    assert "last 5 closed on this pair" in block


def test_a_graded_outcome_triggers_the_learning_pass(db, monkeypatch):
    """The sweep is where outcomes become knowledge — it must derive, not wait."""
    from app.services import grading

    _clear(db)
    for i in range(3):
        _signal(db, state="open", r=None, idx=200 + i)
    db.flush()
    assert memory.lessons(db) == []

    def fake_grade(session, signal, at_ms=None):
        signal.state = "tp1"
        signal.r_multiple = 1.0
        session.flush()
        return signal

    monkeypatch.setattr(grading, "persist_grade", fake_grade)
    changed = grading.sweep_signals(db)

    assert changed == 3, "every open read was graded"
    assert any(row["key"] == "pair:XAUUSD:15m" for row in memory.lessons(db)), (
        "the learning pass did not run after grading"
    )


def test_the_memory_block_reaches_the_model_prompt():
    """The desk read prompt must carry the block verbatim, or nothing is learnt."""
    from app.services import desk_llm

    context = {
        "read": {
            "available": True,
            "decision": {"direction": "NO TRADE", "confidence": 40, "score": -1.0, "atr": 3.2},
            "spot": 2400.0,
            "digits": 2,
            "main_reasons": ["structure is unclear"],
        },
        "engines": {"available": False, "reason": "no bars"},
        "macro": {
            "fear_greed": {"available": False, "value": None, "label": None},
            "regime": {},
            "volatility": {},
            "upcoming": [],
        },
        "news": {"available": False, "reason": "no headlines"},
    }
    block = "DESK MEMORY — measured\n- XAUUSD 15m: 3 of 4 closed reads reached TP1 (75%), mean +1.00R [n=4]"

    plain = desk_llm._prompt(context, "XAUUSD", "15m", 2)
    with_memory = desk_llm._prompt(context, "XAUUSD", "15m", 2, memory=block)

    assert "DESK MEMORY" not in plain, "without memory nothing may look like memory"
    assert block in with_memory
    assert with_memory.index(block) < with_memory.index("Choose the side"), (
        "memory must be read before the model is asked to decide"
    )



def test_excursions_are_captured_so_a_loss_can_be_studied():
    """MFE/MAE record the path, not just the outcome.

    A stop-out that was 0.9R in favour first is a different failure from one that
    never worked, and that difference is the only way to learn about entries.
    """
    from datetime import UTC, datetime, timedelta

    from app.services import grading, market

    start = datetime(2026, 5, 4, tzinfo=UTC)
    step = timedelta(minutes=15)
    # Fills the long at 2400, runs to 2406 (0.6R with a 10-point stop), then stops out.
    path = [
        (2401.0, 2402.0, 2399.0, 2401.5),
        (2401.5, 2406.0, 2401.0, 2405.0),
        (2405.0, 2405.5, 2389.0, 2390.0),
        (2390.0, 2391.0, 2388.0, 2389.0),
    ]
    bars = [
        {
            "t": int((start + step * index).timestamp() * 1000),
            "o": row[0],
            "h": row[1],
            "l": row[2],
            "c": row[3],
            "v": 0.0,
        }
        for index, row in enumerate(path)
    ]

    from app.models import Signal

    signal = Signal(
        id="sig-excursion",
        user_id=None,
        card_id=None,
        symbol="XAUUSD",
        timeframe="15m",
        direction="BUY",
        entry=2400.0,
        target=2420.0,
        stop=2390.0,
        conviction="Standard",
        playbook="auto",
        state="pending",
        opened_at=bars[0]["t"],
        closed_at=None,
        r_multiple=None,
        filled=False,
    )

    original = market.candles
    try:
        market.candles = lambda *a, **k: bars  # type: ignore[assignment]
        outcome = grading.grade_signal(signal, at_ms=bars[-1]["t"] + 15 * 60_000)
    finally:
        market.candles = original  # type: ignore[assignment]

    assert outcome["state"] in {"sl", "tp1_sl"}
    assert outcome.get("mfe_r") == 0.6, "the trade was 0.6R in favour before it failed"
    assert outcome.get("mae_r") is not None and outcome["mae_r"] <= -1.0


def test_stale_pair_lesson_is_pruned_when_the_sample_drops_below_threshold(db):
    _clear(db)
    for i in range(3):
        _signal(db, symbol="XAUUSD", timeframe="15m", state="tp1", idx=i)
    db.flush()
    memory.derive(db)
    keys = {row["key"] for row in memory.lessons(db)}
    assert "pair:XAUUSD:15m" in keys

    # The record changes and only one closed read remains on this pair.
    rows = db.query(Signal).order_by(Signal.opened_at.asc()).all()
    db.delete(rows[0])
    db.delete(rows[1])
    db.flush()
    memory.derive(db)
    keys = {row["key"] for row in memory.lessons(db)}
    assert "pair:XAUUSD:15m" not in keys, "a lesson whose sample fell below threshold must not linger"


def test_desk_signal_outcome_reaches_the_learning_record_with_realized_r(db):
    from app.engines import learning

    _clear(db)
    row = _signal(db, symbol="ETHUSDT", timeframe="15m", state="tp1_sl", r=1.0, idx=900)
    db.flush()
    result = learning.record_from_desk_signal(db, row)
    assert result is not None
    assert result["outcome"] == "TP1"
    assert result["r_multiple"] == 1.0
    db.flush()
    assert learning.outcome_counts(db).get("TP1") == 1
    perf = learning.performance(db)
    assert perf["closed_signals"] >= 1
    assert perf["total_r"] == 1.0

    expired = _signal(db, symbol="ETHUSDT", timeframe="15m", state="timed_out", r=0.25, idx=901)
    db.flush()
    second = learning.record_from_desk_signal(db, expired)
    assert second is not None
    assert second["outcome"] == "EXPIRED"
    assert second["r_multiple"] == 0.25


def test_tp3_is_a_distinct_learning_outcome(db):
    from app.engines import learning

    _clear(db)
    row = _signal(db, symbol="BTCUSDT", timeframe="15m", state="tp3", r=1.8, idx=902)
    db.flush()

    result = learning.record_from_desk_signal(db, row)

    assert result is not None
    assert result["outcome"] == "TP3"
    assert result["r_multiple"] == 1.8
    assert learning.outcome_counts(db).get("TP3") == 1
