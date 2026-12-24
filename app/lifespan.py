import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db.session import lifespan as database_lifespan
from app.diagnosis import ModelUnavailable, configured_service
from app.services.retrieval import PracticeSearch

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with database_lifespan(app):
        app.state.retrieval = None
        if app.state.settings.retrieval_enabled and getattr(app.state, "engine", None):
            try:
                search = PracticeSearch(app.state.settings, app.state.engine)
                app.state.retrieval = search
                app.state.health_checks["retrieval"] = search.ready
            except (OSError, ValueError):
                logger.exception("Не удалось загрузить индекс E5")
        try:
            service = configured_service(app.state.settings)
        except ModelUnavailable:
            logger.warning("Проверьте настройки провайдера диагностики")
            yield
            return

        async with service.client:
            app.state.diagnosis = service
            app.state.health_checks["diagnosis"] = service.ready
            try:
                yield
            finally:
                app.state.health_checks.pop("retrieval", None)
                app.state.retrieval = None
                app.state.health_checks.pop("diagnosis", None)
                app.state.diagnosis = None
