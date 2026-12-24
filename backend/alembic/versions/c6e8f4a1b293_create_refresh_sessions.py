"""create refresh sessions

Revision ID: c6e8f4a1b293
Revises: a4d9f2c7b61e
Create Date: 2026-12-24 15:06:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c6e8f4a1b293"
down_revision: str | Sequence[str] | None = "a4d9f2c7b61e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "refresh_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("admin_id", sa.Uuid(), nullable=True),
        sa.Column("worker_id", sa.Uuid(), nullable=True),
        sa.Column("token_hash", sa.String(length=255), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("token_version", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "last_used_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("idle_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "absolute_expires_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replaced_by_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "(admin_id IS NOT NULL AND worker_id IS NULL) OR "
            "(admin_id IS NULL AND worker_id IS NOT NULL)",
            name="ck_refresh_sessions_exactly_one_account",
        ),
        sa.ForeignKeyConstraint(
            ["admin_id"],
            ["admins.id"],
            name="fk_refresh_sessions_admin_id_admins",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["worker_id"],
            ["workers.id"],
            name="fk_refresh_sessions_worker_id_workers",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["replaced_by_id"],
            ["refresh_sessions.id"],
            name="fk_refresh_sessions_replaced_by_id_refresh_sessions",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "token_hash",
            name="uq_refresh_sessions_token_hash",
        ),
    )
    op.create_index(
        "ix_refresh_sessions_admin_id",
        "refresh_sessions",
        ["admin_id"],
    )
    op.create_index(
        "ix_refresh_sessions_worker_id",
        "refresh_sessions",
        ["worker_id"],
    )
    op.create_index(
        "ix_refresh_sessions_family_id",
        "refresh_sessions",
        ["family_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_refresh_sessions_family_id",
        table_name="refresh_sessions",
    )
    op.drop_index(
        "ix_refresh_sessions_worker_id",
        table_name="refresh_sessions",
    )
    op.drop_index(
        "ix_refresh_sessions_admin_id",
        table_name="refresh_sessions",
    )
    op.drop_table("refresh_sessions")
