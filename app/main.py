from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app.api import router
from app.api.errors import APIException, api_error
from app.core.config import Settings
from app.db.session import lifespan


def create_app() -> FastAPI:
    settings = Settings()
    app = FastAPI(title=settings.app_title, version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.health_checks = {}
    app.add_exception_handler(APIException, api_error)
    app.add_exception_handler(RequestValidationError, api_error)
    app.include_router(router)
    return app


app = create_app()
