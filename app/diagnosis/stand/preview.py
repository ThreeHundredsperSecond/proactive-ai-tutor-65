"""Isolated local B4 preview. No authentication or persistent history."""
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from decimal import Decimal
from itertools import count
from time import perf_counter
from typing import Annotated

from fastapi import Body, FastAPI, HTTPException, Request, Response

from app.schemas.api import (
    Clarification,
    Complete,
    ForwardRequest,
    ForwardResponse,
    Hint,
    Schema,
    Task,
)

from ..provider import configured_service
from ..service import PROMPT_VERSION, ModelUnavailable, Step, TaskReference
from .demo import TASK

CATALOG = {
    TASK.task_id: ("Показательное уравнение", TASK),
    "demo-01": ("Линейное уравнение", TaskReference(
        task_id="demo-01", condition="Решите уравнение 3x + 7 = 22.", numeric_answer=Decimal(5),
        steps=[
            Step(id="s1", result="Вычитаем 7 из обеих частей, 3x = 15.",
                 skill_id="linear_equation", hint="Что получится, если вычесть 7 из обеих частей?"),
            Step(id="s2", result="Делим обе части на 3, x = 5.",
                 skill_id="linear_equation", hint="На какое число нужно разделить обе части, чтобы остался x?"),
        ])),
    "demo-02": ("Площадь прямоугольника", TaskReference(
        task_id="demo-02", condition="Стороны прямоугольника 4 см и 6 см. Найдите площадь в см².",
        numeric_answer=Decimal(24), steps=[
            Step(id="s1", result="S = 4 · 6 = 24 см².",
                 hint="Как связана площадь прямоугольника с длинами его сторон?"),
        ])),
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    service = configured_service()
    app.state.service = service
    app.state.attempts = {}
    app.state.sequence = count(1)
    async with service.client:
        if not service.cloud:
            await service.ready()
        yield


app = FastAPI(title="Математический тьютор · B4", version="0.1",
              description="Локальное демо диагностики. Без JWT, БД и подбора упражнений. "
              "При выборе Яндекса текст решения отправляется в облако.", lifespan=lifespan)


@app.middleware("http")
async def timing(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    if request.url.path != "/forward":
        return await call_next(request)
    start = perf_counter()
    response = await call_next(request)
    elapsed = (perf_counter() - start) * 1000
    header = f"app;dur={elapsed:.3f}"
    if hasattr(request.state, "diagnosis_ms"):
        header += f", diagnosis;dur={request.state.diagnosis_ms:.3f}"
    response.headers["Server-Timing"] = header
    return response


class PreviewInfo(Schema):
    prompt_version: str = PROMPT_VERSION
    provider: str
    model: str
    description: str


class PreviewHealth(Schema):
    diagnosis: bool
    catalog: bool


@app.get("/info")
async def info() -> PreviewInfo:
    service = app.state.service
    return PreviewInfo(provider="yandex" if service.cloud else "local",
                       model=service.model.rsplit("/", 1)[-1] if not service.cloud else service.model.split("/", 3)[-1],
                       description="Проверка решения и подсказка по первому ошибочному действию")


@app.get("/health")
async def health(response: Response) -> PreviewHealth:
    ready = await app.state.service.ready()
    if not ready:
        response.status_code = 503
    return PreviewHealth(diagnosis=ready, catalog=bool(CATALOG))


@app.get("/tasks")
async def tasks() -> list[Task]:
    return [Task(task_id=k, title=t, condition=r.condition) for k, (t, r) in CATALOG.items()]


@app.get("/tasks/{task_id}")
async def task_by_id(task_id: str) -> Task:
    if task_id not in CATALOG:
        raise HTTPException(404, "task_not_found")
    title, ref = CATALOG[task_id]
    return Task(task_id=task_id, title=title, condition=ref.condition)


@app.post("/forward", response_model=ForwardResponse,
          responses={404: {"description": "Задача или попытка не найдена"},
                     503: {"description": "Модель недоступна"}})
async def forward(request: Request, data: Annotated[ForwardRequest, Body(openapi_examples={
    "example": {"summary": "Ошибка в показателе степени", "value": {
        "task_id": "2D920F", "solution": "1. Получаю 6^(x-2)=6^x. 2. Поэтому x-2=x и корней нет."}}
})]) -> ForwardResponse:
    if data.task_id not in CATALOG:
        raise HTTPException(404, "task_not_found")
    attempts = app.state.attempts
    if data.previous_attempt_id is not None and attempts.get(data.previous_attempt_id) != data.task_id:
        raise HTTPException(404, "attempt_not_found")
    service = app.state.service
    if not service.model and not await service.ready():
        raise HTTPException(503, "model_unavailable")
    started = perf_counter()
    try:
        result = await service.diagnose(CATALOG[data.task_id][1], data.solution)
    except ModelUnavailable:
        raise HTTPException(503, "model_unavailable") from None
    finally:
        request.state.diagnosis_ms = (perf_counter() - started) * 1000
    attempt = next(app.state.sequence)
    attempts[attempt] = data.task_id
    fields = dict(attempt_id=attempt, next_task_id=None, **result.model_dump())
    if result.verdict == "incorrect":
        return Hint(action="hint", **fields)
    if result.verdict == "uncertain":
        return Clarification(action="clarify", **fields)
    fields["message"] += " В демо подбор следующей задачи отключён."
    return Complete(action="complete", **fields)
