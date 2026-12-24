import secrets
from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.dependencies import get_session
from app.core.security import issue_token
from app.db.attempts import add_attempt
from app.db.tasks import TaskRecord
from app.db.users import UserRecord
from app.main import create_app
from app.schemas.api import ForwardRequest, ModelInfo


def new_user(session: Session) -> int:
    record = UserRecord(username=uuid4().hex, password_hash="test-only")
    session.add(record)
    session.flush()
    return record.id


def save_attempt(session: Session, user_id: int, duration_ms: float) -> None:
    add_attempt(
        session,
        user_id=user_id,
        request=ForwardRequest(task_id="stats-task", solution="x = 5"),
        verdict="correct",
        action="complete",
        message="Верно.",
        duration_ms=duration_ms,
        diagnosis=ModelInfo(name="test", version="1"),
        prompt_version="test",
    )


def test_stats_empty_single_interpolated_isolated_and_after_clear(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = secrets.token_hex(32)
    monkeypatch.setenv("JWT_SECRET", key)
    session.add(TaskRecord(task_id="stats-task", title="Test", condition="x = 5"))
    session.flush()
    owner_id, other_id = new_user(session), new_user(session)
    owner_token = issue_token(owner_id, key, 60)
    other_token = issue_token(other_id, key, 60)
    app = create_app()

    def use_test_session() -> Iterator[Session]:
        yield session

    app.dependency_overrides[get_session] = use_test_session
    headers = {"Authorization": f"Bearer {owner_token}"}
    other_headers = {"Authorization": f"Bearer {other_token}"}
    with TestClient(app) as client:
        empty = client.get("/stats", headers=headers)
        assert empty.status_code == 200
        assert empty.json() == {
            "count": 0,
            "mean_ms": None,
            "p50_ms": None,
            "p90_ms": None,
            "p95_ms": None,
            "p99_ms": None,
        }

        save_attempt(session, owner_id, 12)
        single = client.get("/stats", headers=headers)
        assert single.status_code == 200
        assert single.json() == {
            "count": 1,
            "mean_ms": 12,
            "p50_ms": 12,
            "p90_ms": 12,
            "p95_ms": 12,
            "p99_ms": 12,
        }

        for duration in (20, 30, 40):
            save_attempt(session, owner_id, duration)
        save_attempt(session, other_id, 1000)
        stats = client.get("/stats", headers=headers)
        assert stats.status_code == 200
        assert stats.json() == pytest.approx(
            {
                "count": 4,
                "mean_ms": 25.5,
                "p50_ms": 25,
                "p90_ms": 37,
                "p95_ms": 38.5,
                "p99_ms": 39.7,
            }
        )
        other_stats = client.get("/stats", headers=other_headers)
        assert other_stats.status_code == 200
        assert other_stats.json() == {
            "count": 1,
            "mean_ms": 1000,
            "p50_ms": 1000,
            "p90_ms": 1000,
            "p95_ms": 1000,
            "p99_ms": 1000,
        }

        cleared = client.delete("/history", headers=headers)
        assert cleared.status_code == 200
        assert cleared.json() == {"deleted": 4}
        after_clear = client.get("/stats", headers=headers)
        assert after_clear.status_code == 200
        assert after_clear.json()["count"] == 0
        assert all(
            after_clear.json()[field] is None
            for field in ("mean_ms", "p50_ms", "p90_ms", "p95_ms", "p99_ms")
        )
        assert client.get("/stats", headers=other_headers).json()["count"] == 1


def test_stats_requires_jwt() -> None:
    with TestClient(create_app()) as client:
        assert client.get("/stats").status_code == 401
