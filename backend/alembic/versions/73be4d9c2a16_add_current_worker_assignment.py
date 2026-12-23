"""add current worker assignment tracking

Revision ID: 73be4d9c2a16
Revises: 6c3a9d8b2f10
Create Date: 2026-12-22 12:10:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "73be4d9c2a16"
down_revision: str | Sequence[str] | None = "6c3a9d8b2f10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "worker_assignments",
        sa.Column(
            "is_current",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=True,
        ),
    )
    op.execute(
        sa.text(
            """
            WITH ranked_assignments AS (
                SELECT
                    id,
                    row_number() OVER (
                        PARTITION BY complaint_id
                        ORDER BY assigned_at DESC, created_at DESC, id DESC
                    ) AS assignment_rank
                FROM worker_assignments
            )
            UPDATE worker_assignments AS assignment
            SET is_current = (ranked_assignments.assignment_rank = 1)
            FROM ranked_assignments
            WHERE assignment.id = ranked_assignments.id
            """
        )
    )
    op.alter_column(
        "worker_assignments",
        "is_current",
        existing_type=sa.Boolean(),
        existing_server_default=sa.text("true"),
        nullable=False,
    )
    op.create_index(
        "uq_worker_assignments_current_complaint",
        "worker_assignments",
        ["complaint_id"],
        unique=True,
        postgresql_where=sa.text("is_current = TRUE"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_worker_assignments_current_complaint",
        table_name="worker_assignments",
    )
    op.drop_column("worker_assignments", "is_current")
