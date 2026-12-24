from fastapi import APIRouter, Request

from app.api.dependencies import CurrentUser, Database, Diagnosis
from app.api.errors import APIException
from app.db.attempts import AttemptLinkError
from app.db.tasks import TaskReferenceUnavailable
from app.schemas.api import ApiError, ForwardRequest, ForwardResponse
from app.services import forward as service

router = APIRouter(tags=["Проверка решений"])


@router.post(
    "/forward",
    summary="Проверить решение и сохранить попытку",
    responses={code: {"model": ApiError} for code in (400, 401, 403, 404, 422, 503)},
)
async def forward(
    data: ForwardRequest,
    request: Request,
    user: CurrentUser,
    session: Database,
    diagnosis: Diagnosis,
) -> ForwardResponse:
    try:
        return await service.check_solution(
            data,
            user.user_id,
            session,
            diagnosis,
            request.app.state.settings,
            request.app.state.retrieval,
        )
    except AttemptLinkError as exc:
        status, message = {
            "attempt_not_found": (404, "Предыдущая попытка не найдена."),
            "forbidden": (403, "Нет доступа к предыдущей попытке."),
            "task_mismatch": (400, "Предыдущая попытка относится к другой задаче."),
        }[exc.code]
        raise APIException(status, ApiError(code=exc.code, message=message)) from exc
    except TaskReferenceUnavailable as exc:
        raise APIException(
            503,
            ApiError(code="storage_unavailable", message="Эталон задачи недоступен."),
        ) from exc
