"""Admin console: user IP visibility, AI credit requests and account deletion."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import CreditRequest, UsageDaily, User

PASSWORD = "StrongPass12345!"


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@desk.test"


def _staff_and_trader(client: TestClient) -> dict:
    staff_email = _email("staff")
    client.post("/api/v1/auth/register", json={"email": staff_email, "name": "Staff", "password": PASSWORD})
    db = SessionLocal()
    try:
        staff = db.scalar(select(User).where(User.email == staff_email))
        staff.is_admin = True
        db.commit()
    finally:
        db.close()

    trader_email = _email("trader")
    trader = client.post(
        "/api/v1/auth/register",
        json={"email": trader_email, "name": "Trader", "password": PASSWORD},
    ).json()["data"]["user"]
    # Registering signs this client in as the trader — sign back in as staff.
    client.post("/api/v1/auth/login", json={"email": staff_email, "password": PASSWORD})
    return {"staff_email": staff_email, "trader_email": trader_email, "trader": trader}


def test_ip_address_is_recorded_and_visible_to_staff(client: TestClient):
    ctx = _staff_and_trader(client)
    listed = client.get("/api/v1/admin/users", params={"q": ctx["trader_email"]}).json()["data"]["users"]
    assert len(listed) == 1
    row = listed[0]
    assert row["signup_ip"]
    assert row["last_ip"]
    assert isinstance(row["last_seen_at"], int) and row["last_seen_at"] > 0
    detail = client.get(f"/api/v1/admin/users/{ctx['trader']['id']}").json()["data"]["user"]
    assert detail["last_ip"] == row["last_ip"]
    assert detail["signup_ip"] == row["signup_ip"]


def test_credit_request_flow_approve_and_bonus_usage(client: TestClient):
    ctx = _staff_and_trader(client)
    trader_id = ctx["trader"]["id"]

    # The trader signs in on a second client and submits a request.
    trader_client = TestClient(app)
    login = trader_client.post("/api/v1/auth/login", json={"email": ctx["trader_email"], "password": PASSWORD})
    assert login.status_code == 200
    empty = trader_client.get("/api/v1/account/credit-requests").json()["data"]
    assert empty["requests"] == [] and empty["pending"] is None

    created = trader_client.post(
        "/api/v1/account/credit-requests",
        json={"amount": 60, "reason": "Running a six-agent scan on gold before the open."},
    )
    assert created.status_code == 201, created.text
    request = created.json()["data"]["request"]
    assert request["status"] == "pending" and request["amount"] == 60
    duplicate = trader_client.post(
        "/api/v1/account/credit-requests", json={"amount": 100, "reason": "One more please for backtests."}
    )
    assert duplicate.status_code == 409

    queue = client.get("/api/v1/admin/credit-requests", params={"status": "pending"}).json()["data"]
    found = next(row for row in queue["requests"] if row["id"] == request["id"])
    assert found["user"]["id"] == trader_id
    assert found["user"]["last_ip"]
    assert found["amount"] == 60 and found["reason"].startswith("Running")
    assert queue["pending_total"] >= 1

    overview = client.get("/api/v1/admin/overview").json()["data"]
    assert overview["pending_credit_requests"] >= 1
    assert overview["credit_requests_today"] >= 1

    approved = client.post(
        f"/api/v1/admin/credit-requests/{request['id']}/decide",
        json={"status": "approved", "amount": 75, "note": "Approved for the open"},
    )
    assert approved.status_code == 200, approved.text
    decided = approved.json()["data"]["request"]
    assert decided["status"] == "approved" and decided["granted_amount"] == 75
    assert approved.json()["data"]["usage"]["credits"]["bonus"] == 75
    assert approved.json()["data"]["usage"]["credits"]["limit"] == 25 + 75

    again = client.post(
        f"/api/v1/admin/credit-requests/{request['id']}/decide", json={"status": "denied"}
    )
    assert again.status_code == 409

    mine = trader_client.get("/api/v1/account/credit-requests").json()["data"]
    assert mine["pending"] is None
    assert mine["requests"][0]["status"] == "approved"
    assert mine["usage"]["credits"]["limit"] == 25 + 75

    db = SessionLocal()
    try:
        row = db.get(UsageDaily, {"user_id": trader_id, "day": mine["usage"]["day"]})
        assert row is not None and row.credits_bonus == 75
    finally:
        db.close()


def test_credit_request_can_be_denied(client: TestClient):
    ctx = _staff_and_trader(client)
    trader_client = TestClient(app)
    trader_client.post("/api/v1/auth/login", json={"email": ctx["trader_email"], "password": PASSWORD})
    request = trader_client.post(
        "/api/v1/account/credit-requests", json={"amount": 40, "reason": "Testing the request queue."}
    ).json()["data"]["request"]
    denied = client.post(
        f"/api/v1/admin/credit-requests/{request['id']}/decide",
        json={"status": "denied", "note": "Wait for the daily reset"},
    )
    assert denied.status_code == 200, denied.text
    data = denied.json()["data"]
    assert data["request"]["status"] == "denied"
    assert data["request"]["admin_note"] == "Wait for the daily reset"
    assert data["usage"]["credits"]["bonus"] == 0


def test_admin_can_delete_a_user_and_sessions_are_revoked(client: TestClient):
    ctx = _staff_and_trader(client)
    trader_id = ctx["trader"]["id"]
    trader_client = TestClient(app)
    assert trader_client.post("/api/v1/auth/login", json={"email": ctx["trader_email"], "password": PASSWORD}).status_code == 200
    # Leave a pending credit request on the account being deleted.
    req = trader_client.post(
        "/api/v1/account/credit-requests", json={"amount": 30, "reason": "Pending when deleted."}
    ).json()["data"]["request"]

    deleted = client.delete(f"/api/v1/admin/users/{trader_id}")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"]["deleted"] is True

    # The deleted account's session no longer works and the login is refused.
    assert trader_client.get("/api/v1/me").status_code == 401
    assert trader_client.post("/api/v1/auth/login", json={"email": ctx["trader_email"], "password": PASSWORD}).status_code == 401
    # It disappears from the active trader book.
    listed = client.get("/api/v1/admin/users", params={"q": ctx["trader_email"]}).json()["data"]
    assert listed["total"] == 0
    db = SessionLocal()
    try:
        pending = db.get(CreditRequest, req["id"])
        assert pending is not None and pending.status == "denied"
        assert pending.admin_note == "Account deleted"
    finally:
        db.close()

    # Staff cannot delete themselves.
    me = client.get("/api/v1/me").json()["data"]["user"]
    assert client.delete(f"/api/v1/admin/users/{me['id']}").status_code == 409
