"""create worker OTP challenge and rate limit tables

Revision ID: bca730d85142
Revises: a18cd5742f6e
Create Date: 2026-12-22 13:15:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "bca730d85142"
down_revision: str | Sequence[str] | None = "a18cd5742f6e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

worker_otp_purpose = postgresql.ENUM(
    "LOGIN",
    name="worker_otp_purpose",
    create_type=False,
)
worker_otp_delivery_state = postgresql.ENUM(
    "PENDING",
    "DELIVERED",
    "FAILED",
    name="worker_otp_delivery_state",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    worker_otp_purpose.create(bind, checkfirst=True)
    worker_otp_delivery_state.create(bind, checkfirst=True)

    op.create_table(
        "worker_otp_challenges",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("worker_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", worker_otp_purpose, nullable=False),
        sa.Column("otp_digest", sa.String(length=64), nullable=False),
        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "failed_attempt_count",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column(
            "consumed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "superseded_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "delivery_state",
            worker_otp_delivery_state,
            server_default=sa.text("'PENDING'"),
            nullable=False,
        ),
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
        sa.CheckConstraint(
            "failed_attempt_count >= 0",
            name="ck_worker_otp_challenges_failed_attempt_count_nonnegative",
        ),
        sa.CheckConstraint(
            "max_attempts > 0",
            name="ck_worker_otp_challenges_max_attempts_positive",
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name="ck_worker_otp_challenges_expiry_after_creation",
        ),
        sa.CheckConstraint(
            "length(otp_digest) = 64",
            name="ck_worker_otp_challenges_digest_length",
        ),
        sa.CheckConstraint(
            "failed_attempt_count <= max_attempts",
            name="ck_worker_otp_challenges_attempts_within_limit",
        ),
        sa.ForeignKeyConstraint(
            ["worker_id"],
            ["workers.id"],
            name="fk_worker_otp_challenges_worker_id_workers",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_worker_otp_challenges_active_worker_purpose",
        "worker_otp_challenges",
        ["worker_id", "purpose"],
        unique=True,
        postgresql_where=sa.text(
            "consumed_at IS NULL AND superseded_at IS NULL"
        ),
    )
    op.create_index(
        "ix_worker_otp_challenges_worker_created_at",
        "worker_otp_challenges",
        ["worker_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_worker_otp_challenges_expires_at",
        "worker_otp_challenges",
        ["expires_at"],
        unique=False,
    )

    op.create_table(
        "worker_otp_rate_limit_buckets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("key_digest", sa.String(length=64), nullable=False),
        sa.Column(
            "request_count",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
        sa.Column(
            "window_started_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "window_expires_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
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
        sa.CheckConstraint(
            "scope IN ('REQUEST_PHONE', 'REQUEST_IP', "
            "'VERIFY_PHONE', 'VERIFY_IP')",
            name="ck_worker_otp_rate_limit_scope",
        ),
        sa.CheckConstraint(
            "request_count > 0",
            name="ck_worker_otp_rate_limit_request_count_positive",
        ),
        sa.CheckConstraint(
            "length(key_digest) = 64",
            name="ck_worker_otp_rate_limit_key_digest_length",
        ),
        sa.CheckConstraint(
            "window_expires_at > window_started_at",
            name="ck_worker_otp_rate_limit_window",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "scope",
            "key_digest",
            name="uq_worker_otp_rate_limit_scope_key",
        ),
    )
    op.create_index(
        "ix_worker_otp_rate_limit_window_expires_at",
        "worker_otp_rate_limit_buckets",
        ["window_expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_worker_otp_rate_limit_window_expires_at",
        table_name="worker_otp_rate_limit_buckets",
    )
    op.drop_table("worker_otp_rate_limit_buckets")

    op.drop_index(
        "ix_worker_otp_challenges_expires_at",
        table_name="worker_otp_challenges",
    )
    op.drop_index(
        "ix_worker_otp_challenges_worker_created_at",
        table_name="worker_otp_challenges",
    )
    op.drop_index(
        "uq_worker_otp_challenges_active_worker_purpose",
        table_name="worker_otp_challenges",
    )
    op.drop_table("worker_otp_challenges")
    worker_otp_delivery_state.drop(op.get_bind(), checkfirst=True)
    worker_otp_purpose.drop(op.get_bind(), checkfirst=True)
