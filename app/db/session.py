import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.engine import make_url

from app.core.config import Settings
from app.db.attempts import AttemptRecord
from app.db.tasks import TaskRecord
from app.db.users import UserRecord


def database_engine(settings: Settings) -> Engine:
    if not settings.database_url:
        raise ValueError("Укажите DATABASE_URL для PostgreSQL")
    url = make_url(settings.database_url.get_secret_value())
    if url.drivername not in {"postgresql", "postgresql+psycopg"}:
        raise ValueError("DATABASE_URL должен указывать на PostgreSQL")
    return create_engine(
        url.set(drivername="postgresql+psycopg"),
        hide_parameters=True,
        connect_args={"connect_timeout": 3},
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    if not settings.database_url:
        yield
        return

    engine = database_engine(settings)

    def check_database() -> bool:
        with engine.connect() as connection:
            connection.execute(select(UserRecord.id).limit(1))
            connection.execute(select(AttemptRecord.attempt_id).limit(1))
        return True

    def check_catalog() -> bool:
        with engine.connect() as connection:
            return connection.scalar(select(TaskRecord.task_id).limit(1)) is not None

    try:
        app.state.engine = engine
        app.state.health_checks["database"] = lambda: asyncio.to_thread(check_database)
        app.state.health_checks["catalog"] = lambda: asyncio.to_thread(check_catalog)
        yield
    finally:
        app.state.health_checks.pop("database", None)
        app.state.health_checks.pop("catalog", None)
        app.state.engine = None
        engine.dispose()
