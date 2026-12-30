"""add Worker assignment action events

Revision ID: 5d3f1a9c8e72
Revises: 9b4e2c7a1d63
Create Date: 2026-12-30 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "5d3f1a9c8e72"
down_revision: str | Sequence[str] | None = "9b4e2c7a1d63"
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
    op.create_table(
        "worker_assignment_action_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("assignment_id", sa.Uuid(), nullable=False),
        sa.Column("worker_id", sa.Uuid(), nullable=False),
        sa.Column("action_type", worker_assignment_status, nullable=False),
        sa.Column("comments", sa.String(length=500), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["assignment_id"],
            ["worker_assignments.id"],
            name="fk_worker_assignment_action_events_assignment",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["worker_id"],
            ["workers.id"],
            name="fk_worker_assignment_action_events_worker",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_worker_assignment_action_events_assignment_id",
        "worker_assignment_action_events",
        ["assignment_id"],
    )
    op.create_index(
        "ix_worker_assignment_action_events_worker_id",
        "worker_assignment_action_events",
        ["worker_id"],
    )
    op.add_column(
        "worker_assignment_attachments",
        sa.Column("action_event_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_waa_action_event",
        "worker_assignment_attachments",
        "worker_assignment_action_events",
        ["action_event_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_worker_assignment_attachments_action_event_id",
        "worker_assignment_attachments",
        ["action_event_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_worker_assignment_attachments_action_event_id",
        table_name="worker_assignment_attachments",
    )
    op.drop_constraint(
        "fk_waa_action_event",
        "worker_assignment_attachments",
        type_="foreignkey",
    )
    op.drop_column("worker_assignment_attachments", "action_event_id")
    op.drop_index(
        "ix_worker_assignment_action_events_worker_id",
        table_name="worker_assignment_action_events",
    )
    op.drop_index(
        "ix_worker_assignment_action_events_assignment_id",
        table_name="worker_assignment_action_events",
    )
    op.drop_table("worker_assignment_action_events")
