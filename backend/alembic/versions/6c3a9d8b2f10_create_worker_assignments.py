"""create worker assignments

Revision ID: 6c3a9d8b2f10
Revises: 5a7c2d1e9b30
Create Date: 2026-12-22 12:05:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "6c3a9d8b2f10"
down_revision: str | Sequence[str] | None = "5a7c2d1e9b30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

worker_assignment_status = postgresql.ENUM(
    "ASSIGNED",
    "ACCEPTED",
    "IN_PROGRESS",
    "WORK_COMPLETED",
    "ISSUE_REPORTED",
    "NEEDS_REWORK",
    name="worker_assignment_status",
    create_type=False,
)


def upgrade() -> None:
    worker_assignment_status.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "worker_assignments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("complaint_id", sa.Uuid(), nullable=False),
        sa.Column("worker_id", sa.Uuid(), nullable=False),
        sa.Column("assigned_by_admin_id", sa.Uuid(), nullable=False),
        sa.Column("status", worker_assignment_status, nullable=False),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by_admin_id"],
            ["admins.id"],
            name="fk_worker_assignments_assigned_by_admin_id_admins",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["complaint_id"],
            ["complaints.id"],
            name="fk_worker_assignments_complaint_id_complaints",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["worker_id"],
            ["workers.id"],
            name="fk_worker_assignments_worker_id_workers",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_worker_assignments_complaint_id",
        "worker_assignments",
        ["complaint_id"],
        unique=False,
    )
    op.create_index(
        "ix_worker_assignments_worker_id",
        "worker_assignments",
        ["worker_id"],
        unique=False,
    )
    op.create_index(
        "ix_worker_assignments_status",
        "worker_assignments",
        ["status"],
        unique=False,
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "LOCK TABLE worker_assignments IN ACCESS EXCLUSIVE MODE"
        )
    )
    has_assignments = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM worker_assignments)")
    ).scalar()
    if has_assignments:
        raise RuntimeError(
            "Cannot downgrade while worker assignment records exist"
        )

    op.drop_index(
        "ix_worker_assignments_status",
        table_name="worker_assignments",
    )
    op.drop_index(
        "ix_worker_assignments_worker_id",
        table_name="worker_assignments",
    )
    op.drop_index(
        "ix_worker_assignments_complaint_id",
        table_name="worker_assignments",
    )
    op.drop_table("worker_assignments")
    worker_assignment_status.drop(bind, checkfirst=True)
