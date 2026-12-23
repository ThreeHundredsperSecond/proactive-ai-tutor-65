from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest


@pytest.fixture(autouse=True)
def isolate_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Тесты не должны обращаться к БД из локального .env.
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("JWT_SECRET", raising=False)


@pytest.fixture(autouse=True)
def model_http(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    # Даже /health не должен обращаться к провайдеру на машине разработчика.
    for key in (
        "LLM_PROVIDER",
        "QWEN_BASE_URL",
        "QWEN_MODEL",
        "QWEN_TIMEOUT_SECONDS",
        "YANDEX_FOLDER_ID",
        "YANDEX_MODEL",
        "YANDEX_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)
    send = AsyncMock(return_value=httpx.Response(503))
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    return send
