from decimal import Decimal

from sqlalchemy import Numeric, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base
from app.schemas.api import Task


# TODO: загрузить задания в PostgreSQL — https://github.com/ThreeHundredsperSecond/proactive-ai-tutor-65/issues/13
class TaskRecord(Base):
    __tablename__ = "tasks"

    task_id: Mapped[str] = mapped_column(primary_key=True)
    title: Mapped[str]
    condition: Mapped[str]
    # TODO: заполнить проверенные эталонные ответы — https://github.com/ThreeHundredsperSecond/proactive-ai-tutor-65/issues/14
    numeric_answer: Mapped[Decimal | None] = mapped_column(Numeric)


def list_tasks(session: Session) -> list[Task]:
    records = session.scalars(select(TaskRecord).order_by(TaskRecord.task_id))
    return [Task.model_validate(row, from_attributes=True) for row in records]


def get_task(session: Session, task_id: str) -> Task | None:
    record = session.get(TaskRecord, task_id)
    if record is None:
        return None
    return Task.model_validate(record, from_attributes=True)
