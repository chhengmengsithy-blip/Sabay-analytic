"""Signal spam control: one active setup per pair/timeframe/direction.

A repeated read must either refresh its one active PLAN/RESTING row or be
suppressed while an active trade/plan is live. It must never append another
near-identical row to the Signals feed or stack duplicate plan alerts.
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient
from sqlalchemy import or_, select

from app.core.db import SessionLocal
from app.core.timeutil import floor_candle
from app.models import Alert, Signal, User
from app.services import plans


def _forced_analyze(monkeypatch, kinds: list[str]):
    """Force the engine's kind while shifting levels slightly on every call."""
    real_analyze = plans.engine.analyze
    calls = {"n": 0}

    def wrapped(*args, **kwargs):
        card = real_analyze(*args, **kwargs)
        n = calls["n"]
        calls["n"] += 1
        kind = kinds[min(n, len(kinds) - 1)]
        risk = abs(float(card.entry) - float(card.stop)) or float(card.entry) * 0.004
        delta = risk * 0.05 * n
        card.entry = float(card.entry) + delta
        card.stop = float(card.stop) + delta
        card.tp1 = float(card.tp1) + delta
        card.tp2 = float(card.tp2) + delta
        if getattr(card, "tp3", None) is not None:
            card.tp3 = float(card.tp3) + delta
        card.kind = kind
        card.refused = False
        card.trade_ready = True
        return card

    monkeypatch.setattr(plans.engine, "analyze", wrapped)
    monkeypatch.setattr(plans, "_strategy_verdict", lambda *_a, **_k: None)
    from app.services import lanes

    monkeypatch.setattr(lanes, "verdict_for", lambda *_a, **_k: {"benched": False, "reason": ""})
    return calls


def _pair_signals(symbol: str, timeframe: str, email: str) -> list[Signal]:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        assert user is not None
        return list(
            db.scalars(
                select(Signal)
                .where(
                    Signal.user_id == user.id,
                    Signal.symbol == symbol,
                    Signal.timeframe == timeframe,
                    or_(Signal.source.is_(None), Signal.source != "seed"),
                )
                .order_by(Signal.opened_at.asc())
            ).all()
        )


def test_repeated_plan_refreshes_the_same_row_instead_of_spamming(
    client: TestClient, pro_account, monkeypatch
):
    symbol, timeframe = "NAS100", "1h"
    _forced_analyze(monkeypatch, ["PLAN"])
    base = floor_candle(plans.now_ms(), timeframe) + 60_000
    monkeypatch.setattr(plans, "now_ms", lambda: base)

    first = client.post("/api/v1/cards/analyze", json={"symbol": symbol, "timeframe": timeframe})
    assert first.status_code == 200, first.text
    first_card = first.json()["data"]["card"]
    rows_after_first = _pair_signals(symbol, timeframe, pro_account["email"])
    assert len(rows_after_first) == 1
    row_id = rows_after_first[0].id
    assert rows_after_first[0].entry == first_card["entry"]
    assert rows_after_first[0].kind == "PLAN"
    assert rows_after_first[0].order_type == "LIMIT"
    assert rows_after_first[0].state == "not_filled"

    monkeypatch.setattr(plans, "now_ms", lambda: base + 3_600_000)
    second = client.post("/api/v1/cards/analyze", json={"symbol": symbol, "timeframe": timeframe})
    assert second.status_code == 200, second.text
    second_card = second.json()["data"]["card"]
    assert second_card["entry"] != first_card["entry"]

    rows_after_second = _pair_signals(symbol, timeframe, pro_account["email"])
    assert len(rows_after_second) == 1, "a repeated plan must not add a second feed row"
    row = rows_after_second[0]
    assert row.id == row_id
    assert row.entry == second_card["entry"]
    assert row.stop == second_card["stop"]
    assert row.target == second_card["tp1"]

    with SessionLocal() as db:
        from app.models import User

        user = db.scalar(select(User).where(User.email == pro_account["email"]))
        assert user is not None
        alerts = db.scalars(
            select(Alert).where(
                Alert.user_id == user.id,
                Alert.symbol == symbol,
                Alert.kind == "Plan level",
                Alert.state == "armed",
            )
        ).all()
        assert len(alerts) == 1, "a repeated plan must reuse its one armed alert"


def test_an_active_filled_signal_suppresses_a_duplicate_plan_read(
    client: TestClient, pro_account, monkeypatch
):
    symbol, timeframe = "USO", "1h"
    _forced_analyze(monkeypatch, ["PLAN"])
    base = floor_candle(plans.now_ms(), timeframe) + 60_000
    monkeypatch.setattr(plans, "now_ms", lambda: base)

    first = client.post("/api/v1/cards/analyze", json={"symbol": symbol, "timeframe": timeframe})
    assert first.status_code == 200, first.text
    rows = _pair_signals(symbol, timeframe, pro_account["email"])
    assert len(rows) == 1
    row_id = rows[0].id
    original_entry = rows[0].entry

    with SessionLocal() as db:
        row = db.get(Signal, row_id)
        assert row is not None
        row.filled = True
        row.state = "open"
        db.commit()

    monkeypatch.setattr(plans, "now_ms", lambda: base + 3_600_000)
    second = client.post("/api/v1/cards/analyze", json={"symbol": symbol, "timeframe": timeframe})
    assert second.status_code == 200, second.text
    card = second.json()["data"]["card"]
    assert card["kind"] == "PLAN"
    assert any("not added as another signal" in note.lower() for note in card["cautions"])

    rows_after = _pair_signals(symbol, timeframe, pro_account["email"])
    assert [r.id for r in rows_after] == [row_id], "an open signal blocks a duplicate plan row"
    assert rows_after[0].entry == original_entry, "the live row must not be mutated by a duplicate read"


