import os

import httpx

from .service import DiagnosisService, local_client


def configured_service() -> DiagnosisService:
    provider = os.getenv("LLM_PROVIDER", "local")
    if provider == "local":
        return DiagnosisService(local_client(), os.getenv("QWEN_MODEL", ""))
    if provider != "yandex":
        raise RuntimeError("LLM_PROVIDER должен быть local или yandex")
    folder, model, key = (os.getenv(k, "").strip() for k in (
        "YANDEX_FOLDER_ID", "YANDEX_MODEL", "YANDEX_API_KEY"))
    if not all((folder, model, key)) or "://" in model:
        raise RuntimeError("Нужны YANDEX_FOLDER_ID, YANDEX_MODEL без gpt:// и YANDEX_API_KEY")
    client = httpx.AsyncClient(base_url="https://ai.api.cloud.yandex.net/v1/",
                               headers={"Authorization": f"Api-Key {key}"}, trust_env=False)
    return DiagnosisService(client, f"gpt://{folder}/{model}", cloud=True)
