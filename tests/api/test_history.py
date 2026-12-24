import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.dependencies import get_session
from app.core.security import issue_token
from app.db.attempts import AttemptRecord
from app.db.tasks import TaskRecord
from app.db.users import UserRecord
from app.main import create_app


def add_attempt(
    session: Session,
    *,
    user_id: int,
    task_id: str,
    action: str,
    verdict: str,
    previous_attempt_id: int | None = None,
    created_at: datetime | None = None,
) -> AttemptRecord:
    record = AttemptRecord(
        user_id=user_id,
        task_id=task_id,
        previous_attempt_id=previous_attempt_id,
        solution=f"Решение {uuid4().hex}",
        verdict=verdict,
        action=action,
        message="Проверено",
        first_error_step=None,
        suggested_skill_id=None,
        next_task_id=None,
        duration_ms=12.0,
        diagnosis_model="test",
        diagnosis_version="v1",
        prompt_version="test-v1",
        retrieval_model=None,
        retrieval_revision=None,
    )
    session.add(record)
    session.flush()
    if created_at is not None:
        record.created_at = created_at
        session.flush()
    return record


@pytest.fixture
def task_id(session: Session) -> str:
    key = uuid4().hex
    session.add(TaskRecord(task_id=key, title="Test", condition="x = 1"))
    session.flush()
    return key


@pytest.fixture
def user_id(session: Session) -> int:
    user = UserRecord(username=uuid4().hex, password_hash="test-only")
    session.add(user)
    session.flush()
    return user.id


@pytest.fixture
def client(
    session: Session, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    secret = secrets.token_hex(32)
    monkeypatch.setenv("JWT_SECRET", secret)
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    with TestClient(app) as client:
        client.headers["Authorization"] = f"Bearer {issue_token(user_id, secret, 5)}"
        yield client


@pytest.fixture
def second_user(session: Session) -> int:
    user = UserRecord(username=uuid4().hex, password_hash="test-only")
    session.add(user)
    session.flush()
    return user.id


@pytest.fixture
def other_client(
    session: Session, second_user: int, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    secret = secrets.token_hex(32)
    monkeypatch.setenv("JWT_SECRET", secret)
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    with TestClient(app) as client:
        client.headers["Authorization"] = (
            f"Bearer {issue_token(second_user, secret, 5)}"
        )
        yield client


def test_history_requires_jwt() -> None:
    with TestClient(create_app()) as client:
        for response in (client.get("/history"), client.delete("/history")):
            assert response.status_code == 401
            assert response.json()["code"] == "unauthorized"


def test_history_filters_order_pagination_and_after_hint(
    client: TestClient,
    session: Session,
    user_id: int,
    task_id: str,
) -> None:
    now = datetime.now(UTC).replace(microsecond=0)
    hint = add_attempt(
        session,
        user_id=user_id,
        task_id=task_id,
        action="hint",
        verdict="incorrect",
        created_at=now - timedelta(days=2),
    )
    clarification = add_attempt(
        session,
        user_id=user_id,
        task_id=task_id,
        action="clarify",
        verdict="uncertain",
        previous_attempt_id=hint.attempt_id,
        created_at=now - timedelta(days=1),
    )
    corrected = add_attempt(
        session,
        user_id=user_id,
        task_id=task_id,
        action="complete",
        verdict="correct",
        previous_attempt_id=clarification.attempt_id,
        created_at=now,
    )
    response = client.get(
        "/history", params={"date_from": (now - timedelta(days=1)).isoformat()}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert [item["result"]["attempt_id"] for item in body["items"]] == [
        corrected.attempt_id,
        clarification.attempt_id,
    ]
    assert [item["after_hint"] for item in body["items"]] == [True, True]

    response = client.get(
        "/history",
        params={"date_to": now.isoformat(), "verdict": "uncertain", "task_id": task_id},
    )
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert (
        response.json()["items"][0]["result"]["attempt_id"] == clarification.attempt_id
    )

    response = client.get("/history", params={"limit": 1})
    assert response.status_code == 200
    assert response.json()["total"] == 3
    assert [item["result"]["attempt_id"] for item in response.json()["items"]] == [
        corrected.attempt_id
    ]
    assert client.get("/history", params={"limit": 1, "offset": 3}).json() == {
        "items": [],
        "total": 3,
    }
    assert (
        client.get(
            "/history",
            params={"date_from": now.isoformat(), "date_to": now.isoformat()},
        ).status_code
        == 422
    )


def test_clear_history_deletes_owner_chain_only(
    client: TestClient,
    other_client: TestClient,
    session: Session,
    user_id: int,
    second_user: int,
    task_id: str,
) -> None:
    own_hint = add_attempt(
        session, user_id=user_id, task_id=task_id, action="hint", verdict="incorrect"
    )
    own_followup = add_attempt(
        session,
        user_id=user_id,
        task_id=task_id,
        action="complete",
        verdict="correct",
        previous_attempt_id=own_hint.attempt_id,
    )
    theirs = add_attempt(
        session,
        user_id=second_user,
        task_id=task_id,
        action="complete",
        verdict="correct",
    )

    own_ids = (own_hint.attempt_id, own_followup.attempt_id)
    response = client.delete("/history")
    assert response.status_code == 200
    assert response.json() == {"deleted": 2}
    assert session.get(AttemptRecord, own_ids[0]) is None
    assert session.get(AttemptRecord, own_ids[1]) is None
    assert session.get(AttemptRecord, theirs.attempt_id) is not None
    assert client.get("/history").json() == {"items": [], "total": 0}
    assert other_client.get("/history").json()["total"] == 1


def test_history_isolated_between_owners(
    client: TestClient,
    other_client: TestClient,
    session: Session,
    user_id: int,
    second_user: int,
    task_id: str,
) -> None:
    own = add_attempt(
        session, user_id=user_id, task_id=task_id, action="complete", verdict="correct"
    )
    theirs = add_attempt(
        session,
        user_id=second_user,
        task_id=task_id,
        action="hint",
        verdict="incorrect",
    )
    assert (
        client.get("/history").json()["items"][0]["result"]["attempt_id"]
        == own.attempt_id
    )
    assert (
        other_client.get("/history").json()["items"][0]["result"]["attempt_id"]
        == theirs.attempt_id
    )
