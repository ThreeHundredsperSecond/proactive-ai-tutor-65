import os
import secrets
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, insert

from app.db.tasks import TaskRecord
from app.db.users import UserRecord
from app.main import create_app


def test_tasks_require_jwt() -> None:
    with TestClient(create_app()) as client:
        paths = client.get("/openapi.json").json()["paths"]
        for path in ("/tasks", "/tasks/{id}"):
            assert paths[path]["get"]["security"]
            response = client.get(path.replace("{id}", "demo-01"))
            assert response.status_code == 401
            assert response.json()["code"] == "unauthorized"


def test_postgres_tasks(monkeypatch: pytest.MonkeyPatch) -> None:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Нужна отдельная PostgreSQL с миграциями в TEST_DATABASE_URL")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("JWT_SECRET", secrets.token_hex(32))
    app = create_app()
    task = {
        "task_id": uuid4().hex,
        "title": "Линейное уравнение",
        "condition": "Решите уравнение 3x + 7 = 22.",
    }
    credentials = {"username": uuid4().hex, "password": secrets.token_hex(16)}
    with TestClient(app) as client:
        assert client.post("/auth/register", json=credentials).status_code == 201
        try:
            login = client.post("/auth/token", json=credentials)
            client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"
            before = client.get("/tasks")
            assert before.status_code == 200
            assert client.get("/health").json()["catalog"] == bool(before.json())
            path = f"/tasks/{task['task_id']}"
            missing = client.get(path)
            assert missing.status_code == 404
            assert missing.json()["code"] == "task_not_found"

            with app.state.engine.begin() as conn:
                conn.execute(insert(TaskRecord), task)
            assert client.get("/health").json()["catalog"] is True
            assert task in client.get("/tasks").json()
            response = client.get(path)
            assert response.status_code == 200
            assert response.json() == task
        finally:
            with app.state.engine.begin() as conn:
                conn.execute(
                    delete(TaskRecord).where(TaskRecord.task_id == task["task_id"])
                )
                conn.execute(
                    delete(UserRecord).where(
                        UserRecord.username == credentials["username"]
                    )
                )
