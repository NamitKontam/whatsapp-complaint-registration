"""create separate email outbox

Revision ID: e18f3a5b7c42
Revises: c6e8f4a1b293
Create Date: 2026-12-25

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e18f3a5b7c42"
down_revision: str | Sequence[str] | None = "c6e8f4a1b293"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

email_outbox_status = postgresql.ENUM(
    "PENDING",
    "PROCESSING",
    "RETRY_SCHEDULED",
    "SENT",
    "FAILED",
    "UNCERTAIN",
    name="email_outbox_status",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    email_outbox_status.create(bind, checkfirst=True)

    op.create_table(
        "email_outbox_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("recipient", sa.String(length=320), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "status",
            email_outbox_status,
            server_default=sa.text("'PENDING'"),
            nullable=False,
        ),
        sa.Column(
            "attempts",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claim_token", sa.Uuid(), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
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
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "attempts >= 0",
            name="ck_email_outbox_messages_attempts_nonnegative",
        ),
        sa.CheckConstraint(
            "(status = 'PROCESSING' AND claim_token IS NOT NULL AND "
            "lease_expires_at IS NOT NULL) OR "
            "(status <> 'PROCESSING' AND claim_token IS NULL AND "
            "lease_expires_at IS NULL)",
            name="ck_email_outbox_messages_processing_lease",
        ),
        sa.CheckConstraint(
            "status <> 'RETRY_SCHEDULED' OR next_attempt_at IS NOT NULL",
            name="ck_email_outbox_messages_retry_schedule",
        ),
        sa.CheckConstraint(
            "status <> 'SENT' OR sent_at IS NOT NULL",
            name="ck_email_outbox_messages_sent_timestamp",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "idempotency_key",
            name="uq_email_outbox_messages_idempotency_key",
        ),
    )
    op.create_index(
        "ix_email_outbox_messages_status_next_attempt_at",
        "email_outbox_messages",
        ["status", "next_attempt_at"],
    )
    op.create_index(
        "ix_email_outbox_messages_status_lease_expires_at",
        "email_outbox_messages",
        ["status", "lease_expires_at"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_email_outbox_rows = bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM email_outbox_messages)"
        )
    ).scalar_one()
    if has_email_outbox_rows:
        raise RuntimeError(
            "Cannot downgrade while email outbox messages exist; "
            "reconcile or remove email outbox rows first."
        )

    op.drop_index(
        "ix_email_outbox_messages_status_lease_expires_at",
        table_name="email_outbox_messages",
    )
    op.drop_index(
        "ix_email_outbox_messages_status_next_attempt_at",
        table_name="email_outbox_messages",
    )
    op.drop_table("email_outbox_messages")
    email_outbox_status.drop(bind, checkfirst=True)
