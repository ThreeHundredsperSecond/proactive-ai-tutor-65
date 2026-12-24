from fastapi import APIRouter, Request, Response

from app.core.config import Settings
from app.diagnosis.provider import diagnosis_info
from app.schemas.api import Health, Info, ModelInfo
from app.services.health import check_health

router = APIRouter(tags=["Сервис"])


@router.get("/info", summary="Назначение сервиса и настройки моделей")
async def info(request: Request) -> Info:
    settings: Settings = request.app.state.settings
    return Info(
        description="Проверка решений, подсказки и подбор задач профильного ЕГЭ по математике.",
        diagnosis=diagnosis_info(settings, request.app.state.diagnosis),
        retrieval=ModelInfo(name=settings.e5_model, version=settings.e5_revision),
    )


@router.get(
    "/health",
    summary="Готовность БД, каталога, диагностики и поиска",
    responses={503: {"model": Health, "description": "Сервис ещё не готов"}},
)
async def health(request: Request, response: Response) -> Health:
    enabled = request.app.state.settings.retrieval_enabled
    result = await check_health(
        request.app.state.health_checks, retrieval_enabled=enabled
    )
    if not (
        result.database
        and result.catalog
        and result.diagnosis
        and (not enabled or result.retrieval)
    ):
        response.status_code = 503
    return result
