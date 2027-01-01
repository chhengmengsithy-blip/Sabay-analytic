"""Professional journal: structured review fields, trade link, edit and delete."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _trade(client: TestClient) -> dict:
    created = client.post(
        "/api/v1/trades",
        json={
            "symbol": "XAUUSD",
            "side": "BUY",
            "size": 0.02,
            "entry": 3500.0,
            "stop": 3490.0,
            "tp1": 3515.0,
            "origin": "manual",
        },
    )
    assert created.status_code == 201, created.text
    trade_id = created.json()["data"]["trade"]["id"]
    closed = client.patch(f"/api/v1/trades/{trade_id}", json={"exit": 3515.0, "state": "tp1"})
    assert closed.status_code == 200, closed.text
    return closed.json()["data"]["trade"]


def test_structured_journal_round_trip(client: TestClient, account):
    trade = _trade(client)
    created = client.post(
        "/api/v1/journal",
        json={
            "symbol": "XAUUSD",
            "side": "BUY",
            "setup": "Pullback to 20 EMA",
            "timeframe": "15m",
            "rating": 4,
            "tags": ["Followed plan", "patience", "followed plan", "  "],
            "thesis": "HTF uptrend, clean retest.",
            "review": "Filled at the level and ran to TP1.",
            "lesson": "Let the runner reach TP2 next time.",
            "trade_id": trade["id"],
        },
    )
    assert created.status_code == 201, created.text
    entry = created.json()["data"]["entry"]
    assert entry["timeframe"] == "15m"
    assert entry["rating"] == 4
    assert entry["tags"] == ["followed plan", "patience"]
    assert entry["thesis"] == "HTF uptrend, clean retest."
    assert entry["trade_id"] == trade["id"]
    assert entry["trade"]["r_multiple"] == 1.5
    assert entry["trade"]["state"] == "tp1"

    listed = client.get("/api/v1/journal").json()["data"]["entries"]
    assert any(row["id"] == entry["id"] and row["trade"]["id"] == trade["id"] for row in listed)

    patched = client.patch(
        f"/api/v1/journal/{entry['id']}",
        json={"rating": 5, "tags": ["discipline"], "lesson": "Wait for the candle close."},
    )
    assert patched.status_code == 200, patched.text
    updated = patched.json()["data"]["entry"]
    assert updated["rating"] == 5
    assert updated["tags"] == ["discipline"]
    assert updated["lesson"] == "Wait for the candle close."
    assert updated["updated_at"] >= updated["created_at"]

    deleted = client.delete(f"/api/v1/journal/{entry['id']}")
    assert deleted.status_code == 200
    assert all(row["id"] != entry["id"] for row in client.get("/api/v1/journal").json()["data"]["entries"])


def test_journal_requires_text_and_valid_rating(client: TestClient, account):
    empty = client.post(
        "/api/v1/journal",
        json={"symbol": "XAUUSD", "side": "BUY", "setup": "Setup", "body": "   "},
    )
    assert empty.status_code == 400
    bad_rating = client.post(
        "/api/v1/journal",
        json={"symbol": "XAUUSD", "side": "BUY", "setup": "Setup", "body": "note", "rating": 6},
    )
    assert bad_rating.status_code in (400, 422)


def test_journal_edit_and_delete_are_owner_scoped(client: TestClient, account):
    created = client.post(
        "/api/v1/journal",
        json={"symbol": "XAUUSD", "side": "BUY", "setup": "Setup", "body": "private"},
    )
    entry_id = created.json()["data"]["entry"]["id"]

    # Another account cannot edit or delete it, and cannot link its own trade.
    other = TestClient(client.app)
    email = "intruder-journal@desk.test"
    other.post("/api/v1/auth/register", json={"email": email, "name": "Other", "password": "StrongPass123!"})
    other.post("/api/v1/auth/login", json={"email": email, "password": "StrongPass123!", "website": ""})
    assert other.patch(f"/api/v1/journal/{entry_id}", json={"rating": 1}).status_code == 404
    assert other.delete(f"/api/v1/journal/{entry_id}").status_code == 404

    # Linking a trade that belongs to someone else is refused.
    mine = _trade(client)
    linked = other.post(
        "/api/v1/journal",
        json={"symbol": "XAUUSD", "side": "BUY", "setup": "Setup", "body": "steal", "trade_id": mine["id"]},
    )
    assert linked.status_code == 404


def test_journal_blank_setup_and_null_body_patch(client: TestClient, account):
    blank = client.post(
        "/api/v1/journal",
        json={"symbol": "XAUUSD", "side": "BUY", "setup": "   ", "body": "note"},
    )
    assert blank.status_code == 400

    created = client.post(
        "/api/v1/journal",
        json={
            "symbol": "XAUUSD",
            "side": "BUY",
            "setup": "Setup",
            "body": "legacy note",
            "thesis": "Thesis stays.",
        },
    )
    assert created.status_code == 201, created.text
    entry_id = created.json()["data"]["entry"]["id"]
    patched = client.patch(f"/api/v1/journal/{entry_id}", json={"body": None})
    assert patched.status_code == 200, patched.text
    entry = patched.json()["data"]["entry"]
    assert entry["body"] == ""
    assert entry["thesis"] == "Thesis stays."


def test_deleting_a_trade_unlinks_journal_entries(client: TestClient, account):
    trade = _trade(client)
    created = client.post(
        "/api/v1/journal",
        json={
            "symbol": "XAUUSD",
            "side": "BUY",
            "setup": "Setup",
            "thesis": "Linked to the trade.",
            "trade_id": trade["id"],
        },
    )
    assert created.status_code == 201, created.text
    entry_id = created.json()["data"]["entry"]["id"]
    assert client.delete(f"/api/v1/trades/{trade['id']}").status_code == 200
    listed = client.get("/api/v1/journal").json()["data"]["entries"]
    row = next(r for r in listed if r["id"] == entry_id)
    assert row["trade_id"] is None
    assert row["trade"] is None
    # The entry itself survives the trade deletion.
    assert row["thesis"] == "Linked to the trade."
