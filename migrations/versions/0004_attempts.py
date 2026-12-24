"""История проверок решений и связь повторных попыток."""

import sqlalchemy as sa
from alembic import op

revision = "0004_attempts"
down_revision = "0003_numeric_answer"


def upgrade() -> None:
    op.create_table(
        "attempts",
        sa.Column("attempt_id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("task_id", sa.String, sa.ForeignKey("tasks.task_id"), nullable=False),
        sa.Column("previous_attempt_id", sa.Integer),
        sa.Column("solution", sa.String, nullable=False),
        sa.Column("verdict", sa.String, nullable=False),
        sa.Column("action", sa.String, nullable=False),
        sa.Column("message", sa.String, nullable=False),
        sa.Column("first_error_step", sa.Integer),
        sa.Column("suggested_skill_id", sa.String),
        sa.Column("next_task_id", sa.String, sa.ForeignKey("tasks.task_id")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("duration_ms", sa.Float, nullable=False),
        sa.Column("diagnosis_model", sa.String, nullable=False),
        sa.Column("diagnosis_version", sa.String, nullable=False),
        sa.Column("prompt_version", sa.String, nullable=False),
        sa.Column("retrieval_model", sa.String),
        sa.Column("retrieval_revision", sa.String),
        sa.UniqueConstraint(
            "attempt_id", "user_id", "task_id", name="uq_attempt_owner_task"
        ),
        sa.ForeignKeyConstraint(
            ["previous_attempt_id", "user_id", "task_id"],
            ["attempts.attempt_id", "attempts.user_id", "attempts.task_id"],
            name="fk_attempt_previous",
        ),
        sa.CheckConstraint("previous_attempt_id < attempt_id", name="ck_attempt_order"),
        sa.CheckConstraint("first_error_step > 0", name="ck_attempt_step"),
        sa.CheckConstraint("next_task_id <> task_id", name="ck_attempt_next"),
        sa.CheckConstraint(
            "duration_ms >= 0 AND duration_ms < 'Infinity'", name="ck_attempt_duration"
        ),
        sa.CheckConstraint(
            "(verdict, action) IN (('incorrect', 'hint'), ('uncertain', 'clarify'), "
            "('correct', 'practice'), ('correct', 'complete')) "
            "AND (action = 'practice') = (next_task_id IS NOT NULL) "
            "AND (action = 'hint' OR (first_error_step IS NULL AND suggested_skill_id IS NULL))",
            name="ck_attempt_result",
        ),
    )
    op.create_index(
        "ix_attempts_user_created", "attempts", ["user_id", "created_at", "attempt_id"]
    )


def downgrade() -> None:
    op.drop_table("attempts")
