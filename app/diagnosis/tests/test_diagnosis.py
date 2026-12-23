import asyncio
import json
from collections.abc import Callable

import httpx
import pytest
from pydantic import ValidationError

from app.diagnosis import (
    DiagnosisResult,
    DiagnosisService,
    ModelUnavailable,
    Step,
    TaskReference,
)
from app.diagnosis.service import Assessment, decide
from app.diagnosis.stand.demo import CASES, TASK
from app.schemas.api import Clarification, Hint, Practice, Verdict

SOLUTION = CASES[0][0]


def assess(
    verdict: Verdict, quote: str | None = None, ref: str | None = None
) -> Assessment:
    return Assessment(verdict=verdict, quote=quote, reference_id=ref)


@pytest.mark.parametrize(
    "text,raw,expected",
    [
        ("Ответ: 2", assess("correct"), "uncertain"),
        ("2x=2, x=1,0.", assess("correct"), "correct"),
        ("x=1", assess("uncertain"), "uncertain"),
        ("x=1", assess("incorrect", "x=2", "s1"), "uncertain"),
        ("x=1", assess("incorrect", "x=1", "unknown"), "uncertain"),
        ("x=1", assess("correct", "x=1", "s1"), "uncertain"),
    ],
)
def test_consistency(text: str, raw: Assessment, expected: Verdict) -> None:
    result = decide(TASK, text, raw)
    assert result.verdict == expected
    if expected == "correct":
        Practice(
            **result.model_dump(), attempt_id=1, action="practice", next_task_id="other"
        )
    else:
        Clarification(
            **result.model_dump(), attempt_id=1, action="clarify", next_task_id=None
        )


@pytest.mark.parametrize(
    "text,number",
    [
        ("ошибка", None),
        ("1. верно 2. ошибка", 2),
        ("1. 3x = 22 - 7 = 15. 2. ошибка", 2),
        ("1. ошибка 2. ошибка", None),
        ("3. ошибка", None),
        pytest.param("9" * 5000 + ". ошибка", None, id="long-number"),
    ],
)
def test_student_number_is_independent_of_reference(
    text: str, number: int | None
) -> None:
    result = decide(TASK, text, assess("incorrect", "ошибка", "s1"))
    assert result.first_error_step == number
    assert result.suggested_skill_id == "power_laws"
    assert result.message == TASK.steps[0].hint
    Hint(**result.model_dump(), attempt_id=1, action="hint", next_task_id=None)


def test_no_unconfirmed_skill() -> None:
    assert (
        decide(TASK, "ошибка", assess("incorrect", "ошибка", "s2")).suggested_skill_id
        is None
    )


def test_optional_numeric_answer() -> None:
    task = TaskReference(
        task_id=TASK.task_id, condition=TASK.condition, steps=TASK.steps
    )
    assert decide(task, "2x = 2, x = 1", assess("correct")).verdict == "correct"


@pytest.mark.parametrize("steps", [[], [TASK.steps[0], TASK.steps[0]]])
def test_invalid_reference_steps(steps: list[Step]) -> None:
    with pytest.raises(ValidationError):
        TaskReference(task_id=TASK.task_id, condition=TASK.condition, steps=steps)


def run(
    handler: Callable[[httpx.Request], httpx.Response], *, cloud: bool = False
) -> DiagnosisResult:
    async def call() -> DiagnosisResult:
        async with httpx.AsyncClient(
            base_url="http://local/v1/", transport=httpx.MockTransport(handler)
        ) as client:
            return await DiagnosisService(client, "test", cloud=cloud).diagnose(
                TASK, SOLUTION
            )

    return asyncio.run(call())


@pytest.mark.parametrize("failure", ["timeout", "503", "invalid", "truncated", "extra"])
def test_failure_never_grades(failure: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if failure == "timeout":
            raise httpx.ReadTimeout("timeout")
        if failure == "503":
            return httpx.Response(503)
        content = assess("correct").model_dump()
        if failure == "extra":
            content["skill_id"] = "invented"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "length" if failure == "truncated" else "stop",
                        "message": {
                            "content": "bad"
                            if failure == "invalid"
                            else json.dumps(content)
                        },
                    }
                ]
            },
        )

    with pytest.raises(ModelUnavailable):
        run(handler)


@pytest.mark.parametrize("cloud", [False, True])
def test_single_attempt_no_labels(cloud: bool) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        body = json.loads(request.content)
        if cloud:
            assert "chat_template_kwargs" not in body
        else:
            assert body["chat_template_kwargs"] == {"enable_thinking": False}
        messages = body["messages"]
        assert [m["role"] for m in messages] == ["system", "user"]
        assert json.loads(messages[1]["content"]) == {
            "condition": TASK.condition,
            "reference": [
                {"id": step.id, "result": step.result} for step in TASK.steps
            ],
            "solution": SOLUTION,
        }
        raw = assess("incorrect", "6^(x-2)=6^x", "s1")
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": raw.model_dump_json()},
                    }
                ]
            },
        )

    assert run(handler, cloud=cloud).first_error_step == 1


@pytest.mark.parametrize(
    ("model", "cloud", "ids", "expected"),
    [
        ("", False, ["local"], True),
        ("", False, ["one", "two"], False),
        ("", False, [42], False),
        ("gpt://folder/test", True, ["gpt://folder/test/latest"], True),
        ("gpt://folder/test", True, ["gpt://folder/other"], False),
    ],
)
def test_ready(model: str, cloud: bool, ids: list[object], expected: bool) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/v1/models"
        return httpx.Response(200, json={"data": [{"id": item} for item in ids]})

    async def check() -> None:
        async with httpx.AsyncClient(
            base_url="http://local/v1/", transport=httpx.MockTransport(handler)
        ) as client:
            service = DiagnosisService(client, model, cloud=cloud)
            assert await service.ready() is expected
            assert service.model == ("local" if expected and not model else model)

    asyncio.run(check())
