"""add Worker assignment issue details

Revision ID: e6f02c9a1d75
Revises: d0c74be81726
Create Date: 2026-12-22 14:32:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e6f02c9a1d75"
down_revision: str | Sequence[str] | None = "d0c74be81726"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "worker_assignments",
        sa.Column("issue_reported_at", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "worker_assignments",
        sa.Column("issue_description", sa.String(length=500)),
    )


def downgrade() -> None:
    op.drop_column("worker_assignments", "issue_description")
    op.drop_column("worker_assignments", "issue_reported_at")
