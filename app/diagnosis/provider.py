import httpx

from app.core.config import Settings
from app.schemas.api import ModelInfo

from .service import DiagnosisService, ModelUnavailable


def diagnosis_info(settings: Settings, service: DiagnosisService | None) -> ModelInfo:
    """Имя и версия для /info и попыток без идентификатора облачного каталога."""
    if settings.llm_provider == "yandex":
        model = (settings.yandex_model or "").strip()
        if "://" in model:
            model = ""
    else:
        model = settings.qwen_model.strip()
        if not model and service:
            model = service.model.rsplit("/", 1)[-1]
    return ModelInfo(
        name=model or "не задана", version=settings.llm_version or "не указана"
    )


def configured_service(settings: Settings | None = None) -> DiagnosisService:
    settings = settings or Settings()
    timeout = settings.qwen_timeout_seconds
    if settings.llm_provider == "local":
        client = httpx.AsyncClient(
            base_url=str(settings.qwen_base_url), trust_env=False
        )
        return DiagnosisService(client, settings.qwen_model.strip(), timeout)

    folder = (settings.yandex_folder_id or "").strip()
    model = (settings.yandex_model or "").strip()
    key = (
        settings.yandex_api_key.get_secret_value().strip()
        if settings.yandex_api_key
        else ""
    )
    if (
        not folder
        or not model
        or "://" in model
        or not key
        or not key.isascii()
        or not key.isprintable()
    ):
        raise ModelUnavailable(
            "Нужны YANDEX_FOLDER_ID, YANDEX_MODEL без gpt:// и YANDEX_API_KEY"
        )
    client = httpx.AsyncClient(
        base_url="https://ai.api.cloud.yandex.net/v1/",
        headers={"Authorization": f"Api-Key {key}"},
        trust_env=False,
    )
    return DiagnosisService(client, f"gpt://{folder}/{model}", timeout, cloud=True)
