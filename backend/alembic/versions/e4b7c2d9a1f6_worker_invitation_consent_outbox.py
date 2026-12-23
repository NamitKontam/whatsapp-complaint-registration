"""add Worker invitation consent and outbox source

Revision ID: e4b7c2d9a1f6
Revises: d4a19c7e5b62
Create Date: 2026-12-22 17:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e4b7c2d9a1f6"
down_revision: str | Sequence[str] | None = "d4a19c7e5b62"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_OUTBOX_SOURCE_CHECK = (
    "(CASE WHEN inbound_message_id IS NOT NULL THEN 1 ELSE 0 END + "
    "CASE WHEN unsupported_inbound_message_id IS NOT NULL THEN 1 ELSE 0 END + "
    "CASE WHEN inbound_event_id IS NOT NULL THEN 1 ELSE 0 END + "
    "CASE WHEN complaint_status_history_id IS NOT NULL THEN 1 ELSE 0 END + "
    "CASE WHEN worker_otp_challenge_id IS NOT NULL THEN 1 ELSE 0 END + "
    "CASE WHEN worker_invitation_id IS NOT NULL THEN 1 ELSE 0 END) = 1"
)

_LEGACY_OUTBOX_SOURCE_CHECK = (
    "(CASE WHEN inbound_message_id IS NOT NULL THEN 1 ELSE 0 END + "
    "CASE WHEN unsupported_inbound_message_id IS NOT NULL THEN 1 ELSE 0 END + "
    "CASE WHEN inbound_event_id IS NOT NULL THEN 1 ELSE 0 END + "
    "CASE WHEN complaint_status_history_id IS NOT NULL THEN 1 ELSE 0 END + "
    "CASE WHEN worker_otp_challenge_id IS NOT NULL THEN 1 ELSE 0 END) = 1"
)


def upgrade() -> None:
    op.add_column(
        "workers",
        sa.Column(
            "whatsapp_notification_consent",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "workers",
        sa.Column(
            "whatsapp_notification_consent_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.add_column(
        "workers",
        sa.Column(
            "whatsapp_notification_consent_source",
            sa.String(length=100),
            nullable=True,
        ),
    )
    op.add_column(
        "workers",
        sa.Column(
            "whatsapp_notification_consent_revoked_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.create_check_constraint(
        "ck_workers_notification_consent_grant_metadata",
        "workers",
        "(NOT whatsapp_notification_consent OR "
        "(whatsapp_notification_consent_at IS NOT NULL AND "
        "whatsapp_notification_consent_source IS NOT NULL))",
    )

    op.create_table(
        "worker_invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("worker_id", sa.Uuid(), nullable=False),
        sa.Column("consent_granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consent_source", sa.String(length=100), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["worker_id"],
            ["workers.id"],
            name="fk_worker_invitations_worker_id_workers",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "worker_id",
            "consent_granted_at",
            name="uq_worker_invitations_worker_consent_grant",
        ),
    )

    op.add_column(
        "outbound_whatsapp_messages",
        sa.Column("worker_invitation_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_outbound_whatsapp_messages_worker_invitation_id",
        "outbound_whatsapp_messages",
        "worker_invitations",
        ["worker_invitation_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_outbound_whatsapp_messages_worker_invitation_id",
        "outbound_whatsapp_messages",
        ["worker_invitation_id"],
        unique=True,
    )

    op.drop_constraint(
        "ck_outbox_one_inbound_source",
        "outbound_whatsapp_messages",
        type_="check",
    )
    op.create_check_constraint(
        "ck_outbox_one_inbound_source",
        "outbound_whatsapp_messages",
        _OUTBOX_SOURCE_CHECK,
    )
    op.create_check_constraint(
        "ck_outbox_worker_notifications_use_templates",
        "outbound_whatsapp_messages",
        "(worker_otp_challenge_id IS NULL OR message_type = 'TEMPLATE') AND "
        "(worker_invitation_id IS NULL OR message_type = 'TEMPLATE')",
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "LOCK TABLE worker_invitations, outbound_whatsapp_messages "
            "IN ACCESS EXCLUSIVE MODE"
        )
    )
    has_invitation_data = bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM worker_invitations) "
            "OR EXISTS (SELECT 1 FROM outbound_whatsapp_messages "
            "WHERE worker_invitation_id IS NOT NULL)"
        )
    ).scalar_one()
    if has_invitation_data:
        raise RuntimeError(
            "Cannot downgrade Worker invitation migration while invitation "
            "data exists; reconcile invitation records and outbox messages "
            "before downgrading."
        )

    op.drop_constraint(
        "ck_outbox_worker_notifications_use_templates",
        "outbound_whatsapp_messages",
        type_="check",
    )
    op.drop_constraint(
        "ck_outbox_one_inbound_source",
        "outbound_whatsapp_messages",
        type_="check",
    )
    op.create_check_constraint(
        "ck_outbox_one_inbound_source",
        "outbound_whatsapp_messages",
        _LEGACY_OUTBOX_SOURCE_CHECK,
    )
    op.drop_index(
        "ix_outbound_whatsapp_messages_worker_invitation_id",
        table_name="outbound_whatsapp_messages",
    )
    op.drop_constraint(
        "fk_outbound_whatsapp_messages_worker_invitation_id",
        "outbound_whatsapp_messages",
        type_="foreignkey",
    )
    op.drop_column("outbound_whatsapp_messages", "worker_invitation_id")
    op.drop_table("worker_invitations")

    op.drop_constraint(
        "ck_workers_notification_consent_grant_metadata",
        "workers",
        type_="check",
    )
    op.drop_column("workers", "whatsapp_notification_consent_revoked_at")
    op.drop_column("workers", "whatsapp_notification_consent_source")
    op.drop_column("workers", "whatsapp_notification_consent_at")
    op.drop_column("workers", "whatsapp_notification_consent")
