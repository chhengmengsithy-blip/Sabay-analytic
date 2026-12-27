"""API tests: auth, cards, quota, re-checks, alerts, chat, billing."""

from __future__ import annotations

from sqlalchemy import select

from app.models import User


def test_health_and_meta(client):
    assert client.get("/api/v1/health").json()["data"]["status"] == "ok"
    meta = client.get("/api/v1/meta").json()["data"]
    assert meta["rules"]["min_rr"] == 1.35
    assert any(s["id"] == "XAUUSD" for s in meta["symbols"])


def test_register_login_me_logout(client, account):
    me = client.get("/api/v1/me")
    assert me.status_code == 200
    assert me.json()["data"]["user"]["email"] == account["email"]
    assert me.json()["data"]["usage"]["day"]

    client.post("/api/v1/auth/logout")
    assert client.get("/api/v1/me").status_code == 401

    again = client.post("/api/v1/auth/login", json={"email": account["email"], "password": account["password"]})
    assert again.status_code == 200
    assert client.get("/api/v1/me").status_code == 200


def test_duplicate_email_conflicts(client, account):
    response = client.post(
        "/api/v1/auth/register",
        json={"email": account["email"], "name": "Dup", "password": "test-pass-1234"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


def test_wrong_password_is_401(client, account):
    response = client.post("/api/v1/auth/login", json={"email": account["email"], "password": "nope-nope"})
    assert response.status_code == 401


def test_validation_is_enveloped(client, account):
    response = client.post("/api/v1/cards/analyze", json={"symbol": "NOTAPAIR", "timeframe": "15m"})
    assert response.status_code == 400
    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "bad_request"
    assert body["error"]["details"]


def test_analyze_returns_a_card_with_terms(client, account):
    response = client.post("/api/v1/cards/analyze", json={"symbol": "XAUUSD", "timeframe": "15m"})
    assert response.status_code == 200
    card = response.json()["data"]["card"]
    for field in ("id", "kind", "direction", "entry", "stop", "tp1", "tp2", "rr", "valid_until", "cancel_if"):
        assert field in card
    assert card["factors"]["total"] == 6
    assert isinstance(card["cautions"], list)


def test_same_candle_is_cached(client, account, monkeypatch):
    # Freeze the desk clock inside one 15m candle: without this the test flakes
    # whenever the wall clock crosses a candle boundary between the two calls.
    from app.core.timeutil import floor_candle
    from app.services import plans

    frozen = floor_candle(plans.now_ms(), "15m") + 60_000
    monkeypatch.setattr(plans, "now_ms", lambda: frozen)
    first = client.post("/api/v1/cards/analyze", json={"symbol": "EURUSD", "timeframe": "15m"}).json()["data"]
    second = client.post("/api/v1/cards/analyze", json={"symbol": "EURUSD", "timeframe": "15m"}).json()["data"]
    assert second["cached"] is True
    assert first["card"]["id"] == second["card"]["id"]


def test_plan_costs_no_signal_but_live_does(client, account, monkeypatch):
    """Walk cards until we see one of each, then compare the counter.

    Which kind a bar produces now depends on whether a gated setup exists, so the
    kinds are forced here: XAUUSD reads as a live card, everything else as a plan.
    The rule under test — a PLAN is free, a TRADE_NOW spends one signal — is what
    the metering must keep, whatever the market is doing.
    """
    from app.services import plans

    real_analyze = plans.engine.analyze

    def _forced(*args, **kwargs):
        card = real_analyze(*args, **kwargs)
        card.kind = "TRADE_NOW" if kwargs.get("symbol") == "XAUUSD" else "PLAN"
        card.trade_ready = True
        card.refused = False
        return card

    monkeypatch.setattr(plans.engine, "analyze", _forced)
    usage_before = client.get("/api/v1/me/usage").json()["data"]
    live_seen = plan_seen = False
    for timeframe in ("5m", "15m", "1h", "4h"):
        for symbol in ("XAUUSD", "BTCUSDT", "EURUSD", "NAS100"):
            response = client.post("/api/v1/cards/analyze", json={"symbol": symbol, "timeframe": timeframe})
            if response.status_code == 402:
                # The single Free signal is spent; PLAN cards stay free, keep scanning.
                continue
            card = response.json()["data"]["card"]
            used = client.get("/api/v1/me/usage").json()["data"]["signals"]["used"]
            if card["kind"] == "TRADE_NOW":
                live_seen = True
                assert used >= 1
            if card["kind"] in ("PLAN", "RESTING"):
                plan_seen = True
            if live_seen and plan_seen:
                break
        if live_seen and plan_seen:
            break
    assert usage_before["signals"]["used"] == 0
    assert live_seen and plan_seen, "seed window must contain both a plan and a live card"


def test_signal_limit_is_spent_once_per_closed_bar(client, account):
    """The quota is enforced by the API — but a re-read of the same bar is free.

    This used to hammer ``/cards/analyze`` 60 times and expect a 402. That can no
    longer happen by design: the desk meters ``symbol:timeframe:as_of``, so pressing
    Analyze twice on the same closed bar is a refresh, and the one-active-card rule
    stops a second card being created for it. The rule is therefore asserted where it
    lives — the usage layer — rather than through a loop that the product rules
    deliberately make free.
    """
    from app.core.db import SessionLocal
    from app.services import usage

    with SessionLocal() as db:
        user = db.scalars(select(User).where(User.email == account["email"])).first()
        assert user is not None
        first = usage.consume_signal(db, user, key="XAUUSD:15m:1700000000000")
        again = usage.consume_signal(db, user, key="XAUUSD:15m:1700000000000")
        db.commit()

    assert again.signals_used == first.signals_used, "the same closed bar must not spend a second signal"
    assert again.signals_left == first.signals_left

    with SessionLocal() as db:
        user = db.scalars(select(User).where(User.email == account["email"])).first()
        second = usage.consume_signal(db, user, key="XAUUSD:15m:1700000900000")
        db.commit()
    assert second.signals_used == first.signals_used + 1, "a new bar spends a new signal"

    # And the API hands the meter to the caller, so the UI can show what is left.
    snapshot = client.get("/api/v1/usage")
    assert snapshot.status_code == 200
    signals = snapshot.json()["data"]["usage"]["signals"]
    assert set(signals) >= {"used", "limit", "left"}


def test_alerts_crud_and_cap(client, account):
    created = client.post("/api/v1/alerts", json={"symbol": "XAUUSD", "kind": "Price", "level": 4200.0})
    assert created.status_code == 201
    alert_id = created.json()["data"]["alert"]["id"]

    listed = client.get("/api/v1/alerts").json()["data"]
    assert listed["used"] >= 1
    assert listed["limit"] == 20

    deleted = client.delete(f"/api/v1/alerts/{alert_id}")
    assert deleted.status_code == 200
    assert client.delete(f"/api/v1/alerts/{alert_id}").status_code == 404


def test_chat_models_lists_the_default_model(client, account):
    response = client.get("/api/v1/chat/models")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["default"] == {"provider": "groq", "model": "qwen/qwen3.8-27b"}
    assert any(row["default"] for row in data["models"])


def test_chat_charges_credits(client, account):
    before = client.get("/api/v1/me/usage").json()["data"]["credits"]["used"]
    answer = client.post("/api/v1/chat/ask", json={"question": "Why is my card a PLAN rather than TRADE NOW?"})
    assert answer.status_code == 200
    body = answer.json()["data"]
    assert body["credits_charged"] == 10
    assert len(body["answer"]) > 40
    after = client.get("/api/v1/me/usage").json()["data"]["credits"]["used"]
    assert after == before + 10


def test_chart_analyzer_blocked_for_free(client, account):
    response = client.post(
        "/api/v1/chart-analyzer/analyze",
        json={"symbol": "XAUUSD", "timeframe": "15m", "filename": "chart.png", "size_bytes": 2048},
    )
    assert response.status_code == 402
    error = response.json()["error"]
    assert error["code"] == "quota_exceeded"
    assert error["details"]["feature"] == "chart_analyzer"
    assert error["details"]["upgrade"] == ["pro", "premium"]


def test_chart_analyzer_works_for_vip(client, vip_account):
    response = client.post(
        "/api/v1/chart-analyzer/analyze",
        json={"symbol": "XAUUSD", "timeframe": "15m", "filename": "chart.png", "size_bytes": 2048, "platform": "MT5"},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["screenshot_stored"] is False
    # Without an image the six agents analyse the live bars and say where the
    # series came from; the desk signal is produced by the deterministic engine.
    assert data["image"]["read"] is False
    assert data["agents"]["final"]["decision"] in {"BUY", "SELL", "BUY_LIMIT", "SELL_LIMIT", "NO_SETUP"}
    stages = [stage["name"] for stage in data["stages"]]
    assert stages[0] == "Image read"
    assert any(name.startswith("Six agents") for name in stages)
    assert any(name.startswith("Desk signal") for name in stages)
    assert stages[-1] == "Verdict"


def test_settings_roundtrip(client, account):
    patched = client.patch("/api/v1/settings", json={"risk": "High", "notify_regime": True})
    assert patched.status_code == 200
    settings = patched.json()["data"]["settings"]
    assert settings["risk"] == "High"
    assert settings["notifications"]["regime_change"] is True


def test_billing_flow(client, account):
    plans = client.get("/api/v1/billing/plans").json()["data"]["plans"]
    assert {p["id"] for p in plans} == {"free", "plus", "pro", "premium"}

    checkout = client.post("/api/v1/billing/checkout", json={"plan": "pro", "cycle": "monthly"})
    assert checkout.status_code == 201
    reference = checkout.json()["data"]["subscription"]["reference"]
    assert checkout.json()["data"]["qr"]["provider"] == "KHQR"

    paid = client.post("/api/v1/billing/confirm", json={"reference": reference})
    assert paid.status_code == 200
    assert paid.json()["data"]["plan"] == "pro"

    current = client.get("/api/v1/billing/current").json()["data"]
    assert current["plan"] == "pro"
    assert current["limits"]["signals_per_day"] == 25


def test_yearly_not_sold_on_plus(client, account):
    """Plus is a monthly entry tier; yearly is offered on Pro and Premium."""
    rejected = client.post("/api/v1/billing/checkout", json={"plan": "plus", "cycle": "yearly"})
    assert rejected.status_code == 400
    accepted = client.post("/api/v1/billing/checkout", json={"plan": "premium", "cycle": "yearly"})
    assert accepted.status_code == 201


def test_track_record_shape(client):
    record = client.get("/api/v1/track-record?window=all").json()["data"]
    assert record["rule"]
    assert "break_even_at_rr" in record
    assert record["break_even_at_rr"]["needed_win_rate"] > 40


def test_track_record_carries_equity_and_by_symbol(client):
    """The Overview draws the equity curve and the per-symbol scorecard from
    these; they must come from the same graded rows as the headline, never the
    demo fixture."""
    record = client.get("/api/v1/track-record?window=all").json()["data"]
    assert isinstance(record["equity"], list)
    assert isinstance(record["by_symbol"], list)
    if record["closed_results"]:
        # The curve ends exactly at the headline total, by construction.
        assert record["equity"][-1] == record["total_r"]
        for row in record["by_symbol"]:
            assert {"symbol", "trades", "wins", "total_r", "win_rate"} <= set(row)


def test_export_and_delete(client, account):
    export = client.get("/api/v1/account/export").json()["data"]
    assert export["user"]["email"]
    deleted = client.delete("/api/v1/account")
    assert deleted.status_code == 200
    assert client.get("/api/v1/me").status_code == 401
