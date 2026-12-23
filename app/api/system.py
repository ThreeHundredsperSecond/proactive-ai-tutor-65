from fastapi import APIRouter, Request, Response

from app.core.config import Settings
from app.schemas.api import Health, Info, ModelInfo
from app.services.health import check_health

router = APIRouter(tags=["Сервис"])


@router.get("/info", summary="Назначение сервиса и настройки моделей")
async def info(request: Request) -> Info:
    settings: Settings = request.app.state.settings
    model = (
        settings.yandex_model
        if settings.llm_provider == "yandex"
        else settings.qwen_model
    )
    return Info(
        description="Проверка решений, подсказки и подбор задач профильного ЕГЭ по математике.",
        diagnosis=ModelInfo(
            name=model or "не задана", version=settings.llm_version or "не указана"
        ),
        retrieval=ModelInfo(name=settings.e5_model, version=settings.e5_revision),
    )


@router.get(
    "/health",
    summary="Готовность БД, каталога, диагностики и поиска",
    responses={503: {"model": Health, "description": "Сервис ещё не готов"}},
)
async def health(request: Request, response: Response) -> Health:
    result = await check_health(request.app.state.health_checks)
    if not all(result.model_dump().values()):
        response.status_code = 503
    return result
