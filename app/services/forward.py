from time import perf_counter
from typing import Literal

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.errors import APIException
from app.core.config import Settings
from app.db.attempts import add_attempt, get_previous_attempt
from app.db.tasks import get_task_reference
from app.diagnosis import DiagnosisService, TaskReference
from app.diagnosis.provider import diagnosis_info
from app.diagnosis.service import PROMPT_VERSION
from app.schemas.api import ApiError, ForwardRequest, ForwardResponse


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
) -> ForwardResponse:
    started = perf_counter()
    task = await run_in_threadpool(_load_task, session, data, user_id)
    result = await diagnosis.diagnose(task, data.solution)

    action: Literal["hint", "clarify", "complete"]
    if result.verdict == "incorrect":
        action = "hint"
    elif result.verdict == "uncertain":
        action = "clarify"
    elif settings.retrieval_enabled:
        # TODO: подключить E5 — https://github.com/ThreeHundredsperSecond/proactive-ai-tutor-65/issues/15
        raise APIException(
            503, ApiError(code="model_unavailable", message="Поиск задач недоступен.")
        )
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
                message=result.message,
                first_error_step=result.first_error_step,
                suggested_skill_id=result.suggested_skill_id,
                duration_ms=duration_ms,
                diagnosis=diagnosis_info(settings, diagnosis),
                prompt_version=PROMPT_VERSION,
            )
        return attempt.result

    return await run_in_threadpool(save)
