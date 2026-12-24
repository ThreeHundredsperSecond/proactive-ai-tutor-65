import os
import secrets
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.seed_demo import seed_demo
from app.db.tasks import (
    TaskRecord,
    TaskReferenceUnavailable,
    get_task,
    get_task_reference,
    save_task_reference,
)
from app.db.users import UserRecord
from app.diagnosis import TaskReference
from app.diagnosis.stand.catalog import CATALOG
from app.main import create_app


def test_tasks_require_jwt() -> None:
    with TestClient(create_app()) as client:
        paths = client.get("/openapi.json").json()["paths"]
        for path in ("/tasks", "/tasks/{id}"):
            assert paths[path]["get"]["security"]
            response = client.get(path.replace("{id}", "demo-01"))
            assert response.status_code == 401
            assert response.json()["code"] == "unauthorized"


@pytest.mark.parametrize("numeric_answer", [None, Decimal("3.75")])
def test_postgres_tasks(
    monkeypatch: pytest.MonkeyPatch, numeric_answer: Decimal | None
) -> None:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Нужна отдельная PostgreSQL с миграциями в TEST_DATABASE_URL")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("JWT_SECRET", secrets.token_hex(32))
    app = create_app()
    task = {
        "task_id": uuid4().hex,
        "title": "Линейное уравнение",
        "condition": "Решите уравнение 4x + 7 = 22.",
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
                values = (
                    task
                    if numeric_answer is None
                    else task
                    | {
                        "numeric_answer": numeric_answer,
                        "reference_steps": [
                            {"id": "s1", "result": "4x = 15", "hint": "Вычти 7."},
                            {"id": "s2", "result": "x = 3,75", "hint": "Раздели на 4."},
                        ],
                    }
                )
                conn.execute(insert(TaskRecord), values)
                stored = conn.execute(
                    select(TaskRecord.numeric_answer).where(
                        TaskRecord.task_id == task["task_id"]
                    )
                ).scalar_one()
                assert stored == numeric_answer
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


def test_seed_demo_preserves_existing_tasks(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = uuid4().hex
    title, demo = CATALOG["demo-01"]
    reference = demo.model_copy(update={"task_id": key})
    monkeypatch.setattr("app.db.seed_demo.CATALOG", {key: (title, reference)})
    assert seed_demo(session) == 1
    session.commit()
    assert get_task_reference(session, key) == reference

    record = session.get(TaskRecord, key)
    assert record is not None
    record.title = "Обновлённое задание"
    record.numeric_answer = None
    session.commit()
    assert seed_demo(session) == 0
    session.refresh(record)
    assert record.title == "Обновлённое задание"
    assert record.numeric_answer is None


@pytest.mark.parametrize("demo_id", list(CATALOG))
def test_reference_round_trip(session: Session, demo_id: str) -> None:
    title, demo = CATALOG[demo_id]
    task_id = uuid4().hex
    reference = demo.model_copy(update={"task_id": task_id})
    assert get_task_reference(session, task_id) is None
    with pytest.raises(LookupError):
        save_task_reference(session, reference)

    session.add(TaskRecord(task_id=task_id, title=title, condition=demo.condition))
    session.flush()
    with pytest.raises(TaskReferenceUnavailable):
        get_task_reference(session, task_id)
    with pytest.raises(ValueError, match="Условие"):
        save_task_reference(
            session, reference.model_copy(update={"condition": "Другая задача"})
        )

    save_task_reference(session, reference)
    session.commit()
    session.expunge_all()
    assert get_task_reference(session, task_id) == reference
    row = session.get(TaskRecord, task_id)
    assert row is not None
    assert row.reference_steps == [
        step.model_dump(exclude_none=True) for step in reference.steps
    ]
    assert row.numeric_answer == reference.numeric_answer


def test_reference_preserves_existing_answer(session: Session) -> None:
    task_id = uuid4().hex
    title, demo = CATALOG["demo-01"]
    session.add(
        TaskRecord(
            task_id=task_id,
            title=title,
            condition=demo.condition,
            numeric_answer=demo.numeric_answer,
        )
    )
    session.flush()
    steps_only = TaskReference(
        task_id=task_id, condition=demo.condition, steps=demo.steps
    )
    save_task_reference(session, steps_only)
    stored = get_task_reference(session, task_id)
    assert stored is not None and stored.numeric_answer == demo.numeric_answer


@pytest.mark.parametrize("invalid", [{}, [], "steps"])
def test_reference_requires_nonempty_array(session: Session, invalid: object) -> None:
    with pytest.raises(IntegrityError):
        session.execute(
            insert(TaskRecord).values(
                task_id=uuid4().hex,
                title="Задача",
                condition="x = 2",
                reference_steps=invalid,
            )
        )


@pytest.mark.parametrize(
    "steps",
    [
        [{"id": "s1", "result": "x = 2"}],
        [{"id": "s1", "result": "x = 2", "hint": "Проверь знак."}] * 2,
    ],
)
def test_invalid_steps_are_not_used_for_diagnosis(
    session: Session, steps: list[dict[str, str]]
) -> None:
    task_id = uuid4().hex
    session.add(
        TaskRecord(
            task_id=task_id, title="Задача", condition="x = 2", reference_steps=steps
        )
    )
    session.flush()
    assert get_task(session, task_id) is not None
    with pytest.raises(TaskReferenceUnavailable):
        get_task_reference(session, task_id)
