"""Staff-granted plan expiries.

An admin can grant a paid plan that ends on a date. From that moment the quota
layer reads the account as Free — instantly, via the single ``limits_for`` funnel —
and the hourly sweep performs the visible downgrade. These tests hold both halves
and the admin surface that drives them.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import PLAN_LIMITS
from app.core.db import SessionLocal
from app.main import app
from app.models import User
from app.services.plan_expiry import sweep_expired


@pytest.fixture()
def admin_client(client: TestClient) -> dict:
    """A signed-in staff account plus a fresh trader to act on."""
    email = f"admin-{uuid.uuid4().hex[:8]}@desk.test"
    client.post("/api/v1/auth/register", json={"email": email, "name": "Staff", "password": "test-pass-1234"})
    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == email))
        user.is_admin = True
        db.commit()
    finally:
        db.close()

    trader_email = f"trader-{uuid.uuid4().hex[:8]}@desk.test"
    trader = client.post(
        "/api/v1/auth/register",
        json={"email": trader_email, "name": "Trader", "password": "test-pass-1234"},
    ).json()["data"]["user"]
    # Registering signs the client in as the trader — log back in as staff.
    client.post("/api/v1/auth/login", json={"email": email, "password": "test-pass-1234"})
    return {
        "user": trader,
        "email": trader_email,
        "password": "test-pass-1234",
    }


def test_patch_sets_an_expiry_duration(client, admin_client):
    response = client.patch(f"/api/v1/admin/users/{admin_client['user']['id']}", json={"plan": "pro", "plan_expires_days": 30})
    assert response.status_code == 200, response.text
    row = response.json()["data"]["user"]
    assert row["plan"] == "pro"
    assert row["plan_expires_at"] is not None
    assert row["plan_expired"] is False


def test_patch_explicit_date_and_clear(client, admin_client):
    user_id = admin_client["user"]["id"]
    assert client.patch(f"/api/v1/admin/users/{user_id}", json={"plan": "plus", "plan_expires_at": 9999999999999}).status_code == 200
    row = client.get("/api/v1/admin/users", params={"q": admin_client["user"]["email"]}).json()["data"]["users"][0]
    assert row["plan_expires_at"] == 9999999999999

    # absent = untouched
    client.patch(f"/api/v1/admin/users/{user_id}", json={"is_admin": False})
    row = client.get("/api/v1/admin/users", params={"q": admin_client["user"]["email"]}).json()["data"]["users"][0]
    assert row["plan_expires_at"] == 9999999999999

    # explicit null = no expiry
    client.patch(f"/api/v1/admin/users/{user_id}", json={"plan_expires_at": None})
    row = client.get("/api/v1/admin/users", params={"q": admin_client["user"]["email"]}).json()["data"]["users"][0]
    assert row["plan_expires_at"] is None


def test_expiry_refused_on_a_free_plan(client, admin_client):
    response = client.patch(f"/api/v1/admin/users/{admin_client['user']['id']}", json={"plan_expires_days": 14})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_request"


def test_an_expired_plan_reads_as_free_in_the_quota_layer(client, admin_client):

    from app.core.db import SessionLocal
    from app.models import User

    user_id = admin_client["user"]["id"]
    patched = client.patch(f"/api/v1/admin/users/{user_id}", json={"plan": "pro", "plan_expires_days": 30})
    assert patched.status_code == 200, patched.text
    db = SessionLocal()
    try:
        user = db.get(User, user_id)
        user.plan_expires_at = 1  # the distant past
        db.commit()
    finally:
        db.close()

    # The quota layer reads the account as Free the instant the date passes: the
    # trader's own /me still labels the account "pro" (the sweep owns the visible
    # downgrade) but every limit is already the Free one.
    from fastapi.testclient import TestClient as _TC

    trader_client = _TC(app)
    trader_client.post(
        "/api/v1/auth/login",
        json={"email": admin_client["email"], "password": admin_client["password"]},
    )
    me = trader_client.get("/api/v1/me").json()["data"]
    assert me["user"]["plan"] == "pro"  # the label stays until the sweep
    assert me["usage"]["signals"]["limit"] == PLAN_LIMITS["free"].signals_per_day
    assert me["usage"]["analyzer"]["limit"] == PLAN_LIMITS["free"].analyzer_per_day

    # the sweep performs the visible downgrade
    db = SessionLocal()
    try:
        assert sweep_expired(db) >= 1
    finally:
        db.close()
    me = trader_client.get("/api/v1/me").json()["data"]
    assert me["user"]["plan"] == "free"
    assert me["user"]["plan_expires_at"] is None


def test_overview_reports_expiring_soon_and_new_traders(client, admin_client):
    data = client.get("/api/v1/admin/overview").json()["data"]
    assert {"new_traders_7d", "expiring_soon_7d", "active_today"} <= set(data)
    assert data["new_traders_7d"] >= 1  # this test's account was created just now


def test_users_csv_export(client, admin_client):
    response = client.get("/api/v1/admin/users/export")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    body = response.text
    assert body.startswith("email,name,plan,plan_expires_at,is_admin,created_at,email_verified")
    assert admin_client["user"]["email"] in body
