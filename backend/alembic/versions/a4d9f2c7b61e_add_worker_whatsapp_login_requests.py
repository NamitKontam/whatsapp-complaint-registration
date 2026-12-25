"""add Worker WhatsApp login requests and associate OTP challenges

Revision ID: a4d9f2c7b61e
Revises: 9d7c1a4b8e63
Create Date: 2026-12-24 10:55:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a4d9f2c7b61e"
down_revision: str | Sequence[str] | None = "9d7c1a4b8e63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


login_request_state = postgresql.ENUM(
    "PENDING",
    "CONFIRMED",
    "EXPIRED",
    "SUPERSEDED",
    name="worker_login_request_state",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    login_request_state.create(bind, checkfirst=True)
    op.create_table(
        "worker_login_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("worker_id", sa.Uuid(), nullable=False),
        sa.Column("request_code_digest", sa.String(length=64), nullable=False),
        sa.Column(
            "state",
            login_request_state,
            server_default=sa.text("'PENDING'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(request_code_digest) = 64",
            name="ck_worker_login_requests_digest_length",
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name="ck_worker_login_requests_expiry_after_creation",
        ),
        sa.CheckConstraint(
            "(state = 'CONFIRMED' AND confirmed_at IS NOT NULL) OR "
            "(state <> 'CONFIRMED' AND confirmed_at IS NULL)",
            name="ck_worker_login_requests_confirmation_state",
        ),
        sa.ForeignKeyConstraint(
            ["worker_id"],
            ["workers.id"],
            name="fk_worker_login_requests_worker_id_workers",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_worker_login_requests_pending_worker",
        "worker_login_requests",
        ["worker_id"],
        unique=True,
        postgresql_where=sa.text("state = 'PENDING'"),
    )
    op.create_index(
        "uq_worker_login_requests_request_code_digest",
        "worker_login_requests",
        ["request_code_digest"],
        unique=True,
    )
    op.create_index(
        "ix_worker_login_requests_worker_created_at",
        "worker_login_requests",
        ["worker_id", "created_at"],
    )
    op.create_index(
        "ix_worker_login_requests_expires_at",
        "worker_login_requests",
        ["expires_at"],
    )

    op.add_column(
        "worker_otp_challenges",
        sa.Column("login_request_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_worker_otp_challenges_login_request_id",
        "worker_otp_challenges",
        "worker_login_requests",
        ["login_request_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "uq_worker_otp_challenges_login_request_id",
        "worker_otp_challenges",
        ["login_request_id"],
        unique=True,
    )

    op.drop_constraint(
        "ck_outbox_worker_notifications_use_templates",
        "outbound_whatsapp_messages",
        type_="check",
    )
    op.create_check_constraint(
        "ck_outbox_worker_notifications_use_templates",
        "outbound_whatsapp_messages",
        "(worker_otp_challenge_id IS NULL OR "
        "message_type IN ('TEXT', 'TEMPLATE')) AND "
        "(worker_invitation_id IS NULL OR message_type = 'TEMPLATE')",
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_login_requests = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM worker_login_requests)")
    ).scalar()
    if has_login_requests:
        raise RuntimeError(
            "Cannot downgrade while Worker login requests exist"
        )

    has_linked_challenges = bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM worker_otp_challenges "
            "WHERE login_request_id IS NOT NULL)"
        )
    ).scalar()
    if has_linked_challenges:
        raise RuntimeError(
            "Cannot downgrade while OTP challenges reference login requests"
        )

    op.drop_constraint(
        "ck_outbox_worker_notifications_use_templates",
        "outbound_whatsapp_messages",
        type_="check",
    )
    op.create_check_constraint(
        "ck_outbox_worker_notifications_use_templates",
        "outbound_whatsapp_messages",
        "(worker_otp_challenge_id IS NULL OR message_type = 'TEMPLATE') AND "
        "(worker_invitation_id IS NULL OR message_type = 'TEMPLATE')",
    )
    op.drop_index(
        "uq_worker_otp_challenges_login_request_id",
        table_name="worker_otp_challenges",
    )
    op.drop_constraint(
        "fk_worker_otp_challenges_login_request_id",
        "worker_otp_challenges",
        type_="foreignkey",
    )
    op.drop_column("worker_otp_challenges", "login_request_id")

    op.drop_index(
        "ix_worker_login_requests_expires_at",
        table_name="worker_login_requests",
    )
    op.drop_index(
        "ix_worker_login_requests_worker_created_at",
        table_name="worker_login_requests",
    )
    op.drop_index(
        "uq_worker_login_requests_request_code_digest",
        table_name="worker_login_requests",
    )
    op.drop_index(
        "uq_worker_login_requests_pending_worker",
        table_name="worker_login_requests",
    )
    op.drop_table("worker_login_requests")
    login_request_state.drop(bind, checkfirst=True)