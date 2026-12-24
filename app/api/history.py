from typing import Annotated

from fastapi import APIRouter, Query

from app.api.dependencies import CurrentUser, Database
from app.db import history
from app.schemas.api import ApiError, Deleted, History, HistoryQuery, Stats

router = APIRouter(
    tags=["История и статистика"],
    responses={401: {"model": ApiError}, 503: {"model": ApiError}},
)


@router.get(
    "/history",
    summary="Мои попытки от новых к старым",
    responses={422: {"model": ApiError}},
)
def list_history(
    user: CurrentUser, session: Database, query: Annotated[HistoryQuery, Query()]
) -> History:
    """date_from включительно, date_to исключительно. total учитывает все страницы."""
    return history.list_attempts(session, user.user_id, query)


@router.delete("/history", summary="Удалить все мои попытки")
def clear_history(user: CurrentUser, session: Database) -> Deleted:
    """Удаляет всю историю текущего пользователя, включая связанные попытки."""
    deleted = history.clear_attempts(session, user.user_id)
    session.commit()
    return Deleted(deleted=deleted)


@router.get("/stats", summary="Число моих проверок и время ответа в миллисекундах")
def get_stats(user: CurrentUser, session: Database) -> Stats:
    """Учитываются все сохранённые попытки. При пустой истории времена равны null."""
    return history.statistics(session, user.user_id)
