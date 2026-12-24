from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, select
from sqlalchemy.orm import Session

from app.db.attempts import AttemptRecord as Attempt
from app.schemas.api import History, HistoryQuery, Stats


def list_attempts(session: Session, user_id: int, query: HistoryQuery) -> History:
    filters = [Attempt.user_id == user_id]
    if query.task_id is not None:
        filters.append(Attempt.task_id == query.task_id)
    if query.verdict is not None:
        filters.append(Attempt.verdict == query.verdict)
    if query.date_from is not None:
        filters.append(Attempt.created_at >= query.date_from)
    if query.date_to is not None:
        filters.append(Attempt.created_at < query.date_to)

    total = (
        session.scalar(select(func.count()).select_from(Attempt).where(*filters)) or 0
    )
    if query.offset >= total:
        return History(items=[], total=total)

    page = (
        select(Attempt.attempt_id, Attempt.previous_attempt_id)
        .where(*filters)
        .order_by(Attempt.created_at.desc(), Attempt.attempt_id.desc())
        .limit(query.limit)
        .offset(query.offset)
        .cte("page")
    )
    # Ищем подсказки у предков всей страницы, включая шаги вне фильтра.
    chain = select(page.c.attempt_id, page.c.previous_attempt_id).cte(
        "chain", recursive=True
    )
    chain = chain.union_all(
        select(chain.c.attempt_id, Attempt.previous_attempt_id)
        .join(Attempt, Attempt.attempt_id == chain.c.previous_attempt_id)
        .where(Attempt.user_id == user_id, Attempt.action != "hint")
    )
    hinted = (
        select(chain.c.attempt_id)
        .join(Attempt, Attempt.attempt_id == chain.c.previous_attempt_id)
        .where(Attempt.user_id == user_id, Attempt.action == "hint")
    )
    rows = session.execute(
        select(Attempt, Attempt.attempt_id.in_(hinted))
        .join(page, page.c.attempt_id == Attempt.attempt_id)
        .order_by(Attempt.created_at.desc(), Attempt.attempt_id.desc())
    )
    return History(
        total=total,
        items=[record.to_attempt(session, after_hint=flag) for record, flag in rows],
    )


def clear_attempts(session: Session, user_id: int) -> int:
    result = cast(
        CursorResult[Any],
        session.execute(delete(Attempt).where(Attempt.user_id == user_id)),
    )
    return result.rowcount


def statistics(session: Session, user_id: int) -> Stats:
    duration = Attempt.duration_ms
    stmt = select(
        func.count().label("count"),
        func.avg(duration).label("mean_ms"),
        *(
            func.percentile_cont(p / 100).within_group(duration).label(f"p{p}_ms")
            for p in (50, 90, 95, 99)
        ),
    ).where(Attempt.user_id == user_id)
    return Stats.model_validate(session.execute(stmt).mappings().one())
