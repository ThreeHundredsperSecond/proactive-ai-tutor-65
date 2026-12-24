"""Необязательный числовой ответ для диагностики."""

import sqlalchemy as sa
from alembic import op

revision = "0003_numeric_answer"
down_revision = "0002_tasks"


def upgrade() -> None:
    op.add_column("tasks", sa.Column("numeric_answer", sa.Numeric(), nullable=True))


def downgrade() -> None:
    op.drop_column("tasks", "numeric_answer")
