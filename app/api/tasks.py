from fastapi import APIRouter, Depends, Path

from app.api.dependencies import Database, get_current_user
from app.api.errors import APIException
from app.db import tasks
from app.schemas.api import ApiError, Task

router = APIRouter(
    prefix="/tasks",
    tags=["Задачи"],
    dependencies=[Depends(get_current_user)],
    responses={401: {"model": ApiError}, 503: {"model": ApiError}},
)


@router.get("", summary="Получить список задач")
def list_tasks(session: Database) -> list[Task]:
    return tasks.list_tasks(session)


@router.get(
    "/{id}", summary="Получить задачу по ID", responses={404: {"model": ApiError}}
)
def get_task(session: Database, task_id: str = Path(alias="id")) -> Task:
    task = tasks.get_task(session, task_id)
    if task is None:
        raise APIException(
            404, ApiError(code="task_not_found", message="Задача не найдена.")
        )
    return task
