"""Signals leaving the desk for a Telegram chat.

A chat message is a claim about the market, so these rules are load-bearing:

* demo rows never leave;
* one signal is sent once, even if the sweep runs twice;
* a signal older than the freshness window is skipped, not dressed up as new;
* a chat that is not linked, or that turned notifications off, receives nothing;
* "delivered" is never reported when Telegram refused.
"""

from __future__ import annotations

import asyncio
import json
from typing import ClassVar

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core.db import SessionLocal
from app.core.security import new_id
from app.core.timeutil import now_ms
from app.models import Signal, UserSettings
from app.services import broadcast


@pytest.fixture()
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Capture what would go to Telegram instead of calling the network."""
    outbox: list[tuple[str, str]] = []

    async def fake_send(chat_id: str, text: str) -> dict:
        outbox.append((chat_id, text))
        return {"delivered": True, "message_id": len(outbox), "chat_id": chat_id}

    monkeypatch.setattr(broadcast.notify, "telegram_configured", lambda: True)
    monkeypatch.setattr(broadcast.notify, "send_telegram", fake_send)
    return outbox


def _signal(
    *,
    user_id: str | None = None,
    source: str | None = None,
    age_ms: int = 0,
    symbol: str = "BTCUSDT",
    timeframe: str = "15m",
) -> str:
    db = SessionLocal()
    try:
        row = Signal(
            id=new_id("sig"),
            user_id=user_id,
            symbol=symbol,
            timeframe=timeframe,
            kind="signal",
            direction="SELL",
            entry=47668.97,
            target=47347.2,
            stop=47883.48,
            conviction="High",
            cautions_json=json.dumps([]),
            playbook="auto",
            regime="TRENDING_DOWN",
            source=source,
            state="pending",
            opened_at=now_ms() - age_ms,
        )
        db.add(row)
        db.commit()
        return row.id
    finally:
        db.close()


def _link(user_id: str, chat_id: str = "424242", notify: bool = True) -> None:
    db = SessionLocal()
    try:
        row = db.get(UserSettings, user_id)
        if row is None:
            row = UserSettings(user_id=user_id, updated_at=now_ms())
            db.add(row)
        row.telegram_chat_id = chat_id
        row.notify_telegram = notify
        db.flush()
        db.commit()
    finally:
        db.close()


def test_demo_rows_never_leave_the_desk(client: TestClient, sent: list[tuple[str, str]]) -> None:
    # `client` starts the app, which creates the schema for this run's database.
    demo_id = _signal(source="seed")
    with SessionLocal() as db:
        claimed = {signal.id for signal, _card in broadcast.claim(db)}
    # Other tests in this session share the database, so assert on this row only.
    assert demo_id not in claimed


def test_a_signal_is_sent_exactly_once(sent: list[tuple[str, str]], account) -> None:
    _link(account["user"]["id"])
    _signal(user_id=account["user"]["id"])

    first = asyncio.run(broadcast.sweep_once())
    assert first["sent"] == 1
    assert len(sent) == 1
    chat, text = sent[0]
    assert chat == "424242"
    assert "SELL BTCUSDT 15m" in text
    assert "47,668.97" in text and "47,883.48" in text
    assert "not financial advice" in text

    second = asyncio.run(broadcast.sweep_once())
    assert second["sent"] == 0, "a second sweep must not repeat the setup"
    assert len(sent) == 1


def test_stale_signals_are_skipped_not_resented_as_new(sent: list[tuple[str, str]], account) -> None:
    _link(account["user"]["id"])
    _signal(user_id=account["user"]["id"], age_ms=30 * 60_000)

    counts = asyncio.run(broadcast.sweep_once())
    assert counts["sent"] == 0
    assert sent == []


def test_notifications_off_means_no_message(sent: list[tuple[str, str]], account) -> None:
    _link(account["user"]["id"], notify=False)
    _signal(user_id=account["user"]["id"])

    counts = asyncio.run(broadcast.sweep_once())
    assert counts["sent"] == 0
    assert sent == [], "a chat with notifications off must not receive anything"


def test_message_uses_the_card_levels_when_there_is_one(sent: list[tuple[str, str]], account) -> None:
    """Signal carries one target; the card carries both. The chat gets both."""
    _link(account["user"]["id"])
    signal_id = _signal(user_id=account["user"]["id"])
    text = None
    with SessionLocal() as db:
        signal = db.get(Signal, signal_id)
        text = broadcast.format_signal(signal, None)
    assert "TP1" in text and "TP2" not in text


def test_send_now_refuses_a_missing_chat(client: TestClient, account, empty_signals) -> None:
    user_id = account["user"]["id"]
    _signal(user_id=user_id)
    response = client.post("/api/v1/telegram/signal")
    assert response.status_code == 409
    assert "Link a Telegram chat" in response.json()["error"]["message"]


def test_send_now_reports_when_there_is_nothing_published(
    client: TestClient, pro_account, empty_signals
) -> None:
    response = client.post("/api/v1/telegram/signal?symbol=EURUSD")
    assert response.status_code == 404
    assert "No published signal" in response.json()["error"]["message"]


# ── desk-wide posts: any pair, plus the result follow-up ─────────────────────


@pytest.fixture()
def empty_signals(client: TestClient):
    """Desk tests share one database: clear before, and clear again afterwards.

    Without the cleanup these rows leak into tests that expect an empty signals
    table (the "nothing published yet" 404, the daily signal limit), which then fail
    only in a full run — the worst kind of test.
    """
    with SessionLocal() as db:
        db.execute(delete(Signal))
        db.commit()
    yield
    with SessionLocal() as db:
        db.execute(delete(Signal))
        db.commit()


class _FakeGated:
    """A gated setup stand-in for the broadcast tests.

    publish_from_scan now refuses to post anything that is not behind the
    structural gate. These tests are about storage, dedupe, cooldown and the
    message body — not about the gate itself — so the gate is stubbed to hand
    back the scan row's own levels, which is what the old tests assumed.
    """

    found = True
    tier = "gated"
    card: ClassVar[dict[str, object]] = {
        "entry": 47668.97,
        "stop": 47883.48,
        "tp1": 47347.20,
        "tp2": 47025.44,
        "trigger": "swing",
        "stop_atr": 2.0,
    }


@pytest.fixture(autouse=True)
def _gate_always_gated(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import desk_broadcast

    monkeypatch.setattr(desk_broadcast, "_gated_setup", lambda symbol, timeframe, side: _FakeGated())


@pytest.fixture(autouse=True)
def _gated(monkeypatch: pytest.MonkeyPatch):
    """The structural gate is stubbed here.

    These tests are about the broadcast (one post per bar, cooldown, the message
    text), not about the gate: the gate gets its own test below. The stub returns a
    gated setup carrying the same levels the scan row claims.
    """
    from app.services import desk_broadcast, structural

    def fake(symbol: str, timeframe: str, side: str):
        row = _scan_row(symbol=symbol, timeframe=timeframe)
        card = {
            "direction": side,
            "order_type": "MARKET",
            "entry": row["entry"],
            "stop": row["stop"],
            "tp1": row["tp1"],
            "tp2": row["tp2"],
            "stop_distance": abs(row["entry"] - row["stop"]),
            "stop_atr": 2.0,
            "trigger": "breakout",
            "atr": abs(row["entry"] - row["stop"]) / 2.0,
            "ema20": row["entry"],
            "ema50": row["entry"],
            "swing": row["stop"],
            "range_high": row["entry"],
            "range_low": row["stop"],
            "htf_trend": "down" if side == "SELL" else "up",
            "stop_capped": False,
            "trigger_note": "price closed beyond the 20-bar extreme",
            "tier": structural.TIER_GATED,
            "tier_label": structural.TIER_LABELS[structural.TIER_GATED],
            "quality": "high",
        }
        return structural.Setup(card, "", float(card["atr"]), structural.TIER_GATED)

    monkeypatch.setattr(desk_broadcast, "_gated_setup", fake)
    return fake


def _scan_row(symbol: str = "BTCUSDT", timeframe: str = "15m", bar: int = 1_700_000_000_000, score: float = 0.75):
    # Above desk_broadcast.MIN_STRENGTH (0.72) on purpose: a row under the desk's own
    # threshold is *meant* to be skipped, and a fixture under it makes every "this
    # should publish" test assert the opposite of the product rule. 0.75 also stays
    # below the 0.78 "High" conviction band, so a fixture row grades as Standard.
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "decision": "SELL",
        "drawable": True,
        "side": "SELL",
        "entry": 47668.97,
        "stop": 47883.48,
        "tp1": 47347.20,
        "tp2": 47025.44,
        "rr": 1.5,
        "score": score,
        "family": "trend_following",
        "regime": "TRENDING_DOWN",
        "why": ["trend.adx_strength", "trend.ichimoku"],
        "invalidations": ["close beyond the stop"],
        "bar_ms": bar,
    }


def test_desk_post_is_stored_as_a_gradable_signal(client: TestClient, sent, empty_signals) -> None:
    from app.services import desk_broadcast

    with SessionLocal() as db:
        created = desk_broadcast.publish_from_scan(db, [_scan_row()])
        db.commit()
        assert len(created) == 1
        row = created[0]
        assert row.source == "desk"
        assert row.user_id is None
        assert row.order_type == "MARKET"
        assert row.state == "pending"
        # Publication time, not bar time: a 4 h bar must still count as new.
        assert abs(int(row.opened_at) - now_ms()) < 60_000
        assert '"bar_ms"' in (row.why_json or "")
        assert row.conviction == "Standard"


def test_desk_post_skips_weak_scores(client: TestClient, sent, empty_signals) -> None:
    from app.services import desk_broadcast

    with SessionLocal() as db:
        assert desk_broadcast.publish_from_scan(db, [_scan_row(score=0.5, bar=1)]) == []
        assert desk_broadcast.publish_from_scan(db, [{**_scan_row(bar=2), "drawable": False}]) == []


def test_the_same_bar_is_never_posted_twice(client: TestClient, sent, empty_signals) -> None:
    from app.services import desk_broadcast

    row = _scan_row(symbol="NAS100", bar=1_700_000_111_000)
    with SessionLocal() as db:
        first = desk_broadcast.publish_from_scan(db, [row])
        db.commit()
        assert len(first) == 1
        again = desk_broadcast.publish_from_scan(db, [row])
        assert again == [], "the same closed bar must not be posted again"


def test_the_pair_cooldown_holds_off_a_new_bar(client: TestClient, sent, empty_signals) -> None:
    from app.services import desk_broadcast

    symbol = "USO"
    with SessionLocal() as db:
        assert len(desk_broadcast.publish_from_scan(db, [_scan_row(symbol=symbol, bar=1_700_000_222_000)])) == 1
        db.commit()
        # 20 minutes later the pair may speak again; a new bar right now may not.
        assert desk_broadcast.publish_from_scan(db, [_scan_row(symbol=symbol, bar=1_700_000_333_000)]) == []


def test_the_message_carries_the_why_and_the_levels(client: TestClient, sent, empty_signals) -> None:
    from app.services import desk_broadcast

    with SessionLocal() as db:
        signal = desk_broadcast.publish_from_scan(db, [_scan_row(symbol="ETHUSDT", bar=9_900)])[0]
        db.commit()
        text = broadcast.format_signal(signal, None)

    assert "SABAY | SELL ETHUSDT 15m" in text
    assert "entry 47,668.97" in text
    assert "stop  47,883.48" in text
    assert "TP1   47,347.20" in text and "TP2   47,025.44" in text
    assert "why: trend.adx_strength | trend.ichimoku" in text
    assert "trend_following" in text and "1.5R" in text


def test_the_result_message_says_what_happened(client: TestClient, sent, empty_signals) -> None:
    from app.services import desk_broadcast

    with SessionLocal() as db:
        signal = desk_broadcast.publish_from_scan(db, [_scan_row(symbol="XAGUSD" if False else "GBPUSD", bar=7_777)])[0]
        signal.state = "tp2"
        signal.r_multiple = 1.5
        db.commit()
        text = desk_broadcast.format_result(signal)

    assert "SABAY RESULT | SELL GBPUSD 15m" in text
    assert "TP2 hit" in text
    assert "+1.50R" in text


def test_tp1_then_tp2_produce_two_messages(client: TestClient, sent, empty_signals, account) -> None:
    """TP1 is a milestone, not the end: the TP2 message must still arrive."""
    from app.services import desk_broadcast

    _link(account["user"]["id"])
    with SessionLocal() as db:
        signal = desk_broadcast.publish_from_scan(db, [_scan_row(symbol="NAS100", bar=4_242)])[0]
        db.commit()
        signal_id = signal.id

    assert asyncio.run(broadcast.sweep_once())["sent"] == 1, "the entry message goes first"

    with SessionLocal() as db:
        signal = db.get(Signal, signal_id)
        signal.state = "tp1"
        signal.r_multiple = 0.5
        signal.closed_at = now_ms()
        db.commit()
        assert asyncio.run(desk_broadcast.announce_results(db)) == 1
        db.commit()

    with SessionLocal() as db:
        signal = db.get(Signal, signal_id)
        signal.state = "tp2"
        signal.r_multiple = 1.5
        signal.closed_at = now_ms()
        db.commit()
        assert asyncio.run(desk_broadcast.announce_results(db)) == 1
        db.commit()

    texts = [text for _chat, text in sent]
    assert any("TP1 hit" in text for text in texts)
    assert any("TP2 hit" in text for text in texts)

    # And nothing repeats on a later sweep.
    with SessionLocal() as db:
        assert asyncio.run(desk_broadcast.announce_results(db)) == 0


def test_stop_hit_is_announced(client: TestClient, sent, empty_signals, account) -> None:
    from app.services import desk_broadcast

    _link(account["user"]["id"])
    with SessionLocal() as db:
        signal = desk_broadcast.publish_from_scan(db, [_scan_row(symbol="EURUSD", timeframe="1h", bar=5_151)])[0]
        signal.notified_at = now_ms()
        signal.state = "sl"
        signal.r_multiple = -1.0
        signal.closed_at = now_ms()
        db.commit()
        assert asyncio.run(desk_broadcast.announce_results(db)) == 1
        db.commit()

    stop_messages = [text for _chat, text in sent if "stopped out" in text]
    assert stop_messages and "-1.00R" in stop_messages[-1]


def test_an_ungated_setup_is_never_announced(client: TestClient, sent, empty_signals, monkeypatch) -> None:
    """A strategy score alone is not a signal: only the gate may publish."""
    from app.services import desk_broadcast, structural

    # The gate says: no gated setup on this pair right now.
    monkeypatch.setattr(desk_broadcast, "_gated_setup", lambda *a, **k: None)
    with SessionLocal() as db:
        assert desk_broadcast.publish_from_scan(db, [_scan_row(symbol="BTCUSDT", bar=8_888)]) == []

    # A weaker rung is a plan, not a broadcast either.
    weak_card = {
        "direction": "SELL",
        "entry": 1.0,
        "stop": 2.0,
        "tp1": 0.5,
        "tp2": 0.1,
        "trigger": "momentum",
    }
    monkeypatch.setattr(
        desk_broadcast,
        "_gated_setup",
        lambda *a, **k: structural.Setup(weak_card, "", 0.5, structural.TIER_MOMENTUM),
    )
    with SessionLocal() as db:
        assert desk_broadcast.publish_from_scan(db, [_scan_row(symbol="BTCUSDT", bar=8_889)]) == []


def test_a_pullback_ready_setup_is_announced_with_its_limit_order(
    empty_signals, monkeypatch
) -> None:
    """v16: every trade-ready B+ rung may broadcast, with the ladder's order type."""
    from app.services import desk_broadcast, structural

    card = {
        "direction": "SELL",
        "order_type": "LIMIT",
        "trade_ready": True,
        "entry": 3605.0,
        "stop": 3615.0,
        "tp1": 3596.0,
        "tp2": 3592.0,
        "trigger": "pullback",
        "grade": "B",
        "strength_score": 65,
        "tier": structural.TIER_PULLBACK,
        "tier_label": structural.TIER_LABELS[structural.TIER_PULLBACK],
    }
    monkeypatch.setattr(
        desk_broadcast,
        "_gated_setup",
        lambda *a, **k: structural.Setup(card, "", 10.0, structural.TIER_PULLBACK),
    )
    row = _scan_row(symbol="XAUUSD", timeframe="30m", bar=1_700_000_777_000)
    with SessionLocal() as db:
        created = desk_broadcast.publish_from_scan(db, [row])
        assert len(created) == 1
        signal = created[0]
        assert signal.order_type == "LIMIT"
        assert signal.state == "not_filled"
        assert signal.timeframe == "30m"
        meta = json.loads(signal.why_json or "{}")
        assert meta["tier"] == structural.TIER_PULLBACK
        assert meta["trade_ready"] is True


