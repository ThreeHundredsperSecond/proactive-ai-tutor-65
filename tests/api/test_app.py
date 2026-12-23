from fastapi.testclient import TestClient

from app.main import app


def test_api_docs() -> None:
    with TestClient(app) as client:
        assert client.get("/docs").status_code == 200
        assert client.get("/openapi.json").json()["info"]["title"] == app.title
