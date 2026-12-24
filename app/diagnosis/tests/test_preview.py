import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.diagnosis.service import DiagnosisService
from app.diagnosis.stand import preview


def test_cloud_configuration(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LLM_PROVIDER", "yandex")
    monkeypatch.delenv("YANDEX_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        preview.configured_service()
    monkeypatch.setenv("YANDEX_API_KEY", "dummy")
    monkeypatch.setenv("YANDEX_FOLDER_ID", "folder")
    monkeypatch.setenv("YANDEX_MODEL", "test/latest")
    seen = []

    def respond(request):
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "gpt://folder/test/latest"}]})
        assert request.url == "https://ai.api.cloud.yandex.net/v1/chat/completions"
        assert request.headers["authorization"] == "Api-Key dummy"
        body = json.loads(request.content)
        assert body["model"] == "gpt://folder/test/latest"
        assert "chat_template_kwargs" not in body
        seen.append(body)
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps({"verdict": "correct", "quote": None, "reference_id": None})}}]})

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(respond), **kw))
    with TestClient(preview.app) as client:
        assert client.get("/health").status_code == 200
        client.app.state.service.model = "gpt://folder/test"
        assert client.get("/health").status_code == 200
        client.app.state.service.model = "gpt://folder/other"
        assert client.get("/health").status_code == 503
        client.app.state.service.model = "gpt://folder/test/latest"
        assert client.get("/info").json()["provider"] == "yandex"
        assert "dummy" not in client.get("/info").text
        assert not seen
        assert client.post("/forward", json={"task_id": "demo-01", "solution": "3x=15, x=5"}).json()["action"] == "complete"
        assert len(seen) == 1


def test_local_preview(monkeypatch):
    def respond(request):
        if request.url.path == "/models":
            return httpx.Response(200, json={"data": [{"id": "test"}]})
        return httpx.Response(503)

    def fake():
        return DiagnosisService(httpx.AsyncClient(base_url="http://local/", transport=httpx.MockTransport(respond)), "")

    monkeypatch.setattr(preview, "configured_service", fake)
    with TestClient(preview.app) as client:
        assert client.get("/docs").status_code == 200
        assert client.get("/health").status_code == 200
        assert client.get("/info").json()["model"] == "test"
        assert len(client.get("/tasks").json()) == len(preview.CATALOG)
        assert "steps" not in client.get("/tasks/demo-01").json()
        assert client.post("/forward", json={}).status_code == 422
        data = {"task_id": "demo-01", "solution": "x=5"}
        assert client.post("/forward", json={**data, "previous_attempt_id": 8}).status_code == 404
        response = client.post("/forward", json=data)
        assert response.status_code == 503
        assert response.json()["detail"] == "model_unavailable"
        assert "diagnosis;dur=" in response.headers["server-timing"]
        assert not preview.app.state.attempts
