import os
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.session import database_engine


@pytest.fixture(autouse=True)
def isolate_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Тесты не должны обращаться к БД из локального .env.
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("JWT_SECRET", raising=False)
    monkeypatch.delenv("RETRIEVAL_ENABLED", raising=False)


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


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Нужна отдельная PostgreSQL с миграциями в TEST_DATABASE_URL")
    monkeypatch.setenv("DATABASE_URL", url)
    engine = database_engine(Settings())
    try:
        # Внешняя транзакция изолирует данные даже при session.commit() в тесте.
        with engine.connect() as connection:
            transaction = connection.begin()
            with Session(connection, join_transaction_mode="create_savepoint") as db:
                yield db
            transaction.rollback()
    finally:
        engine.dispose()
