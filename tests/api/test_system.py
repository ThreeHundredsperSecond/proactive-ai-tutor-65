from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.mark.parametrize(("provider", "name"), [("local", "Qwen"), ("yandex", "cloud")])
def test_info(provider: str, name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv("QWEN_MODEL", "Qwen")
    monkeypatch.setenv("YANDEX_MODEL", "cloud")
    monkeypatch.setenv("LLM_VERSION", "v1")
    monkeypatch.setenv("E5_MODEL", "E5")
    monkeypatch.setenv("E5_REVISION", "v2")
    with TestClient(create_app()) as client:
        response = client.get("/info")

    assert response.status_code == 200
    data = response.json()
    assert data["description"]
    assert set(data) == {"description", "diagnosis", "retrieval"}
    assert data["diagnosis"] == {"name": name, "version": "v1"}
    assert data["retrieval"] == {"name": "E5", "version": "v2"}


def test_health_without_dependencies() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {
        "database": False,
        "catalog": False,
        "diagnosis": False,
        "retrieval": False,
    }


def test_health_tracks_each_dependency() -> None:
    app = create_app()
    names = ("database", "catalog", "diagnosis", "retrieval")
    checks = {name: AsyncMock(return_value=True) for name in names}
    with TestClient(app) as client:
        app.state.health_checks.update(checks)
        ready = client.get("/health")
        assert ready.status_code == 200
        assert ready.json() == dict.fromkeys(names, True)

        checks["database"].return_value = False
        checks["diagnosis"].side_effect = TimeoutError
        failed = client.get("/health")
        assert failed.status_code == 503
        assert failed.json() == {
            "database": False,
            "catalog": True,
            "diagnosis": False,
            "retrieval": True,
        }
