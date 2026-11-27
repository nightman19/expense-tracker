"""
Tests for API key authentication (app/auth.py).

This is a separate file from test_api.py because it needs the app imported
with API_KEY already set in the environment — auth.py reads that env var at
import time, so it must be set before `from app.main import app` runs, not
after. Mixing this into test_api.py's fixture (which relies on API_KEY being
UNSET for its own tests to work without headers) would make the two suites
fight over the same environment.
"""
import os

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def authed_client():
    db_path = "expenses_authtest.db"
    if os.path.exists(db_path):
        os.remove(db_path)

    os.environ["API_KEY"] = "test-secret-key"
    # database.py reads DATABASE_URL at import time too — point this test's
    # app at its own throwaway DB file so it doesn't collide with test_api.py
    os.environ["DATABASE_URL"] = f"sqlite:///./{db_path}"

    # Import fresh, after the env vars above are set, so auth.py and
    # database.py both pick them up.
    import importlib
    import app.auth
    import app.database
    import app.main
    importlib.reload(app.database)
    importlib.reload(app.auth)
    importlib.reload(app.main)

    with TestClient(app.main.app) as client:
        yield client

    del os.environ["API_KEY"]
    del os.environ["DATABASE_URL"]
    if os.path.exists(db_path):
        os.remove(db_path)


def test_request_without_key_is_rejected(authed_client):
    response = authed_client.get("/categories")
    assert response.status_code == 401


def test_request_with_wrong_key_is_rejected(authed_client):
    response = authed_client.get("/categories", headers={"X-API-Key": "wrong-key"})
    assert response.status_code == 401


def test_request_with_correct_key_succeeds(authed_client):
    response = authed_client.get("/categories", headers={"X-API-Key": "test-secret-key"})
    assert response.status_code == 200


def test_write_endpoints_also_require_key(authed_client):
    response = authed_client.post("/categories", json={"name": "Should be blocked"})
    assert response.status_code == 401


def test_root_route_is_exempt_from_auth(authed_client):
    """The root health-check route has no auth dependency attached —
    confirms that's a deliberate choice, not an oversight, and that it
    still works correctly (also confirms the earlier missing-@ bug is fixed:
    this would 404 if the route weren't properly registered)."""
    response = authed_client.get("/")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_overview_and_period_budget_routes_require_key(authed_client):
    """New routes must be attached to the auth dependency in main.py —
    the exact thing that was once defined but never wired up."""
    assert authed_client.get("/overview?period=day").status_code == 401
    assert authed_client.get("/period-budgets").status_code == 401
    assert authed_client.put("/period-budgets/day", json={"amount": 10}).status_code == 401
    assert authed_client.delete("/period-budgets/day").status_code == 401


def test_overview_works_with_correct_key(authed_client):
    headers = {"X-API-Key": "test-secret-key"}
    assert authed_client.put("/period-budgets/day", json={"amount": 10}, headers=headers).status_code == 200
    assert authed_client.get("/overview?period=day", headers=headers).status_code == 200