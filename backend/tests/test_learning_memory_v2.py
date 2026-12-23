"""Self-learning memory v2: reward-aware stats and dimension-scoped lessons."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.db import Base
from app.engines.llm import memory
from app.models import Signal


@pytest.fixture()
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'memory-v2.db'}")
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()


def _signal(db, idx: int, *, state: str, r: float, playbook: str = "trend", regime: str = "TRENDING_UP",
            conviction: str = "HIGH", opened_at: int = 1_700_000_000_000,
            mfe_r: float | None = None, mae_r: float | None = None):
    row = Signal(
        id=f"v2-{idx}-{state}-{playbook}-{regime}-{conviction}",
        symbol="XAUUSD",
        timeframe="15m",
        kind="signal",
        direction="BUY",
        entry=2400.0,
        target=2410.0,
        stop=2390.0,
        conviction=conviction,
        playbook=playbook,
        regime=regime,
        source="live",
        state=state,
        opened_at=opened_at + idx * 60_000,
        closed_at=opened_at + 100_000 + idx * 60_000,
        r_multiple=r,
        mfe_r=mfe_r,
        mae_r=mae_r,
        filled=True,
    )
    db.add(row)
    return row


def test_stats_include_profit_factor_drawdown_and_streaks(db):
    db.query(Signal).delete()
    for idx, (state, r) in enumerate(
        [("tp2", 2.0), ("sl", -1.0), ("sl", -1.0), ("sl", -1.0), ("tp1", 1.0), ("tp2", 2.0)]
    ):
        _signal(db, idx, state=state, r=r)
    db.flush()
    rows = list(db.query(Signal).order_by(Signal.closed_at.desc()).all())
    data = memory.stats(rows)
    assert data["closed"] == 6
    assert data["profit_factor"] == pytest.approx(5.0 / 3.0, abs=0.01)
    assert data["max_loss_streak"] == 3
    assert data["max_drawdown_r"] < 0
    assert data["avg_win_r"] > 0 and data["avg_loss_r"] == -1.0


def test_derive_creates_playbook_regime_and_conviction_lessons(db):
    db.query(Signal).delete()
    for idx in range(4):
        state, r = ("sl", -1.0) if idx == 3 else ("tp1", 1.5)
        _signal(db, idx, state=state, r=r, playbook="trend", regime="TRENDING_UP", conviction="HIGH")
    for idx in range(4, 7):
        _signal(
            db, idx, state="sl", r=-1.0, playbook="range", regime="RANGE", conviction="LOW",
            opened_at=1_700_000_000_000 + 14 * 3600 * 1000,
        )
    db.flush()
    memory.derive(db)
    keys = {row["key"] for row in memory.lessons(db)}
    assert "playbook:trend" in keys
    assert "playbook:range" in keys
    assert "regime:TRENDING_UP" in keys
    assert "conviction:HIGH" in keys
    assert any(key.startswith("session:") for key in keys)
    trend = next(row for row in memory.lessons(db) if row["key"] == "playbook:trend")
    assert trend["sample_size"] == 4
    assert "profit factor" in trend["statement"]


def test_prompt_block_carries_dimension_memory_with_sample_sizes(db):
    db.query(Signal).delete()
    for idx in range(4):
        _signal(db, idx, state="tp2", r=2.0, playbook="trend", regime="TRENDING_UP", conviction="HIGH")
    db.flush()
    memory.derive(db)
    block = memory.prompt_block(db, "XAUUSD", "15m")
    assert block is not None
    assert block.startswith("DESK MEMORY")
    assert "playbook trend" in block
    assert "[n=4]" in block


def test_mfe_mae_lessons_are_mined_when_the_sample_allows(db):
    db.query(Signal).delete()
    # Four stop-outs that were all at least +1R in favour first: a give-back pattern.
    for idx in range(4):
        _signal(
            db, idx, state="sl", r=-1.0, playbook="momentum", regime="TRENDING_UP",
            conviction="HIGH", mfe_r=1.4, mae_r=-1.0,
        )
    db.flush()
    memory.derive(db)
    lessons = {row["key"]: row for row in memory.lessons(db)}
    assert "excursion:gave_back" in lessons
    assert "excursion:stopped_from_profit" in lessons
    assert lessons["excursion:gave_back"]["sample_size"] == 4
    assert "MFE" in lessons["excursion:gave_back"]["statement"]
    block = memory.prompt_block(db, "XAUUSD", "15m")
    assert block is not None
    assert "gave it back" in block


def test_excursion_lessons_are_not_invented_without_excursion_data(db):
    db.query(Signal).delete()
    for idx in range(4):
        _signal(db, idx, state="tp1", r=1.0)
    db.flush()
    memory.derive(db)
    keys = {row["key"] for row in memory.lessons(db)}
    assert not any(key.startswith("excursion:") for key in keys)
