from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import CurrentUser, Database, jwt_key
from app.api.errors import APIException
from app.core.security import issue_token
from app.schemas.api import ApiError, Credentials, Token, User
from app.services.auth import authenticate, register_user

router = APIRouter(
    prefix="/auth",
    tags=["Авторизация"],
    responses={503: {"model": ApiError, "description": "БД или JWT недоступны"}},
)


@router.post(
    "/register",
    status_code=201,
    summary="Создать пользователя",
    responses={409: {"model": ApiError}, 422: {"model": ApiError}},
)
def register(credentials: Credentials, session: Database) -> User:
    user = register_user(session, credentials)
    if user is None:
        raise APIException(409, ApiError(code="username_taken", message="Имя занято."))
    return user


@router.post(
    "/token",
    summary="Получить JWT",
    responses={401: {"model": ApiError}, 422: {"model": ApiError}},
)
def login(
    credentials: Credentials,
    request: Request,
    key: Annotated[str, Depends(jwt_key)],
    session: Database,
) -> Token:
    """Скопируйте access_token в Authorize для доступа к защищённым маршрутам."""
    user = authenticate(session, credentials)
    if user is None:
        raise APIException(
            401, ApiError(code="unauthorized", message="Неверное имя или пароль.")
        )
    token = issue_token(user.user_id, key, request.app.state.settings.jwt_ttl_minutes)
    return Token(access_token=token, token_type="bearer")


@router.get(
    "/me",
    summary="Получить текущего пользователя",
    responses={401: {"model": ApiError}},
)
def me(user: CurrentUser) -> User:
    return user
