import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.attempts import (
    AttemptLinkError,
    AttemptRecord,
    add_attempt,
    get_attempt,
    get_previous_attempt,
)
from app.db.session import database_engine
from app.db.tasks import TaskRecord
from app.db.users import UserRecord
from app.schemas.api import Attempt, ForwardRequest, ModelInfo

QWEN = ModelInfo(name="Qwen", version="v1")
E5 = ModelInfo(name="E5", version="rev1")


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Нужна отдельная PostgreSQL с миграциями в TEST_DATABASE_URL")
    monkeypatch.setenv("DATABASE_URL", url)
    engine = database_engine(Settings())
    try:
        # Внешняя транзакция изолирует данные даже при session.commit() в тесте.
        with engine.connect() as connection:
            transaction = connection.begin()
            with Session(connection, join_transaction_mode="create_savepoint") as db:
                yield db
            transaction.rollback()
    finally:
        engine.dispose()


def new_user(session: Session) -> int:
    user = UserRecord(username=uuid4().hex, password_hash="test-only")
    session.add(user)
    session.flush()
    return user.id


def new_task(session: Session) -> str:
    task_id = uuid4().hex
    session.add(TaskRecord(task_id=task_id, title="Уравнение", condition="3x + 7 = 22"))
    session.flush()
    return task_id


def hint(session: Session, user_id: int, task_id: str) -> Attempt:
    return add_attempt(
        session,
        user_id=user_id,
        request=ForwardRequest(task_id=task_id, solution="1. 3x = 22 + 7"),
        verdict="incorrect",
        action="hint",
        first_error_step=1,
        suggested_skill_id="linear_equation",
        message="Проверь знак.",
        duration_ms=10.5,
        diagnosis=QWEN,
        prompt_version="p1",
    )


def test_chain_and_isolation(session: Session) -> None:
    owner, other = new_user(session), new_user(session)
    task, next_task = new_task(session), new_task(session)
    first = hint(session, owner, task)
    assert not first.after_hint
    assert first.created_at.tzinfo is not None
    assert first.duration_ms == 10.5
    second = add_attempt(
        session,
        user_id=owner,
        request=ForwardRequest(
            task_id=task,
            solution="Вычитаю 7.",
            previous_attempt_id=first.result.attempt_id,
        ),
        verdict="uncertain",
        action="clarify",
        message="Что получилось?",
        duration_ms=15,
        diagnosis=QWEN,
        prompt_version="p1",
    )
    assert second.after_hint
    assert second.result.suggested_skill_id is None
    retry = ForwardRequest(
        task_id=task,
        solution="3x = 15, x = 5.",
        previous_attempt_id=second.result.attempt_id,
    )
    previous = get_previous_attempt(session, user_id=owner, request=retry)
    assert previous is not None and previous.attempt_id == second.result.attempt_id
    assert first.result.suggested_skill_id == "linear_equation"
    third = add_attempt(
        session,
        user_id=owner,
        request=retry,
        verdict="correct",
        action="practice",
        next_task_id=next_task,
        message="Верно. Попробуй следующую задачу.",
        duration_ms=25,
        diagnosis=QWEN,
        prompt_version="p2",
        retrieval=E5,
    )
    assert third.after_hint and third.result.suggested_skill_id is None
    independent = hint(session, other, task)
    session.commit()
    session.expunge_all()

    for saved in (first, second, third):
        attempt_id = saved.result.attempt_id
        assert get_attempt(session, user_id=owner, attempt_id=attempt_id) == saved
        assert get_attempt(session, user_id=other, attempt_id=attempt_id) is None
    row = session.get(AttemptRecord, third.result.attempt_id)
    assert row is not None and row.prompt_version == "p2"
    assert (row.diagnosis_model, row.diagnosis_version) == (QWEN.name, QWEN.version)
    assert (row.retrieval_model, row.retrieval_revision) == (E5.name, E5.version)
    session.execute(delete(AttemptRecord).where(AttemptRecord.user_id == owner))
    assert (
        get_attempt(session, user_id=other, attempt_id=independent.result.attempt_id)
        == independent
    )


def test_clarification_is_not_a_hint(session: Session) -> None:
    owner, task = new_user(session), new_task(session)
    hint(session, owner, task)
    clarification = add_attempt(
        session,
        user_id=owner,
        request=ForwardRequest(task_id=task, solution="Вычитаю 7."),
        verdict="uncertain",
        action="clarify",
        message="Что получилось?",
        duration_ms=10,
        diagnosis=QWEN,
        prompt_version="p1",
    )
    assert not clarification.after_hint
    result = add_attempt(
        session,
        user_id=owner,
        request=ForwardRequest(
            task_id=task,
            solution="3x = 15, x = 5.",
            previous_attempt_id=clarification.result.attempt_id,
        ),
        verdict="correct",
        action="complete",
        message="Подходящих задач пока нет.",
        duration_ms=20,
        diagnosis=QWEN,
        prompt_version="p1",
        retrieval=E5,
    )
    assert not result.after_hint
    session.rollback()
    assert (
        get_attempt(session, user_id=owner, attempt_id=result.result.attempt_id) is None
    )


def test_invalid_previous_attempt(session: Session) -> None:
    owner, other = new_user(session), new_user(session)
    task, different_task = new_task(session), new_task(session)
    previous_id = hint(session, owner, task).result.attempt_id
    for user_id, task_id, parent_id, code in [
        (owner, different_task, previous_id, "task_mismatch"),
        (other, different_task, previous_id, "forbidden"),
        (other, task, previous_id, "forbidden"),
        (owner, task, 2147483647, "attempt_not_found"),
    ]:
        request = ForwardRequest(
            task_id=task_id, solution="x = 5", previous_attempt_id=parent_id
        )
        with pytest.raises(AttemptLinkError) as error:
            add_attempt(
                session,
                user_id=user_id,
                request=request,
                verdict="uncertain",
                action="clarify",
                message="Поясни решение.",
                duration_ms=5,
                diagnosis=QWEN,
                prompt_version="p1",
            )
        assert error.value.code == code


def test_database_constraints(session: Session) -> None:
    owner, other = new_user(session), new_user(session)
    task, different_task = new_task(session), new_task(session)
    parent = hint(session, owner, task).result.attempt_id
    child = hint(session, owner, task).result.attempt_id
    invalid_updates: list[dict[str, object]] = [
        {"user_id": other, "previous_attempt_id": parent},
        {"task_id": different_task, "previous_attempt_id": parent},
        {"previous_attempt_id": child},
        {"duration_ms": -1},
        {"first_error_step": 0},
        {"action": "complete"},
        {"next_task_id": different_task},
    ]
    for changes in invalid_updates:
        with pytest.raises(IntegrityError), session.begin_nested():
            session.execute(
                update(AttemptRecord)
                .where(AttemptRecord.attempt_id == child)
                .values(changes)
            )
