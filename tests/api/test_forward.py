import json
import secrets
from collections.abc import Iterator
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.datastructures import State

from app.api.dependencies import get_session
from app.core.security import issue_token
from app.db.attempts import AttemptRecord, get_attempt
from app.db.tasks import TaskRecord, get_task_reference, save_task_reference
from app.db.users import UserRecord
from app.diagnosis.service import PROMPT_VERSION
from app.diagnosis.stand.catalog import CATALOG
from app.main import create_app


@pytest.fixture
def user_id(session: Session) -> int:
    user = UserRecord(username=uuid4().hex, password_hash="test-only")
    session.add(user)
    session.flush()
    return user.id


def add_demo(session: Session, demo_id: str) -> str:
    title, demo = CATALOG[demo_id]
    key = uuid4().hex
    session.add(TaskRecord(task_id=key, title=title, condition=demo.condition))
    save_task_reference(session, demo.model_copy(update={"task_id": key}))
    return key


@pytest.fixture
def task_id(session: Session) -> str:
    return add_demo(session, "demo-01")


@pytest.fixture
def client(
    session: Session, user_id: int, task_id: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    session.commit()
    secret = secrets.token_hex(32)
    monkeypatch.setenv("JWT_SECRET", secret)
    monkeypatch.setenv("LLM_VERSION", "v1")
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    with TestClient(app) as client:
        client.headers["Authorization"] = f"Bearer {issue_token(user_id, secret, 5)}"
        yield client


def assessment(
    verdict: str, quote: str | None = None, step: str | None = None
) -> httpx.Response:
    content = json.dumps({"verdict": verdict, "quote": quote, "reference_id": step})
    choice = {"finish_reason": "stop", "message": {"content": content}}
    return httpx.Response(200, json={"choices": [choice]})


def test_forward_requires_jwt(model_http: AsyncMock) -> None:
    with TestClient(create_app()) as client:
        path = client.get("/openapi.json").json()["paths"]["/forward"]["post"]
        assert path["security"]
        response = client.post(
            "/forward", json={"task_id": "demo-01", "solution": "x = 5"}
        )
        assert response.status_code == 401
        assert response.json()["code"] == "unauthorized"
        model_http.assert_not_awaited()


@pytest.mark.parametrize(
    ("changes", "status", "code"),
    [
        ({"solution": "  "}, 422, "validation_error"),
        ({"task_id": uuid4().hex}, 404, "task_not_found"),
        ({"previous_attempt_id": 2147483647}, 404, "attempt_not_found"),
    ],
)
def test_rejected_before_model(
    client: TestClient,
    task_id: str,
    session: Session,
    user_id: int,
    model_http: AsyncMock,
    changes: dict[str, object],
    status: int,
    code: str,
) -> None:
    body = {"task_id": task_id, "solution": "x = 5"} | changes
    response = client.post("/forward", json=body)
    assert response.status_code == status
    assert response.json()["code"] == code
    model_http.assert_not_awaited()
    assert (
        session.scalar(select(AttemptRecord).where(AttemptRecord.user_id == user_id))
        is None
    )


def test_hint_and_correction_without_search(
    client: TestClient,
    task_id: str,
    session: Session,
    user_id: int,
    model_http: AsyncMock,
) -> None:
    solution = "Переношу 7 вправо. 3x = 22 + 7, значит x = 29/3."
    model_http.side_effect = [
        httpx.Response(200, json={"data": [{"id": "qwen"}]}),
        assessment("incorrect", "3x = 22 + 7", "s1"),
        assessment("correct"),
    ]
    first = client.post("/forward", json={"task_id": task_id, "solution": solution})
    assert first.status_code == 200
    hint = first.json()
    demo = CATALOG["demo-01"][1]
    assert hint == {
        "attempt_id": hint["attempt_id"],
        "verdict": "incorrect",
        "action": "hint",
        "first_error_step": None,
        "suggested_skill_id": "linear_equation",
        "message": demo.steps[0].hint,
        "next_task_id": None,
    }
    request = model_http.await_args_list[1].args[0]
    payload = json.loads(json.loads(request.content)["messages"][-1]["content"])
    assert payload["solution"] == solution
    assert payload["reference"] == [
        {"id": s.id, "result": s.result} for s in demo.steps
    ]

    retry = {
        "task_id": task_id,
        "solution": "3x = 15, x = 5.",
        "previous_attempt_id": hint["attempt_id"],
    }
    second = client.post("/forward", json=retry)
    assert second.status_code == 200
    result = second.json()
    assert result["verdict"] == "correct"
    assert result["action"] == "complete"
    assert result["next_task_id"] is None
    assert model_http.await_count == 3
    saved = get_attempt(session, user_id=user_id, attempt_id=result["attempt_id"])
    assert saved and saved.after_hint and saved.request.model_dump() == retry
    assert saved.result.model_dump() == result
    row = session.get(AttemptRecord, result["attempt_id"])
    assert row and row.duration_ms > 0
    assert (row.diagnosis_model, row.diagnosis_version) == ("qwen", "v1")
    assert row.prompt_version == PROMPT_VERSION
    assert row.retrieval_model is None and row.retrieval_revision is None


@pytest.mark.parametrize(
    ("other_user", "status", "code"),
    [(True, 403, "forbidden"), (False, 400, "task_mismatch")],
)
def test_invalid_retry(
    client: TestClient,
    task_id: str,
    session: Session,
    model_http: AsyncMock,
    other_user: bool,
    status: int,
    code: str,
) -> None:
    model_http.side_effect = [
        httpx.Response(200, json={"data": [{"id": "qwen"}]}),
        assessment("uncertain"),
    ]
    body = {"task_id": task_id, "solution": "Вычитаю 7."}
    first = client.post("/forward", json=body)
    assert first.status_code == 200
    if other_user:
        credentials = {"username": uuid4().hex, "password": "test-only"}
        assert client.post("/auth/register", json=credentials).status_code == 201
        token = client.post("/auth/token", json=credentials).json()["access_token"]
        client.headers["Authorization"] = f"Bearer {token}"
    else:
        body["task_id"] = add_demo(session, "demo-02")
        session.commit()
    model_http.reset_mock()
    retry = body | {"previous_attempt_id": first.json()["attempt_id"]}
    response = client.post("/forward", json=retry)
    assert response.status_code == status
    assert response.json()["code"] == code
    model_http.assert_not_awaited()


def test_uncertain(client: TestClient, task_id: str, model_http: AsyncMock) -> None:
    model_http.side_effect = [
        httpx.Response(200, json={"data": [{"id": "qwen"}]}),
        assessment("correct"),
    ]
    response = client.post("/forward", json={"task_id": task_id, "solution": "x = 6"})
    assert response.status_code == 200
    assert response.json()["verdict"] == "uncertain"
    assert response.json()["action"] == "clarify"


@pytest.mark.parametrize("failure", ["reference", "diagnosis", "timeout", "retrieval"])
def test_unavailable_does_not_save(
    failure: str,
    client: TestClient,
    session: Session,
    task_id: str,
    user_id: int,
    model_http: AsyncMock,
) -> None:
    if failure == "reference":
        task = session.get(TaskRecord, task_id)
        assert task
        task.reference_steps = None
        session.commit()
    elif failure in ("timeout", "retrieval"):
        if failure == "retrieval":
            assert isinstance(client.app, FastAPI)
            client.app.state.settings.retrieval_enabled = True
        model_http.side_effect = [
            httpx.Response(200, json={"data": [{"id": "qwen"}]}),
            httpx.ReadTimeout("timeout")
            if failure == "timeout"
            else assessment("correct"),
        ]
    response = client.post("/forward", json={"task_id": task_id, "solution": "x = 5"})
    assert response.status_code == 503
    if failure == "reference":
        model_http.assert_not_awaited()
        assert response.json()["code"] == "storage_unavailable"
    else:
        assert response.json()["code"] == "model_unavailable"
    assert (
        session.scalar(select(AttemptRecord).where(AttemptRecord.user_id == user_id))
        is None
    )


def state_of(client: TestClient) -> State:
    assert isinstance(client.app, FastAPI)
    return client.app.state


def enable_search(client: TestClient) -> None:
    state = state_of(client)
    state.settings.retrieval_enabled = True
    state.retrieval = AsyncMock()


def test_retrieval_saves_version_and_next_task(
    client: TestClient,
    task_id: str,
    session: Session,
    user_id: int,
    model_http: AsyncMock,
) -> None:
    enable_search(client)
    next_task_id = add_demo(session, "demo-02")
    session.commit()
    state_of(client).retrieval.recommend.return_value = next_task_id
    model_http.side_effect = [
        httpx.Response(200, json={"data": [{"id": "qwen"}]}),
        assessment("correct"),
    ]

    response = client.post("/forward", json={"task_id": task_id, "solution": "x = 5"})

    assert response.status_code == 200
    assert response.json()["action"] == "practice"
    assert response.json()["next_task_id"] == next_task_id
    state_of(client).retrieval.recommend.assert_awaited_once_with(
        get_task_reference(session, task_id), None
    )
    row = session.get(AttemptRecord, response.json()["attempt_id"])
    assert row and row.next_task_id == next_task_id
    assert (row.retrieval_model, row.retrieval_revision) == (
        state_of(client).settings.e5_model,
        state_of(client).settings.e5_revision,
    )

    fetched = client.get(f"/tasks/{next_task_id}")
    assert fetched.status_code == 200
    assert fetched.json()["task_id"] == next_task_id


def test_retrieval_without_recommendation_completes(
    client: TestClient, task_id: str, model_http: AsyncMock, session: Session
) -> None:
    enable_search(client)
    state_of(client).retrieval.recommend.return_value = None
    model_http.side_effect = [
        httpx.Response(200, json={"data": [{"id": "qwen"}]}),
        assessment("correct"),
    ]
    response = client.post("/forward", json={"task_id": task_id, "solution": "x = 5"})
    assert response.status_code == 200
    assert response.json()["action"] == "complete"
    assert response.json()["next_task_id"] is None
    row = session.get(AttemptRecord, response.json()["attempt_id"])
    assert row and row.retrieval_model == state_of(client).settings.e5_model


def test_retrieval_timeout_does_not_save(
    client: TestClient,
    task_id: str,
    session: Session,
    user_id: int,
    model_http: AsyncMock,
) -> None:
    enable_search(client)
    state_of(client).retrieval.recommend.side_effect = TimeoutError
    model_http.side_effect = [
        httpx.Response(200, json={"data": [{"id": "qwen"}]}),
        assessment("correct"),
    ]
    response = client.post("/forward", json={"task_id": task_id, "solution": "x = 5"})
    assert response.status_code == 503
    assert response.json()["code"] == "model_unavailable"
    assert (
        session.scalar(select(AttemptRecord).where(AttemptRecord.user_id == user_id))
        is None
    )


def test_retrieval_not_called_for_hint_or_clarification(
    client: TestClient, task_id: str, model_http: AsyncMock
) -> None:
    enable_search(client)
    model_http.side_effect = [
        httpx.Response(200, json={"data": [{"id": "qwen"}]}),
        assessment("incorrect", "wrong", "s1"),
    ]
    hint = client.post("/forward", json={"task_id": task_id, "solution": "wrong"})
    assert hint.status_code == 200 and hint.json()["action"] == "hint"
    state_of(client).retrieval.recommend.assert_not_awaited()

    model_http.side_effect = [
        assessment("uncertain"),
    ]
    unclear = client.post("/forward", json={"task_id": task_id, "solution": "unclear"})
    assert unclear.status_code == 200 and unclear.json()["action"] == "clarify"
    state_of(client).retrieval.recommend.assert_not_awaited()


def test_retrieval_not_called_when_disabled(
    client: TestClient, task_id: str, model_http: AsyncMock
) -> None:
    enable_search(client)
    state_of(client).settings.retrieval_enabled = False
    model_http.side_effect = [
        httpx.Response(200, json={"data": [{"id": "qwen"}]}),
        assessment("correct"),
    ]
    response = client.post("/forward", json={"task_id": task_id, "solution": "x = 5"})
    assert response.status_code == 200 and response.json()["action"] == "complete"
    state_of(client).retrieval.recommend.assert_not_awaited()


def test_retrieval_uses_skill_from_previous_attempt(
    client: TestClient, task_id: str, session: Session, model_http: AsyncMock
) -> None:
    enable_search(client)
    model_http.side_effect = [
        httpx.Response(200, json={"data": [{"id": "qwen"}]}),
        assessment("incorrect", "wrong", "s1"),
        assessment("correct"),
    ]
    first = client.post("/forward", json={"task_id": task_id, "solution": "wrong"})
    assert first.status_code == 200
    state_of(client).retrieval.recommend.return_value = None
    second = client.post(
        "/forward",
        json={
            "task_id": task_id,
            "solution": "x = 5",
            "previous_attempt_id": first.json()["attempt_id"],
        },
    )
    assert second.status_code == 200
    state_of(client).retrieval.recommend.assert_awaited_once_with(
        get_task_reference(session, task_id), "linear_equation"
    )
