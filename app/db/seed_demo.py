"""Добавить отсутствующие демонстрационные карточки после миграций."""

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.session import database_engine
from app.db.tasks import TaskRecord, save_task_reference
from app.diagnosis.stand.catalog import CATALOG


def seed_demo(session: Session) -> int:
    added = 0
    for task_id, (title, reference) in CATALOG.items():
        statement = (
            insert(TaskRecord)
            .values(task_id=task_id, title=title, condition=reference.condition)
            .on_conflict_do_nothing(index_elements=[TaskRecord.task_id])
            .returning(TaskRecord.task_id)
        )
        if session.scalar(statement) is not None:
            save_task_reference(session, reference)
            added += 1
    return added


if __name__ == "__main__":
    engine = database_engine(Settings())
    try:
        with Session(engine) as session, session.begin():
            count = seed_demo(session)
        print(f"Добавлено демонстрационных задач: {count}")
    finally:
        engine.dispose()
