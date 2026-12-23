from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.diagnosis import ModelUnavailable
from app.schemas.api import ApiError


class APIException(Exception):
    def __init__(self, status: int, error: ApiError):
        self.status = status
        self.error = error


async def api_error(request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, ModelUnavailable):
        error = ApiError(
            code="model_unavailable", message="Модель диагностики недоступна."
        )
        return JSONResponse(error.model_dump(), status_code=503)
    if isinstance(exc, RequestValidationError):
        # Не возвращаем введённый пароль вместе с сообщением валидации.
        error = ApiError(code="validation_error", message="Проверьте поля запроса.")
        return JSONResponse(error.model_dump(), status_code=422)
    if isinstance(exc, APIException):
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        return JSONResponse(
            exc.error.model_dump(), status_code=exc.status, headers=headers
        )
    raise exc
