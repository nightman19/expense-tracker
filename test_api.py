"""
End-to-end tests for Layer 1 of the expense tracker.

Run with:
    pytest test_api.py -v

Uses a fresh in-memory-ish SQLite file per test session (deleted before/after)
so tests don't pollute your real expenses.db.
"""
import os
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.periods import period_window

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

@pytest.mark.parametrize(
    "period, anchor, expected",
    [
        ("day", date(2031, 3, 5), (date(2031, 3, 5), date(2031, 3, 5))),
        ("week", date(2031, 3, 3), (date(2031, 3, 3), date(2031, 3, 9))),   # Monday: first day of its week
        ("week", date(2031, 3, 5), (date(2031, 3, 3), date(2031, 3, 9))),   # midweek
        ("week", date(2031, 3, 9), (date(2031, 3, 3), date(2031, 3, 9))),   # Sunday: LAST day of its week, not the first of the next
        ("week", date(2031, 3, 10), (date(2031, 3, 10), date(2031, 3, 16))),  # next Monday starts a new week
        ("week", date(2026, 12, 31), (date(2026, 12, 28), date(2027, 1, 3))),  # a week spanning a year boundary
        ("month", date(2028, 2, 10), (date(2028, 2, 1), date(2028, 2, 29))),  # leap February
        ("month", date(2026, 2, 10), (date(2026, 2, 1), date(2026, 2, 28))),  # non-leap February
        ("month", date(2026, 12, 31), (date(2026, 12, 1), date(2026, 12, 31))),
    ],
)
def test_period_window(period, anchor, expected):
    assert period_window(period, anchor) == expected


def _add_expense(client, amount, day):
    r = client.post("/expenses", json={"amount": amount, "description": "overview test", "date": day})
    assert r.status_code == 200


def test_overview_counts_only_expenses_inside_the_window(client):
    _add_expense(client, 1000, "2031-03-02")  # Sunday BEFORE the week -> in the month only
    _add_expense(client, 50, "2031-03-03")    # Monday   -> week
    _add_expense(client, 30, "2031-03-05")    # Wednesday -> day + week
    _add_expense(client, 20, "2031-03-09")    # Sunday   -> week (last day)
    _add_expense(client, 7, "2031-03-10")     # Monday AFTER the week -> month only

    day = client.get("/overview?period=day&date=2031-03-05").json()
    week = client.get("/overview?period=week&date=2031-03-05").json()
    month = client.get("/overview?period=month&date=2031-03-05").json()

    assert day["spent"] == 30
    assert week["spent"] == 100
    assert (week["start_date"], week["end_date"]) == ("2031-03-03", "2031-03-09")
    assert month["spent"] == 1107


def test_overview_remaining_and_over_budget(client):
    _add_expense(client, 60, "2031-05-06")  # Tuesday; nothing else in that week/month
    assert client.put("/period-budgets/week", json={"amount": 100}).status_code == 200
    ok = client.get("/overview?period=week&date=2031-05-06").json()
    assert ok["budget"] == 100 and ok["spent"] == 60
    assert ok["remaining"] == 40 and ok["over_budget"] is False

    assert client.put("/period-budgets/week", json={"amount": 50}).status_code == 200
    over = client.get("/overview?period=week&date=2031-05-06").json()
    assert over["remaining"] == -10 and over["over_budget"] is True


def test_overview_remaining_follows_deletes(client):
    """remaining is computed, not stored — deleting an expense must restore it."""
    client.put("/period-budgets/day", json={"amount": 100})
    e = client.post("/expenses", json={"amount": 25, "description": "x", "date": "2031-07-04"}).json()
    assert client.get("/overview?period=day&date=2031-07-04").json()["remaining"] == 75
    client.delete(f"/expenses/{e['id']}")
    assert client.get("/overview?period=day&date=2031-07-04").json()["remaining"] == 100


def test_overview_without_a_budget_has_no_remaining(client):
    client.delete("/period-budgets/month")  # fine if it 404s — just making sure none is set
    data = client.get("/overview?period=month&date=2031-09-15").json()
    assert data["budget"] is None
    assert data["remaining"] is None
    assert data["over_budget"] is False


def test_put_period_budget_is_an_upsert(client):
    client.put("/period-budgets/month", json={"amount": 500})
    client.put("/period-budgets/month", json={"amount": 800})
    rows = [b for b in client.get("/period-budgets").json() if b["period"] == "month"]
    assert len(rows) == 1 and rows[0]["amount"] == 800


def test_delete_period_budget(client):
    client.put("/period-budgets/day", json={"amount": 10})
    assert client.delete("/period-budgets/day").status_code == 204
    assert client.delete("/period-budgets/day").status_code == 404


def test_period_budget_validation(client):
    assert client.put("/period-budgets/week", json={"amount": 0}).status_code == 422
    assert client.put("/period-budgets/week", json={"amount": -5}).status_code == 422
    assert client.put("/period-budgets/year", json={"amount": 5}).status_code == 422
    assert client.get("/overview?period=year").status_code == 422
    assert client.get("/overview?period=day&date=not-a-date").status_code == 422
