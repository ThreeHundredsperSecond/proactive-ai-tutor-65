from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.errors import APIException
from app.core.config import Settings
from app.core.security import token_user_id
from app.db.users import UserRecord
from app.diagnosis import DiagnosisService, ModelUnavailable
from app.schemas.api import ApiError, User

bearer = HTTPBearer(auto_error=False, bearerFormat="JWT")


def get_session(request: Request) -> Iterator[Session]:
    engine = getattr(request.app.state, "engine", None)
    error = ApiError(code="storage_unavailable", message="База данных недоступна.")
    if engine is None:
        raise APIException(503, error)
    try:
        with Session(engine, expire_on_commit=False) as session:
            yield session
    except SQLAlchemyError as exc:
        raise APIException(503, error) from exc


def jwt_key(request: Request) -> str:
    settings: Settings = request.app.state.settings
    key = settings.jwt_secret.get_secret_value() if settings.jwt_secret else ""
    if len(key.strip().encode()) < 32:
        raise APIException(
            503, ApiError(code="auth_unavailable", message="JWT не настроен.")
        )
    return key


def get_user_id(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> int:
    if credentials:
        user_id = token_user_id(credentials.credentials, jwt_key(request))
        if user_id is not None:
            return user_id
    raise APIException(
        401, ApiError(code="unauthorized", message="Нужен действующий JWT.")
    )


Database = Annotated[Session, Depends(get_session)]


def get_current_user(
    user_id: Annotated[int, Depends(get_user_id)], session: Database
) -> User:
    record = session.get(UserRecord, user_id)
    if record is None:
        raise APIException(
            401, ApiError(code="unauthorized", message="Нужен действующий JWT.")
        )
    return User(user_id=record.id, username=record.username)


CurrentUser = Annotated[User, Depends(get_current_user)]


async def get_diagnosis(request: Request) -> DiagnosisService:
    service: DiagnosisService | None = request.app.state.diagnosis
    if service is None or (not service.model and not await service.ready()):
        raise ModelUnavailable()
    return service


Diagnosis = Annotated[DiagnosisService, Depends(get_diagnosis)]
