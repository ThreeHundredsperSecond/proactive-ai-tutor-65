import asyncio
from time import perf_counter
from typing import Literal

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.errors import APIException
from app.core.config import Settings
from app.db.attempts import add_attempt, get_previous_attempt, latest_skill
from app.db.tasks import get_task_reference
from app.diagnosis import DiagnosisService, ModelUnavailable, TaskReference
from app.diagnosis.provider import diagnosis_info
from app.diagnosis.service import PROMPT_VERSION
from app.schemas.api import ApiError, ForwardRequest, ForwardResponse, ModelInfo
from app.services.retrieval import PracticeSearch


def _load_task(session: Session, data: ForwardRequest, user_id: int) -> TaskReference:
    task = get_task_reference(session, data.task_id)
    if task is None:
        raise APIException(
            404, ApiError(code="task_not_found", message="Задача не найдена.")
        )
    get_previous_attempt(session, user_id=user_id, request=data)
    # Завершаем чтение, включая проверку JWT, до ожидания ответа модели.
    session.rollback()
    return task


async def check_solution(
    data: ForwardRequest,
    user_id: int,
    session: Session,
    diagnosis: DiagnosisService,
    settings: Settings,
    retrieval: PracticeSearch | None = None,
) -> ForwardResponse:
    started = perf_counter()
    task = await run_in_threadpool(_load_task, session, data, user_id)
    result = await diagnosis.diagnose(task, data.solution)

    action: Literal["hint", "clarify", "complete", "practice"]
    next_id = None
    retrieval_info = None
    message = result.message
    if result.verdict == "incorrect":
        action = "hint"
    elif result.verdict == "uncertain":
        action = "clarify"
    elif settings.retrieval_enabled:
        if retrieval is None:
            raise ModelUnavailable("Поиск недоступен")

        def find_skill() -> str | None:
            with session.begin():
                return latest_skill(session, user_id, data.previous_attempt_id)

        skill = await run_in_threadpool(find_skill)
        try:
            async with asyncio.timeout(5):
                next_id = await retrieval.recommend(task, skill)
        except TimeoutError as exc:
            raise ModelUnavailable("Тайм-аут поиска") from exc
        retrieval_info = ModelInfo(name=settings.e5_model, version=settings.e5_revision)
        if next_id is None:
            action = "complete"
            message += " В каталоге нет подходящей задачи из другого семейства."
        else:
            action = "practice"
            message += " Попробуй следующую задачу самостоятельно."
    else:
        action = "complete"
    duration_ms = (perf_counter() - started) * 1000

    def save() -> ForwardResponse:
        with session.begin():
            attempt = add_attempt(
                session,
                user_id=user_id,
                request=data,
                verdict=result.verdict,
                action=action,
                message=message,
                next_task_id=next_id,
                retrieval=retrieval_info,
                first_error_step=result.first_error_step,
                suggested_skill_id=result.suggested_skill_id,
                duration_ms=duration_ms,
                diagnosis=diagnosis_info(settings, diagnosis),
                prompt_version=PROMPT_VERSION,
            )
        return attempt.result

    return await run_in_threadpool(save)