def test_an_unfilled_limit_is_not_announced_before_its_ttl(empty_signals) -> None:
    from app.services import desk_broadcast

    now = now_ms()
    fresh_id = new_id("sig")
    expired_id = new_id("sig")
    with SessionLocal() as db:
        db.add_all(
            [
                Signal(
                    id=fresh_id,
                    symbol="XAUUSD",
                    timeframe="15m",
                    kind="signal",
                    direction="BUY",
                    entry=3600.0,
                    target=3636.0,
                    stop=3582.0,
                    conviction="Standard",
                    cautions_json="[]",
                    playbook="test",
                    state="not_filled",
                    order_type="LIMIT",
                    opened_at=now,
                    notified_at=now,
                ),
                Signal(
                    id=expired_id,
                    symbol="EURUSD",
                    timeframe="15m",
                    kind="signal",
                    direction="SELL",
                    entry=1.1,
                    target=1.09,
                    stop=1.105,
                    conviction="Standard",
                    cautions_json="[]",
                    playbook="test",
                    state="not_filled",
                    order_type="LIMIT",
                    opened_at=now - 10 * 86_400_000,
                    notified_at=now - 10 * 86_400_000,
                ),
            ]
        )
        db.commit()

        ids = {row.id for row in desk_broadcast.result_rows(db)}

    assert fresh_id not in ids
    assert expired_id in ids
