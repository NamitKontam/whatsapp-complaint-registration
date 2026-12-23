"""add department snapshots to worker assignments

Revision ID: a18cd5742f6e
Revises: 73be4d9c2a16
Create Date: 2026-12-22 12:25:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a18cd5742f6e"
down_revision: str | Sequence[str] | None = "73be4d9c2a16"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "worker_assignments",
        sa.Column("department_id", sa.Uuid(), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE worker_assignments AS assignment
            SET department_id = complaint.department_id
            FROM complaints AS complaint
            WHERE assignment.complaint_id = complaint.id
            """
        )
    )
    has_unclassified_assignments = op.get_bind().execute(
        sa.text(
            "SELECT EXISTS ("
            "SELECT 1 FROM worker_assignments "
            "WHERE department_id IS NULL)"
        )
    ).scalar()
    if has_unclassified_assignments:
        raise RuntimeError(
            "Cannot backfill worker assignment departments because "
            "one or more complaints are unclassified"
        )

    op.alter_column(
        "worker_assignments",
        "department_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )
    op.create_foreign_key(
        "fk_worker_assignments_department_id_departments",
        "worker_assignments",
        "departments",
        ["department_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_worker_assignments_department_id",
        "worker_assignments",
        ["department_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_worker_assignments_department_id",
        table_name="worker_assignments",
    )
    op.drop_constraint(
        "fk_worker_assignments_department_id_departments",
        "worker_assignments",
        type_="foreignkey",
    )
    op.drop_column("worker_assignments", "department_id")
