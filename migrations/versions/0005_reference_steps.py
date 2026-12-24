"""Упорядоченные шаги эталонного решения в карточке задачи."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005_reference_steps"
down_revision = "0004_attempts"


def upgrade() -> None:
    op.add_column(
        "tasks", sa.Column("reference_steps", JSONB(none_as_null=True), nullable=True)
    )
    op.create_check_constraint(
        "ck_tasks_reference_steps",
        "tasks",
        "jsonb_typeof(reference_steps) = 'array' AND reference_steps <> '[]'::jsonb",
    )


def downgrade() -> None:
    op.drop_constraint("ck_tasks_reference_steps", "tasks", type_="check")
    op.drop_column("tasks", "reference_steps")
