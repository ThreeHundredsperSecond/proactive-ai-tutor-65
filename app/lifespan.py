import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db.session import lifespan as database_lifespan
from app.diagnosis import ModelUnavailable, configured_service

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with database_lifespan(app):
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
                app.state.health_checks.pop("diagnosis", None)
                app.state.diagnosis = None
