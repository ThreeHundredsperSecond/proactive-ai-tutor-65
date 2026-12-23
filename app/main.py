from fastapi import FastAPI

from app.api import router
from app.core.config import Settings


def create_app() -> FastAPI:
    settings = Settings()
    app = FastAPI(title=settings.app_title, version="0.1.0")
    app.state.settings = settings
    app.state.health_checks = {}
    app.include_router(router)
    return app


app = create_app()
