from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies import Diagnosis
from app.diagnosis import ModelUnavailable
from app.main import create_app


def app_with_probe() -> FastAPI:
    app = create_app()

    @app.get("/probe")
    async def probe(service: Diagnosis) -> bool:
        return service is app.state.diagnosis

    return app


def test_local_lifespan(model_http: AsyncMock) -> None:
    Path(".env").write_text(
        "QWEN_BASE_URL=http://local.test/v1/\nQWEN_TIMEOUT_SECONDS=17\n"
    )
    app = app_with_probe()
    with TestClient(app) as client:
        service = app.state.diagnosis
        assert service.timeout == 17
        assert not service.client.is_closed
        assert client.get("/info").json()["diagnosis"]["name"] == "не задана"
        model_http.assert_not_awaited()

        assert client.get("/probe").json() is True
        model_http.assert_not_awaited()
        model_http.return_value = httpx.Response(
            200, json={"data": [{"id": "/local/models/qwen"}]}
        )
        health = client.get("/health")
        assert health.status_code == 503  # БД и каталог ещё не подключены.
        assert health.json()["diagnosis"] is True
        request = model_http.call_args.args[0]
        assert request.method == "GET"
        assert request.url == "http://local.test/v1/models"
        assert "authorization" not in request.headers
        assert client.get("/info").json()["diagnosis"]["name"] == "qwen"
        assert service.model == "/local/models/qwen"
        assert client.get("/probe").json() is True
        assert model_http.await_count == 1
    assert service.client.is_closed
    assert app.state.diagnosis is None
    assert "diagnosis" not in app.state.health_checks


def test_yandex_lifespan(model_http: AsyncMock) -> None:
    Path(".env").write_text(
        "LLM_PROVIDER=yandex\nYANDEX_FOLDER_ID=folder\nYANDEX_MODEL=qwen\n"
        "YANDEX_API_KEY=test-key\nQWEN_TIMEOUT_SECONDS=24\n"
    )
    model_http.return_value = httpx.Response(
        200, json={"data": [{"id": "gpt://folder/qwen/latest"}]}
    )
    app = app_with_probe()
    with TestClient(app) as client:
        assert app.state.diagnosis.timeout == 24
        assert client.get("/probe").json() is True
        assert client.get("/info").json()["diagnosis"]["name"] == "qwen"
        model_http.assert_not_awaited()
        assert client.get("/health").json()["diagnosis"] is True
        request = model_http.call_args.args[0]
        assert request.url == "https://ai.api.cloud.yandex.net/v1/models"
        assert request.headers["authorization"] == "Api-Key test-key"


@pytest.mark.parametrize("key", ["", "некорректный ключ"])
def test_invalid_cloud_key(
    monkeypatch: pytest.MonkeyPatch, model_http: AsyncMock, key: str
) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "yandex")
    monkeypatch.setenv("YANDEX_FOLDER_ID", "folder")
    monkeypatch.setenv("YANDEX_MODEL", "qwen")
    monkeypatch.setenv("YANDEX_API_KEY", key)
    with TestClient(app_with_probe()) as client:
        assert client.get("/info").status_code == 200
        assert client.get("/health").json()["diagnosis"] is False
        response = client.get("/probe")
        assert response.status_code == 503
        assert response.json()["code"] == "model_unavailable"
    model_http.assert_not_awaited()


def test_model_error_hides_provider_details() -> None:
    app = create_app()

    @app.get("/failure")
    async def failure() -> None:
        raise ModelUnavailable("private provider details")

    with TestClient(app) as client:
        response = client.get("/failure")
        assert response.status_code == 503
        assert response.json()["code"] == "model_unavailable"
        assert "private" not in response.text
