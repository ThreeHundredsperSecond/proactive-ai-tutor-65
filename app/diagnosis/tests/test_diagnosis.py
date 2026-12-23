import asyncio
import json

import httpx
import pytest

from app.diagnosis.stand.demo import CASES, TASK
from app.diagnosis.service import Assessment, DiagnosisService, ModelUnavailable, decide
from app.schemas.api import Clarification, Hint, Practice


def assess(verdict, quote=None, ref=None):
    return Assessment(verdict=verdict, quote=quote, reference_id=ref)


@pytest.mark.parametrize("text,raw,expected", [
    ("Ответ: 2", assess("correct"), "uncertain"),
    ("2x=2, x=1,0.", assess("correct"), "correct"),
    ("x=1", assess("uncertain"), "uncertain"),
    ("x=1", assess("incorrect", "x=2", "s1"), "uncertain"),
    ("x=1", assess("incorrect", "x=1", "unknown"), "uncertain"),
    ("x=1", assess("correct", "x=1", "s1"), "uncertain"),
])
def test_consistency(text, raw, expected):
    result = decide(TASK, text, raw)
    assert result.verdict == expected
    schema, action, next_id = (Practice, "practice", "other") if expected == "correct" else (Clarification, "clarify", None)
    schema(**result.model_dump(), attempt_id=1, action=action, next_task_id=next_id)


@pytest.mark.parametrize("text,number", [
    ("ошибка", None), ("1. верно 2. ошибка", 2),
    ("1. 3x = 22 - 7 = 15. 2. ошибка", 2),
    ("1. ошибка 2. ошибка", None), ("3. ошибка", None),
])
def test_student_number_is_independent_of_reference(text, number):
    result = decide(TASK, text, assess("incorrect", "ошибка", "s1"))
    assert result.first_error_step == number
    assert result.suggested_skill_id == "power_laws"
    assert result.message == TASK.steps[0].hint
    Hint(**result.model_dump(), attempt_id=1, action="hint", next_task_id=None)


def test_no_unconfirmed_skill():
    assert decide(TASK, "ошибка", assess("incorrect", "ошибка", "s2")).suggested_skill_id is None


def run(handler):
    async def call():
        async with httpx.AsyncClient(base_url="http://local/v1/", transport=httpx.MockTransport(handler)) as client:
            return await DiagnosisService(client, "test").diagnose(TASK, CASES[0][0])
    return asyncio.run(call())


@pytest.mark.parametrize("failure", ["timeout", "503", "invalid", "truncated", "extra"])
def test_failure_never_grades(failure):
    def handler(request):
        if failure == "timeout":
            raise httpx.ReadTimeout("timeout")
        if failure == "503":
            return httpx.Response(503)
        content = assess("correct").model_dump()
        if failure == "extra":
            content["skill_id"] = "invented"
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "length" if failure == "truncated" else "stop",
            "message": {"content": "bad" if failure == "invalid" else json.dumps(content)},
        }]})
    with pytest.raises(ModelUnavailable):
        run(handler)


def test_single_attempt_no_labels():
    def handler(request):
        assert request.url.path == "/v1/chat/completions"
        messages = json.loads(request.content)["messages"]
        assert [m["role"] for m in messages] == ["system", "user"]
        assert "power_laws" not in messages[1]["content"]
        assert TASK.steps[0].hint not in messages[1]["content"]
        raw = assess("incorrect", "6^(x-2)=6^x", "s1")
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop", "message": {"content": raw.model_dump_json()},
        }]})
    assert run(handler).first_error_step == 1
