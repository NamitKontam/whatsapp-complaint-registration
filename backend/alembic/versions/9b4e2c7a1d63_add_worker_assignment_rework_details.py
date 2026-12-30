"""add Worker assignment rework details

Revision ID: 9b4e2c7a1d63
Revises: f0c4e7a59d21
Create Date: 2026-12-29 22:35:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "9b4e2c7a1d63"
down_revision: str | Sequence[str] | None = "f0c4e7a59d21"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "worker_assignments",
        sa.Column("rework_reason", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "worker_assignments",
        sa.Column(
            "rework_requested_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("worker_assignments", "rework_requested_at")
    op.drop_column("worker_assignments", "rework_reason")
