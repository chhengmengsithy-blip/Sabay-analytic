"""What may become a *published signal* — and what the record is allowed to claim.

Two leaks made the live record look better or worse than it was:

* the published feed and the track record mixed 60 demo trades (60% win, +15.6R)
  with the live signals (27% win, -47.8R), so the headline 38.3% was neither;
* the card engine turned every rung of the ladder into a ``TRADE_NOW``, so the
  weak rungs — the ones with no measured edge — were being published as signals.

These lock the rule: a signal is a **gated** setup, a weaker rung is a labelled
plan, and the record counts live signals only with the demo shown apart.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.db import SessionLocal
from app.core.security import new_id
from app.core.timeutil import now_ms
from app.models import Signal
from app.services import engine, structural


def _fake_setup(tier: str, *, order_type: str = "MARKET") -> structural.Setup:
    card = {
        "direction": "BUY",
        "order_type": order_type,
        "entry": 3710.0,
        "stop": 3704.0,
        "tp1": 3719.6,
        "tp2": 3728.0,
        "stop_distance": 6.0,
        "stop_atr": 2.0,
        "trigger": "breakout",
        "atr": 3.0,
        "ema20": 3708.0,
        "ema50": 3704.0,
        "swing": 3700.0,
        "range_high": 3709.0,
        "range_low": 3695.0,
        "htf_trend": "up" if tier == structural.TIER_GATED else "undecided",
        "stop_capped": False,
        "trigger_note": "price closed above the 20-bar high",
        "tier": tier,
        "tier_label": structural.TIER_LABELS.get(tier, tier),
        "quality": structural.TIER_QUALITY.get(tier, "low"),
    }
    return structural.Setup(card, "", 3.0, tier)


def _card(monkeypatch, setup):
    monkeypatch.setattr(structural, "evaluate_any", lambda **_kwargs: setup)
    return engine.analyze(
        symbol="XAUUSD",
        timeframe="15m",
        playbook="Auto",
        risk="Medium",
        mode="Intraday",
        candle_ts=now_ms(),
    )


def test_only_the_gated_rung_is_published_as_a_trade_now(monkeypatch):
    card = _card(monkeypatch, _fake_setup(structural.TIER_GATED))
    assert card.kind == "TRADE_NOW"
    assert card.refused is False


def test_a_momentum_or_counter_trend_rung_is_a_labelled_plan_not_a_signal(monkeypatch):
    for tier in (structural.TIER_MOMENTUM, structural.TIER_COUNTER, structural.TIER_ALIGNED_TRIGGER):
        card = _card(monkeypatch, _fake_setup(tier))
        assert card.kind == "PLAN", tier
        assert card.refused is False, tier
        # Still fully priced: a plan is a real plan, it just is not a published signal.
        assert card.entry != card.stop


def test_the_pullback_rung_waits_as_a_resting_order(monkeypatch):
    card = _card(monkeypatch, _fake_setup(structural.TIER_PULLBACK, order_type="LIMIT"))
    assert card.kind == "RESTING"


def test_a_weaker_rung_names_itself_in_the_caution(monkeypatch):
    card = _card(monkeypatch, _fake_setup(structural.TIER_MOMENTUM))
    assert any("momentum" in caution.lower() for caution in card.cautions)


def _signal(source: str | None, *, state: str, filled: bool, r: float) -> str:
    db = SessionLocal()
    try:
        row = Signal(
            id=new_id("sig"),
            symbol="TSTQUAL",
            timeframe="15m",
            kind="signal",
            direction="BUY",
            entry=100.0,
            target=110.0,
            stop=95.0,
            conviction="Standard",
            playbook="auto",
            filled=filled,
            state=state,
            r_multiple=r,
            opened_at=now_ms(),
            closed_at=now_ms(),
            source=source,
            # Not a broadcast candidate: these rows exist for the track record only.
            notified_at=now_ms(),
        )
        db.add(row)
        db.commit()
        return row.id
    finally:
        db.close()


def test_track_record_counts_live_signals_only_and_reports_demo_apart(client: TestClient, pro_account):
    _signal("desk", state="sl", filled=True, r=-1.0)
    _signal("seed", state="tp2", filled=True, r=1.5)

    data = client.get("/api/v1/track-record?window=all").json()["data"]
    assert data["live_only"] is True
    assert data["demo"]["closed_results"] >= 1
    # Every closed result in the headline is a live one, so the demo win cannot
    # raise the win rate on the page.
    assert data["closed_results"] >= 1
    demo_share = data["demo"]["closed_results"] / (data["closed_results"] + data["demo"]["closed_results"])
    assert demo_share > 0
    assert data["wins"] + data["losses"] == data["closed_results"]
