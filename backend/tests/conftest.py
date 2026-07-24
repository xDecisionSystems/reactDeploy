from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_ROOT = Path("/tmp/reactdeploy-pytest")
os.environ["REACTDEPLOY_DATABASE_URL"] = f"sqlite:///{TEST_ROOT / 'test.sqlite3'}"
os.environ["REACTDEPLOY_DATA_DIR"] = str(TEST_ROOT / "data")
os.environ["REACTDEPLOY_FRONTEND_DIR"] = str(TEST_ROOT / "frontend")
os.environ["REACTDEPLOY_EXTERNAL_URL"] = ""
os.environ["REACTDEPLOY_SECRET_KEY"] = "test-secret-key-that-is-long-enough-for-tests"
os.environ["REACTDEPLOY_COOKIE_SECURE"] = "false"

from reactdeploy.config import get_settings  # noqa: E402
from reactdeploy.database import SessionLocal, create_database, engine  # noqa: E402
from reactdeploy.main import create_app  # noqa: E402
from reactdeploy.models import User  # noqa: E402
from reactdeploy.security import hash_password  # noqa: E402


@pytest.fixture
def client() -> TestClient:
    engine.dispose()
    shutil.rmtree(TEST_ROOT, ignore_errors=True)
    settings = get_settings()
    settings.ensure_directories()
    create_database()
    with SessionLocal() as db:
        db.add(
            User(
                username="admin",
                password_hash=hash_password("correct-horse-battery-staple"),
                role="administrator",
            )
        )
        db.commit()
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def authenticated(client: TestClient) -> tuple[TestClient, dict[str, str]]:
    response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "correct-horse-battery-staple"},
    )
    assert response.status_code == 200
    return client, {"X-CSRF-Token": response.json()["csrf_token"]}
