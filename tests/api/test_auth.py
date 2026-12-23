import os
import secrets
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.security import issue_token
from app.db.users import UserRecord
from app.main import create_app


def test_missing_configuration() -> None:
    with TestClient(create_app()) as client:
        body = {"username": "student", "password": "test-only"}
        response = client.post("/auth/register", json=body)
        assert response.status_code == 503
        assert response.json()["code"] == "storage_unavailable"
        response = client.post("/auth/token", json=body)
        assert response.status_code == 503
        assert response.json()["code"] == "auth_unavailable"


def test_invalid_credentials_do_not_echo_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Валидация тела проходит до первого SQL-запроса.
    monkeypatch.setenv("DATABASE_URL", "postgresql://127.0.0.1:1/test")
    with TestClient(create_app()) as client:
        response = client.post("/auth/register", json={"password": "private-value"})
        assert response.status_code == 422
        assert response.json()["code"] == "validation_error"
        assert "private-value" not in response.text


def test_bearer_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    key = secrets.token_hex(32)
    monkeypatch.setenv("JWT_SECRET", key)
    with TestClient(create_app()) as client:
        paths = client.get("/openapi.json").json()["paths"]
        assert paths["/auth/me"]["get"]["security"]
        assert "security" not in paths["/auth/token"]["post"]
        assert client.get("/auth/me").status_code == 401
        for token in (
            issue_token(1, key, -1),
            issue_token(1, secrets.token_hex(32), 5),
        ):
            response = client.get(
                "/auth/me", headers={"Authorization": f"Bearer {token}"}
            )
            assert response.status_code == 401
            assert response.headers["WWW-Authenticate"] == "Bearer"


def test_postgres_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Нужна отдельная PostgreSQL с миграциями в TEST_DATABASE_URL")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("JWT_SECRET", secrets.token_hex(32))
    app = create_app()
    accounts = []
    with TestClient(app) as client:
        assert client.get("/health").json()["database"] is True
        for _ in range(2):
            body = {"username": uuid4().hex, "password": secrets.token_hex(16)}
            response = client.post("/auth/register", json=body)
            assert response.status_code == 201
            user = response.json()
            assert user == {"user_id": user["user_id"], "username": body["username"]}
            with app.state.engine.connect() as conn:
                stored = conn.scalar(
                    select(UserRecord.password_hash).where(
                        UserRecord.id == user["user_id"]
                    )
                )
                assert stored.startswith("$argon2")
            token = client.post("/auth/token", json=body)
            assert token.status_code == 200
            accounts.append((user, token.json()["access_token"]))

        assert accounts[0][1] != accounts[1][1]
        assert client.post("/auth/register", json=body).status_code == 409
        wrong_password = body | {"password": "incorrect"}
        assert client.post("/auth/token", json=wrong_password).status_code == 401

    with TestClient(create_app()) as client:
        for user, access_token in accounts:
            response = client.get(
                "/auth/me", headers={"Authorization": f"Bearer {access_token}"}
            )
            assert response.status_code == 200
            assert response.json() == user
