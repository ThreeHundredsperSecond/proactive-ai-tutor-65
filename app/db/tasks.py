from decimal import Decimal

from pydantic import ValidationError
from sqlalchemy import CheckConstraint, Numeric, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base
from app.diagnosis import TaskReference
from app.schemas.api import Task


# TODO: загрузить задания в PostgreSQL — https://github.com/ThreeHundredsperSecond/proactive-ai-tutor-65/issues/13
class TaskRecord(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint(
            "jsonb_typeof(reference_steps) = 'array' AND reference_steps <> '[]'::jsonb",
            name="ck_tasks_reference_steps",
        ),
    )

    task_id: Mapped[str] = mapped_column(primary_key=True)
    title: Mapped[str]
    condition: Mapped[str]
    # TODO: заполнить проверенные эталонные ответы — https://github.com/ThreeHundredsperSecond/proactive-ai-tutor-65/issues/14
    numeric_answer: Mapped[Decimal | None] = mapped_column(Numeric)
    reference_steps: Mapped[list[dict[str, str | None]] | None] = mapped_column(
        JSONB(none_as_null=True)
    )


_public_tasks = select(TaskRecord.task_id, TaskRecord.title, TaskRecord.condition)


def list_tasks(session: Session) -> list[Task]:
    rows = session.execute(_public_tasks.order_by(TaskRecord.task_id)).mappings()
    return [Task.model_validate(row) for row in rows]


def get_task(session: Session, task_id: str) -> Task | None:
    query = _public_tasks.where(TaskRecord.task_id == task_id)
    row = session.execute(query).mappings().one_or_none()
    return Task.model_validate(row) if row is not None else None


class TaskReferenceUnavailable(ValueError):
    """Задача есть в каталоге, но её эталон отсутствует или некорректен."""


def save_task_reference(session: Session, reference: TaskReference) -> None:
    """Заменить эталон для существующего условия в текущей транзакции."""
    record = session.get(TaskRecord, reference.task_id)
    if record is None:
        raise LookupError("Задача не найдена.")
    if record.condition != reference.condition:
        raise ValueError("Условие задачи не совпадает с эталоном.")
    record.reference_steps = [
        step.model_dump(exclude_none=True) for step in reference.steps
    ]
    # При загрузке только шагов сохраняем ранее проверенный числовой ответ.
    if "numeric_answer" in reference.model_fields_set:
        record.numeric_answer = reference.numeric_answer
    session.flush()


def get_task_reference(session: Session, task_id: str) -> TaskReference | None:
    record = session.get(TaskRecord, task_id)
    if record is None:
        return None
    if record.reference_steps is None:
        raise TaskReferenceUnavailable("Эталон ещё не заполнен.")
    try:
        return TaskReference.model_validate(
            {
                "task_id": record.task_id,
                "condition": record.condition,
                "steps": record.reference_steps,
                "numeric_answer": record.numeric_answer,
            }
        )
    except ValidationError as exc:
        raise TaskReferenceUnavailable("Некорректный эталон задачи.") from exc
