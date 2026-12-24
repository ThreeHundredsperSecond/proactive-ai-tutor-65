"""Хранение завершённых проверок и связей между попытками ученика."""

from datetime import datetime
from typing import Literal

from pydantic import TypeAdapter
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    exists,
    func,
    select,
)
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base
from app.schemas.api import Attempt, ForwardRequest, ForwardResponse, ModelInfo, Verdict

_response = TypeAdapter(ForwardResponse)


class AttemptRecord(Base):
    __tablename__ = "attempts"
    __table_args__ = (
        UniqueConstraint(
            "attempt_id", "user_id", "task_id", name="uq_attempt_owner_task"
        ),
        ForeignKeyConstraint(
            ["previous_attempt_id", "user_id", "task_id"],
            ["attempts.attempt_id", "attempts.user_id", "attempts.task_id"],
            name="fk_attempt_previous",
        ),
        CheckConstraint("previous_attempt_id < attempt_id", name="ck_attempt_order"),
        CheckConstraint("first_error_step > 0", name="ck_attempt_step"),
        CheckConstraint("next_task_id <> task_id", name="ck_attempt_next"),
        CheckConstraint(
            "duration_ms >= 0 AND duration_ms < 'Infinity'", name="ck_attempt_duration"
        ),
        CheckConstraint(
            "(verdict, action) IN (('incorrect', 'hint'), ('uncertain', 'clarify'), "
            "('correct', 'practice'), ('correct', 'complete')) "
            "AND (action = 'practice') = (next_task_id IS NOT NULL) "
            "AND (action = 'hint' OR (first_error_step IS NULL AND suggested_skill_id IS NULL))",
            name="ck_attempt_result",
        ),
        Index("ix_attempts_user_created", "user_id", "created_at", "attempt_id"),
    )

    attempt_id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.task_id"))
    previous_attempt_id: Mapped[int | None]
    solution: Mapped[str]
    verdict: Mapped[str]
    action: Mapped[str]
    message: Mapped[str]
    first_error_step: Mapped[int | None]
    suggested_skill_id: Mapped[str | None]
    next_task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.task_id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    duration_ms: Mapped[float]
    diagnosis_model: Mapped[str]
    diagnosis_version: Mapped[str]
    prompt_version: Mapped[str]
    retrieval_model: Mapped[str | None]
    retrieval_revision: Mapped[str | None]

    def to_attempt(
        self, session: Session, *, after_hint: bool | None = None
    ) -> Attempt:
        return Attempt(
            request=ForwardRequest.model_validate(self, from_attributes=True),
            result=_response.validate_python(self, from_attributes=True),
            after_hint=(
                _had_hint(session, self.previous_attempt_id)
                if after_hint is None
                else after_hint
            ),
            created_at=self.created_at,
            duration_ms=self.duration_ms,
        )


def _had_hint(session: Session, previous_id: int | None) -> bool:
    """Проверить только предков текущей попытки одним запросом."""
    if previous_id is None:
        return False
    steps = select(AttemptRecord.previous_attempt_id, AttemptRecord.action)
    chain = steps.where(AttemptRecord.attempt_id == previous_id).cte(recursive=True)
    chain = chain.union_all(
        steps.join(chain, AttemptRecord.attempt_id == chain.c.previous_attempt_id)
    )
    return bool(session.scalar(select(exists().where(chain.c.action == "hint"))))


def latest_skill(session: Session, user_id: int, previous_id: int | None) -> str | None:
    if previous_id is None:
        return None
    fields = select(
        AttemptRecord.attempt_id,
        AttemptRecord.previous_attempt_id,
        AttemptRecord.suggested_skill_id,
        AttemptRecord.action,
    ).where(AttemptRecord.user_id == user_id)
    chain = fields.where(AttemptRecord.attempt_id == previous_id).cte(recursive=True)
    chain = chain.union_all(
        fields.join(chain, AttemptRecord.attempt_id == chain.c.previous_attempt_id)
    )
    # The DB enforces previous_attempt_id < attempt_id.
    return session.scalar(
        select(chain.c.suggested_skill_id)
        .where(chain.c.action == "hint", chain.c.suggested_skill_id.is_not(None))
        .order_by(chain.c.attempt_id.desc())
        .limit(1)
    )


class AttemptLinkError(ValueError):
    def __init__(
        self, code: Literal["attempt_not_found", "forbidden", "task_mismatch"]
    ):
        self.code = code
        super().__init__(code)


def get_previous_attempt(
    session: Session, *, user_id: int, request: ForwardRequest
) -> AttemptRecord | None:
    if request.previous_attempt_id is None:
        return None
    previous = session.get(AttemptRecord, request.previous_attempt_id)
    if previous is None:
        raise AttemptLinkError("attempt_not_found")
    if previous.user_id != user_id:
        raise AttemptLinkError("forbidden")
    if previous.task_id != request.task_id:
        raise AttemptLinkError("task_mismatch")
    return previous


def get_attempt(session: Session, *, user_id: int, attempt_id: int) -> Attempt | None:
    record = session.scalar(
        select(AttemptRecord).where(
            AttemptRecord.user_id == user_id, AttemptRecord.attempt_id == attempt_id
        )
    )
    return record.to_attempt(session) if record else None


def add_attempt(
    session: Session,
    *,
    user_id: int,
    request: ForwardRequest,
    verdict: Verdict,
    action: Literal["hint", "clarify", "practice", "complete"],
    message: str,
    duration_ms: float,
    diagnosis: ModelInfo,
    prompt_version: str,
    first_error_step: int | None = None,
    suggested_skill_id: str | None = None,
    next_task_id: str | None = None,
    retrieval: ModelInfo | None = None,
) -> Attempt:
    """Получить ID через flush. Транзакцию подтверждает вызывающий сервис."""
    get_previous_attempt(session, user_id=user_id, request=request)
    record = AttemptRecord(
        user_id=user_id,
        task_id=request.task_id,
        solution=request.solution,
        previous_attempt_id=request.previous_attempt_id,
        verdict=verdict,
        action=action,
        message=message,
        first_error_step=first_error_step,
        suggested_skill_id=suggested_skill_id,
        next_task_id=next_task_id,
        duration_ms=duration_ms,
        diagnosis_model=diagnosis.name,
        diagnosis_version=diagnosis.version,
        prompt_version=prompt_version,
        retrieval_model=retrieval.name if retrieval else None,
        retrieval_revision=retrieval.version if retrieval else None,
    )
    session.add(record)
    session.flush()
    return record.to_attempt(session)
