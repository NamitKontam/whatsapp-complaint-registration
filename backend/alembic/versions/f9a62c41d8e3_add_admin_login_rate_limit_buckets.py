"""add persistent Admin login rate-limit buckets

Revision ID: f9a62c41d8e3
Revises: e4b7c2d9a1f6
Create Date: 2026-12-22 18:50:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f9a62c41d8e3"
down_revision: str | Sequence[str] | None = "e4b7c2d9a1f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "admin_login_rate_limit_buckets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("key_digest", sa.String(length=64), nullable=False),
        sa.Column(
            "failure_count",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "scope IN ('IP', 'ACCOUNT_IP')",
            name="ck_admin_login_rate_limit_scope",
        ),
        sa.CheckConstraint(
            "failure_count > 0",
            name="ck_admin_login_rate_limit_failure_count_positive",
        ),
        sa.CheckConstraint(
            "length(key_digest) = 64",
            name="ck_admin_login_rate_limit_key_digest_length",
        ),
        sa.CheckConstraint(
            "window_expires_at > window_started_at",
            name="ck_admin_login_rate_limit_window",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "scope",
            "key_digest",
            name="uq_admin_login_rate_limit_scope_key",
        ),
    )
    op.create_index(
        "ix_admin_login_rate_limit_window_expires_at",
        "admin_login_rate_limit_buckets",
        ["window_expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_admin_login_rate_limit_window_expires_at",
        table_name="admin_login_rate_limit_buckets",
    )
    op.drop_table("admin_login_rate_limit_buckets")
