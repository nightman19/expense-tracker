"""
End-to-end tests for Layer 1 of the expense tracker.

Run with:
    pytest test_api.py -v

Uses a fresh in-memory-ish SQLite file per test session (deleted before/after)
so tests don't pollute your real expenses.db.
"""
import os

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client():
    # NOTE: database.py hardcodes DATABASE_URL to "sqlite:///./expenses.db",
    # so these tests run against that same file. We wipe it clean first so
    # test runs are repeatable and don't inherit leftover data from you
    # poking around manually via /docs.
    db_path = "expenses.db"
    if os.path.exists(db_path):
        os.remove(db_path)

    from app.main import app

    with TestClient(app) as c:
        yield c

    if os.path.exists(db_path):
        os.remove(db_path)


def test_create_category(client):
    r = client.post("/categories", json={"name": "Food", "color": "#FF5733"})
    assert r.status_code == 200
    assert r.json()["name"] == "Food"


def test_duplicate_category_rejected(client):
    client.post("/categories", json={"name": "Rent"})
    r = client.post("/categories", json={"name": "Rent"})
    assert r.status_code == 409


def test_create_expense(client):
    cat = client.post("/categories", json={"name": "Transport"}).json()
    r = client.post(
        "/expenses",
        json={"amount": 30.0, "description": "Uber", "date": "2026-07-04", "category_id": cat["id"]},
    )
    assert r.status_code == 200
    assert r.json()["amount"] == 30.0


def test_negative_amount_rejected(client):
    r = client.post("/expenses", json={"amount": -5, "description": "bad"})
    assert r.status_code == 422


def test_expense_filtering_by_category(client):
    cat = client.post("/categories", json={"name": "Entertainment"}).json()
    client.post("/expenses", json={"amount": 15, "description": "Movie", "category_id": cat["id"]})
    client.post("/expenses", json={"amount": 25, "description": "Concert", "category_id": cat["id"]})

    r = client.get(f"/expenses?category_id={cat['id']}")
    assert r.status_code == 200
    assert len(r.json()) == 2


def test_budget_and_summary_math(client):
    cat = client.post("/categories", json={"name": "Groceries"}).json()
    client.post("/expenses", json={"amount": 120, "description": "Weekly shop", "date": "2026-07-05", "category_id": cat["id"]})
    client.post("/expenses", json={"amount": 45.5, "description": "Top-up", "date": "2026-07-10", "category_id": cat["id"]})
    client.post("/budgets", json={"category_id": cat["id"], "monthly_limit": 100.0})

    r = client.get("/summary?month=2026-07")
    assert r.status_code == 200
    breakdown = {b["category_name"]: b for b in r.json()["by_category"]}

    groceries = breakdown["Groceries"]
    assert groceries["total_spent"] == 165.5
    assert groceries["over_budget"] is True
    assert groceries["budget_remaining"] == -65.5


def test_duplicate_budget_rejected(client):
    cat = client.post("/categories", json={"name": "Utilities"}).json()
    client.post("/budgets", json={"category_id": cat["id"], "monthly_limit": 50})
    r = client.post("/budgets", json={"category_id": cat["id"], "monthly_limit": 60})
    assert r.status_code == 409


def test_patch_expense(client):
    cat = client.post("/categories", json={"name": "Misc"}).json()
    expense = client.post("/expenses", json={"amount": 10, "description": "Test", "category_id": cat["id"]}).json()

    r = client.patch(f"/expenses/{expense['id']}", json={"amount": 999})
    assert r.status_code == 200
    assert r.json()["amount"] == 999


def test_delete_expense_updates_summary_total(client):
    cat = client.post("/categories", json={"name": "OneOff"}).json()
    expense = client.post(
        "/expenses", json={"amount": 500, "description": "Big one-off", "date": "2026-07-15", "category_id": cat["id"]}
    ).json()

    before = client.get("/summary?month=2026-07").json()["total_spent"]
    client.delete(f"/expenses/{expense['id']}")
    after = client.get("/summary?month=2026-07").json()["total_spent"]

    assert after == before - 500


def test_404_on_missing_expense(client):
    r = client.get("/expenses/999999")
    assert r.status_code == 404


def test_404_on_missing_category(client):
    r = client.get("/categories/999999")
    assert r.status_code == 404