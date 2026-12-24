import asyncio
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Self

import httpx
from pydantic import Field, model_validator

from app.schemas.api import Id, Schema, Text, Verdict

PROMPT_VERSION = "cp4-local-v1"
SYSTEM = (
    (Path(__file__).parent / "prompts" / f"{PROMPT_VERSION}.txt")
    .read_text(encoding="utf-8")
    .strip()
)


class ModelUnavailable(RuntimeError):
    """Модель не вернула пригодный для проверки ответ."""


class Step(Schema):
    id: Text
    result: Text
    skill_id: Text | None = None
    hint: Text


class TaskReference(Schema):
    task_id: Text
    condition: Text
    steps: list[Step] = Field(min_length=1)
    numeric_answer: Decimal | None = None

    @model_validator(mode="after")
    def unique_steps(self) -> Self:
        if len({s.id for s in self.steps}) != len(self.steps):
            raise ValueError("Повтор ID шага")
        return self


class Assessment(Schema):
    verdict: Verdict
    quote: Text | None
    reference_id: Text | None


class DiagnosisResult(Schema):
    verdict: Verdict
    message: Text
    first_error_step: Id | None = None
    suggested_skill_id: Text | None = None


def locate(solution: str, quote: str) -> int | None:
    """Номер шага ученика при последовательной нумерации и уникальной цитате."""
    # Число в конце равенства «= 15.» не начинает новый шаг.
    markers = [
        m
        for m in re.finditer(r"(?<!\S)(\d+)[.)]\s+", solution)
        if not re.search(
            r"[=+*/·×÷−-][ \t]*$", solution[max(0, m.start() - 32) : m.start()]
        )
    ]
    if any(m[1].lstrip("0") != str(i) for i, m in enumerate(markers, start=1)):
        return None
    if solution.count(quote) != 1:
        return None
    for i, marker in enumerate(markers):
        end = markers[i + 1].start() if i + 1 < len(markers) else len(solution)
        if quote in solution[marker.start() : end]:
            return i + 1
    return None


def decide(task: TaskReference, solution: str, raw: Assessment) -> DiagnosisResult:
    clarify = DiagnosisResult(
        verdict="uncertain",
        message="Можешь пояснить последний шаг и записать, что получилось дальше?",
    )
    if raw.verdict == "uncertain":
        return clarify
    if raw.verdict == "correct":
        if raw.quote or raw.reference_id:
            return clarify
        final = re.search(
            r"(?:\bответ\s*:|\bx\s*=)\s*([+-]?\d+(?:[.,]\d+)?)\s*[.]?\s*$",
            solution,
            re.IGNORECASE,
        )
        if (
            final
            and task.numeric_answer is not None
            and Decimal(final[1].replace(",", ".")) != task.numeric_answer
        ):
            return clarify
        return DiagnosisResult(verdict="correct", message="Верно, решение принято.")
    if not raw.quote or raw.quote not in solution:
        return clarify
    step = next((s for s in task.steps if s.id == raw.reference_id), None)
    if raw.reference_id and not step:
        return clarify
    return DiagnosisResult(
        verdict="incorrect",
        first_error_step=locate(solution, raw.quote),
        suggested_skill_id=step.skill_id if step else None,
        message=step.hint
        if step
        else "Проверь, сохраняется ли равенство при этом преобразовании.",
    )


class DiagnosisService:
    def __init__(
        self,
        client: httpx.AsyncClient,
        model: str,
        timeout: float = 60,
        *,
        cloud: bool = False,
    ):
        self.cloud = cloud
        self.client = client
        self.model = model
        self.timeout = timeout

    async def ready(self) -> bool:
        try:
            response = await self.client.get("models", timeout=3)
            response.raise_for_status()
            ids = [m["id"] for m in response.json()["data"]]
            if not all(
                isinstance(model_id, str) and model_id.strip() for model_id in ids
            ):
                return False
            if not self.cloud and not self.model and len(ids) == 1:
                self.model = ids[0]
            if self.cloud:
                # В списке моделей Яндекса у версии по умолчанию есть суффикс /latest.
                base = self.model.removesuffix("/latest")
                return bool(base) and (base in ids or f"{base}/latest" in ids)
            return bool(self.model) and self.model in ids
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return False

    async def diagnose(self, task: TaskReference, solution: str) -> DiagnosisResult:
        if not solution.strip():
            raise ValueError("Пустая попытка")
        if not self.model and not await self.ready():
            raise ModelUnavailable("Не удалось определить модель")
        payload = {
            "condition": task.condition,
            "reference": [{"id": s.id, "result": s.result} for s in task.steps],
            "solution": solution,
        }
        try:
            async with asyncio.timeout(self.timeout):
                response = await self.client.post(
                    "chat/completions",
                    json={
                        "model": self.model,
                        "temperature": 0,
                        "max_tokens": 400,
                        "response_format": {"type": "json_object"},
                        **(
                            {}
                            if self.cloud
                            else {"chat_template_kwargs": {"enable_thinking": False}}
                        ),
                        "messages": [
                            {"role": "system", "content": SYSTEM},
                            {
                                "role": "user",
                                "content": json.dumps(payload, ensure_ascii=False),
                            },
                        ],
                    },
                    timeout=self.timeout,
                )
                response.raise_for_status()
                choice = response.json()["choices"][0]
                if choice["finish_reason"] != "stop":
                    raise ModelUnavailable("Ответ модели прерван")
                raw = Assessment.model_validate_json(choice["message"]["content"])
        except (
            httpx.HTTPError,
            TimeoutError,
            ValueError,
            IndexError,
            KeyError,
            TypeError,
        ) as exc:
            raise ModelUnavailable("Нет корректного ответа модели") from exc
        return decide(task, solution, raw)
