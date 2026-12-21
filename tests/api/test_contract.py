import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from app.schemas.api import (
    ApiError,
    Attempt,
    ForwardRequest,
    ForwardResponse,
    HistoryQuery,
    Stats,
    Task,
)

CASES = json.loads(
    (Path(__file__).parent / "fixtures/forward.json").read_text(encoding="utf-8")
)
RESPONSE = TypeAdapter(ForwardResponse)


@pytest.mark.parametrize(
    "name", ["hint", "retry", "independent", "uncertain", "no_candidate"]
)
def test_saved_attempt(name: str) -> None:
    case = CASES[name]
    assert case["status"] == 200
    attempt = Attempt(
        request=ForwardRequest.model_validate(case["request"]),
        result=RESPONSE.validate_python(case["response"]),
        after_hint=name == "retry",
        created_at=datetime(2026, 12, 21, 15, tzinfo=UTC),
        duration_ms=150,
    )
    assert attempt.result.model_dump() == case["response"]
    if name == "retry":
        assert (
            attempt.request.previous_attempt_id
            == CASES["hint"]["response"]["attempt_id"]
        )


def test_timeout_has_no_verdict() -> None:
    case = CASES["timeout"]
    ForwardRequest.model_validate(case["request"])
    assert case["status"] == 503
    assert ApiError.model_validate(case["response"]).code == "model_unavailable"
    with pytest.raises(ValidationError):
        RESPONSE.validate_python(case["response"])


@pytest.mark.parametrize(
    "changes",
    [
        {"solution": ""},
        {"solution": "  \n\t "},
        {"solution": ["3x = 15", "x = 5"]},
        {"steps": ["3x = 15"]},
        {"task_id": ""},
        {"previous_attempt_id": 0},
        {"previous_attempt_id": True},
        {"user_id": 2},
    ],
)
def test_invalid_input(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ForwardRequest.model_validate(CASES["hint"]["request"] | changes)


def test_free_text_solution() -> None:
    solution = "Вычитаю 7 из обеих частей.\nПолучаю 3x = 15, значит x = 5."
    request = ForwardRequest(task_id="demo-01", solution=solution)
    assert request.model_dump()["solution"] == solution
    with pytest.raises(ValidationError):
        ForwardRequest.model_validate({"task_id": "demo-01", "steps": ["x = 5"]})


def test_hint_without_step_number() -> None:
    result = CASES["hint"]["response"] | {"first_error_step": None}
    assert RESPONSE.validate_python(result).first_error_step is None


@pytest.mark.parametrize(
    ("name", "changes"),
    [
        ("hint", {"first_error_step": 0}),
        ("hint", {"verdict": "correct"}),
        ("retry", {"next_task_id": None}),
        ("uncertain", {"suggested_skill_id": "linear_equation"}),
        ("no_candidate", {"next_task_id": "demo-02"}),
    ],
)
def test_inconsistent_result(name: str, changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        RESPONSE.validate_python(CASES[name]["response"] | changes)


@pytest.mark.parametrize(
    ("name", "changes", "after_hint"),
    [
        ("retry", {"attempt_id": 41}, True),
        ("retry", {"next_task_id": "demo-01"}, True),
        ("independent", {}, True),
    ],
)
def test_inconsistent_attempt(
    name: str, changes: dict[str, object], after_hint: bool
) -> None:
    case = CASES[name]
    request = ForwardRequest.model_validate(case["request"])
    result = RESPONSE.validate_python(case["response"] | changes)
    with pytest.raises(ValidationError):
        Attempt(
            request=request,
            result=result,
            after_hint=after_hint,
            created_at=datetime(2026, 12, 21, 15, tzinfo=UTC),
            duration_ms=150,
        )


def test_task_requires_title_and_excludes_answer() -> None:
    fields = {"task_id": "demo-01", "condition": "Решите уравнение 3x + 7 = 22."}
    card = fields | {"title": "Линейное уравнение"}
    assert Task.model_validate(card).model_dump() == card
    with pytest.raises(ValidationError):
        Task.model_validate(fields)
    with pytest.raises(ValidationError):
        Task.model_validate(fields | {"title": "  "})
    with pytest.raises(ValidationError):
        Task.model_validate(card | {"answer": "5"})


def test_history_filters() -> None:
    assert HistoryQuery().limit == 20
    with pytest.raises(ValidationError):
        HistoryQuery.model_validate(
            {"date_from": "2026-12-21T00:00:00Z", "date_to": "2026-12-20T00:00:00Z"}
        )


def test_empty_stats() -> None:
    empty = Stats(
        count=0, mean_ms=None, p50_ms=None, p90_ms=None, p95_ms=None, p99_ms=None
    )
    with pytest.raises(ValidationError):
        Stats.model_validate(empty.model_dump() | {"count": 1})
