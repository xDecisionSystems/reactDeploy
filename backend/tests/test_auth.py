from __future__ import annotations

from fastapi.testclient import TestClient


def test_management_api_requires_login(client: TestClient) -> None:
    response = client.get("/api/projects")
    assert response.status_code == 401


def test_login_session_and_csrf(client: TestClient) -> None:
    bad = client.post("/api/auth/login", json={"username": "admin", "password": "incorrect"})
    assert bad.status_code == 401

    login = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "correct-horse-battery-staple"},
    )
    assert login.status_code == 200
    csrf = login.json()["csrf_token"]
    assert login.json()["user"]["role"] == "administrator"
    assert client.get("/api/auth/session").status_code == 200

    without_csrf = client.post("/api/projects/not-real/stop")
    assert without_csrf.status_code == 403
    logout = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    assert logout.status_code == 204
    assert client.get("/api/auth/session").status_code == 401