def test_a_new_gated_trade_upgrades_the_active_plan_row_in_place(
    client: TestClient, pro_account, monkeypatch
):
    symbol, timeframe = "ETHUSDT", "1h"
    _forced_analyze(monkeypatch, ["PLAN", "TRADE_NOW"])
    base = floor_candle(plans.now_ms(), timeframe) + 60_000
    monkeypatch.setattr(plans, "now_ms", lambda: base)

    before_used = client.get("/api/v1/me/usage").json()["data"]["signals"]["used"]
    first = client.post("/api/v1/cards/analyze", json={"symbol": symbol, "timeframe": timeframe})
    assert first.status_code == 200, first.text
    rows = _pair_signals(symbol, timeframe, pro_account["email"])
    assert len(rows) == 1
    row_id = rows[0].id
    assert rows[0].kind == "PLAN"

    monkeypatch.setattr(plans, "now_ms", lambda: base + 3_600_000)
    second = client.post("/api/v1/cards/analyze", json={"symbol": symbol, "timeframe": timeframe})
    assert second.status_code == 200, second.text
    card = second.json()["data"]["card"]
    assert card["kind"] == "TRADE_NOW"

    rows_after = _pair_signals(symbol, timeframe, pro_account["email"])
    assert [r.id for r in rows_after] == [row_id], "promotion must upgrade the existing plan row"
    row = rows_after[0]
    assert row.kind == "TRADE_NOW"
    assert row.order_type == "MARKET"
    assert row.entry == card["entry"]
    after_used = client.get("/api/v1/me/usage").json()["data"]["signals"]["used"]
    assert after_used == before_used + 1, "the promoted trade spends exactly one signal credit"


def test_active_trade_signal_is_scoped_per_timeframe(
    client: TestClient, pro_account, monkeypatch
):
    """v16: an open 15m signal does not block a separate 1h trade on the same symbol."""
    symbol, timeframe = "EURUSD", "15m"
    _forced_analyze(monkeypatch, ["TRADE_NOW"])
    base = floor_candle(plans.now_ms(), timeframe) + 60_000
    monkeypatch.setattr(plans, "now_ms", lambda: base)

    response = client.post("/api/v1/cards/analyze", json={"symbol": symbol, "timeframe": timeframe})
    assert response.status_code == 200, response.text
    assert response.json()["data"]["card"]["kind"] == "TRADE_NOW"

    rows = _pair_signals(symbol, timeframe, pro_account["email"])
    assert len(rows) == 1
    with SessionLocal() as db:
        row = db.get(Signal, rows[0].id)
        assert row is not None
        row.state = "open"
        row.filled = True
        db.commit()
        user = db.scalar(select(User).where(User.email == pro_account["email"]))
        assert user is not None
        same = plans.active_trade_signal(db, symbol, timeframe=timeframe, user_id=user.id)
        other = plans.active_trade_signal(db, symbol, timeframe="1h", user_id=user.id)
        assert same is not None
        assert other is None


def test_refresh_preserves_identity_and_resets_only_material_levels(
    client: TestClient, pro_account, monkeypatch
):
    """A same-level refresh is provenance only; a real reprice may reset grading."""
    _forced_analyze(monkeypatch, ["PLAN"])
    symbol, timeframe = "ETHUSDT", "4h"

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == pro_account["email"]))
        assert user is not None
        card, _cached, _snap = plans.create_card(db, user, symbol=symbol, timeframe=timeframe)
        signal = db.scalar(select(Signal).where(Signal.card_id == card.id))
        assert signal is not None
        original_opened = int(signal.opened_at)

        # Simulate a graded milestone already reached.
        signal.filled = True
        signal.state = "tp1"
        signal.r_multiple = 0.5
        signal.closed_at = None
        signal.result_state = "tp1"
        signal.result_notified_at = original_opened + 1

        refreshed_at = original_opened + 3_600_000
        plans._refresh_signal(db, user, card, signal, refreshed_at, promoted=False)

        assert signal.opened_at == original_opened
        assert signal.state == "tp1"
        assert signal.filled is True
        assert signal.r_multiple == 0.5
        assert signal.result_state == "tp1"
        meta = json.loads(signal.why_json or "{}")
        assert meta["first_published_at"] == original_opened
        assert meta["refreshed_at"] == refreshed_at
        assert meta["refresh_count"] == 1

        # Material reprice: shift the whole ladder in the trade direction.
        risk = abs(float(card.entry) - float(card.stop))
        shift = risk * 0.2 * (1.0 if card.direction == "BUY" else -1.0)
        tp1, tp2, tp3 = plans._card_targets(card)
        for name, value in (
            ("entry", float(card.entry) + shift),
            ("stop", float(card.stop) + shift),
            ("tp1", float(tp1) + shift),
            ("tp2", float(tp2) + shift),
            ("tp3", float(tp3) + shift),
        ):
            setattr(card, name, value)

        repriced_at = refreshed_at + 3_600_000
        plans._refresh_signal(db, user, card, signal, repriced_at, promoted=False)

        assert signal.opened_at == original_opened, "original publication identity is stable"
        assert signal.entry == card.entry
        assert signal.stop == card.stop
        assert signal.target == card.tp1
        assert signal.state == "not_filled"
        assert signal.order_type == "LIMIT"
        assert signal.filled is False
        assert signal.closed_at is None
        assert signal.r_multiple is None
        assert signal.result_state is None
        assert signal.result_notified_at is None
        meta = json.loads(signal.why_json or "{}")
        assert meta["first_published_at"] == original_opened
        assert meta["refreshed_at"] == repriced_at
        assert meta["refresh_count"] == 2
        assert meta["tp2"] == card.tp2
        assert meta["tp3"] == card.tp3
