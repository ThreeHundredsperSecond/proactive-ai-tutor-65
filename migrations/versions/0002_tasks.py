"""Публичные карточки задач."""

import sqlalchemy as sa
from alembic import op

revision = "0002_tasks"
down_revision = "0001_users"


def upgrade() -> None:
    op.create_table(
        "tasks",
        sa.Column("task_id", sa.String, primary_key=True),
        sa.Column("title", sa.String, nullable=False),
        sa.Column("condition", sa.String, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("tasks")
