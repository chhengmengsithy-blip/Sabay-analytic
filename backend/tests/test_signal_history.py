"""The history the chart stamps on its candles.

A chart marker is only honest if it says *when* a signal existed and *whose* record
it is. These tests pin both: the pair filter, and the provenance field that lets the
page draw the desk's demo history as DEMO instead of passing it off as its own.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.db import SessionLocal
from app.core.security import new_id
from app.core.timeutil import now_ms
from app.models import Signal


def _signal(symbol: str, timeframe: str, direction: str, source: str | None) -> str:
    db = SessionLocal()
    try:
        row = Signal(
            id=new_id("sig"),
            symbol=symbol,
            timeframe=timeframe,
            kind="signal",
            direction=direction,
            entry=100.0,
            target=110.0,
            stop=95.0,
            conviction=0.7,
            playbook="auto",
            filled=False,
            state="pending",
            opened_at=now_ms(),
            source=source,
        )
        db.add(row)
        db.commit()
        return row.id
    finally:
        db.close()


def test_signal_rows_expose_provenance(client: TestClient, pro_account) -> None:
    """`source` travels with the row: seed history must never look like the record."""
    live = _signal("HISTSIG", "15m", "BUY", None)
    demo = _signal("HISTSIG", "1h", "SELL", "seed")

    body = client.get("/api/v1/signals?symbol=HISTSIG&limit=50").json()["data"]["signals"]
    by_id = {row["id"]: row for row in body}
    assert by_id[live]["source"] is None
    assert by_id[demo]["source"] == "seed"


def test_signals_can_be_filtered_by_timeframe(client: TestClient, pro_account) -> None:
    _signal("HISTTF", "15m", "BUY", None)
    _signal("HISTTF", "4h", "SELL", None)

    body = client.get("/api/v1/signals?symbol=HISTTF&timeframe=4h&limit=50").json()["data"]["signals"]
    assert body, "the pair must have its own row"
    assert {row["timeframe"] for row in body} == {"4h"}


def test_signal_history_limit_is_not_capped_at_one_hundred(client: TestClient, pro_account) -> None:
    """The Chart asks for the full history; the old cap silently cut it at 100."""
    for _ in range(105):
        _signal("HISTLIM", "15m", "BUY", None)
    response = client.get("/api/v1/signals?symbol=HISTLIM&timeframe=15m&limit=500")
    assert response.status_code == 200, response.text
    body = response.json()["data"]["signals"]
    assert len(body) == 105


def test_result_filters_cover_three_target_and_timeout_states(client: TestClient, pro_account) -> None:
    symbol = "TSTUSD"
    now = now_ms()
    cases = [
        ("sig-filter-tp3", "tp3", 1.8, True),
        ("sig-filter-tp2sl", "tp2_sl", 0.7, True),
        ("sig-filter-timeout-win", "timed_out", 0.2, True),
        ("sig-filter-sl", "sl", -1.0, True),
        ("sig-filter-not-filled", "not_filled", None, False),
        ("sig-filter-pending", "pending", None, False),
    ]
    with SessionLocal() as db:
        for signal_id, state, r_multiple, filled in cases:
            db.add(
                Signal(
                    id=signal_id,
                    symbol=symbol,
                    timeframe="15m",
                    kind="signal",
                    direction="BUY",
                    entry=100.0,
                    target=101.0,
                    stop=99.0,
                    conviction="Standard",
                    cautions_json="[]",
                    playbook="test",
                    state=state,
                    opened_at=now,
                    closed_at=now if filled else None,
                    r_multiple=r_multiple,
                    filled=filled,
                )
            )
        db.commit()

    try:
        def ids(result: str) -> set[str]:
            body = client.get(f"/api/v1/signals?symbol={symbol}&result={result}&limit=50").json()
            assert body["ok"] is True
            return {row["id"] for row in body["data"]["signals"]}

        assert ids("wins") == {"sig-filter-tp3", "sig-filter-tp2sl", "sig-filter-timeout-win"}
        assert ids("losses") == {"sig-filter-sl"}
        assert ids("unfilled") == {"sig-filter-not-filled", "sig-filter-pending"}
    finally:
        with SessionLocal() as db:
            for signal_id, _state, _r, _filled in cases:
                row = db.get(Signal, signal_id)
                if row is not None:
                    db.delete(row)
            db.commit()


def test_signal_feed_never_shows_another_accounts_private_reads(client: TestClient, pro_account) -> None:
    global_id = _signal("HISTPRIV", "15m", "BUY", None)
    with SessionLocal() as db:
        other = Signal(
            id=new_id("sig"),
            user_id="usr_somebody_else",
            symbol="HISTPRIV",
            timeframe="15m",
            kind="PLAN",
            direction="BUY",
            entry=100.0,
            target=110.0,
            stop=95.0,
            conviction="Standard",
            playbook="auto",
            state="pending",
            opened_at=now_ms(),
        )
        db.add(other)
        db.commit()
        other_id = other.id
    rows = client.get("/api/v1/signals?symbol=HISTPRIV&limit=100").json()["data"]["signals"]
    ids = {row["id"] for row in rows}
    assert global_id in ids
    assert other_id not in ids, "another account's read must not leak into this account's feed"
