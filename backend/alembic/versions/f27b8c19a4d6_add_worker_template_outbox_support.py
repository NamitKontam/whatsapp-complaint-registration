"""add Worker template support to WhatsApp outbox

Revision ID: f27b8c19a4d6
Revises: e6f02c9a1d75
Create Date: 2026-12-22 15:25:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f27b8c19a4d6"
down_revision: str | Sequence[str] | None = "e6f02c9a1d75"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

outbound_message_type = postgresql.ENUM(
    "TEXT",
    "TEMPLATE",
    name="outbound_message_type",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    outbound_message_type.create(bind, checkfirst=True)

    op.add_column(
        "outbound_whatsapp_messages",
        sa.Column("worker_otp_challenge_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "outbound_whatsapp_messages",
        sa.Column(
            "message_type",
            outbound_message_type,
            server_default=sa.text("'TEXT'"),
            nullable=False,
        ),
    )
    op.add_column(
        "outbound_whatsapp_messages",
        sa.Column("template_name", sa.String(length=512), nullable=True),
    )
    op.add_column(
        "outbound_whatsapp_messages",
        sa.Column("template_language_code", sa.String(length=16), nullable=True),
    )
    op.alter_column(
        "outbound_whatsapp_messages",
        "body",
        existing_type=sa.Text(),
        nullable=True,
    )

    op.create_foreign_key(
        "fk_outbound_whatsapp_messages_worker_otp_challenge_id",
        "outbound_whatsapp_messages",
        "worker_otp_challenges",
        ["worker_otp_challenge_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_outbound_whatsapp_messages_worker_otp_challenge_id",
        "outbound_whatsapp_messages",
        ["worker_otp_challenge_id"],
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
        "(CASE WHEN inbound_message_id IS NOT NULL THEN 1 ELSE 0 END + "
        "CASE WHEN unsupported_inbound_message_id IS NOT NULL THEN 1 ELSE 0 END + "
        "CASE WHEN inbound_event_id IS NOT NULL THEN 1 ELSE 0 END + "
        "CASE WHEN complaint_status_history_id IS NOT NULL THEN 1 ELSE 0 END + "
        "CASE WHEN worker_otp_challenge_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
    )
    op.create_check_constraint(
        "ck_outbound_whatsapp_messages_message_content",
        "outbound_whatsapp_messages",
        "(message_type = 'TEXT' AND body IS NOT NULL AND "
        "template_name IS NULL AND template_language_code IS NULL) OR "
        "(message_type = 'TEMPLATE' AND body IS NULL AND "
        "(interactive_buttons IS NULL OR interactive_buttons::text = 'null') "
        "AND template_name IS NOT NULL AND "
        "template_name ~ '^[a-z0-9_]+$' AND length(template_name) <= 512 AND "
        "template_language_code IS NOT NULL AND "
        "template_language_code ~ '^[a-z]{2,3}(_[A-Z0-9]{2,4})?$')",
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_template_or_worker_messages = bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM outbound_whatsapp_messages "
            "WHERE message_type <> 'TEXT' "
            "OR worker_otp_challenge_id IS NOT NULL)"
        )
    ).scalar()
    if has_template_or_worker_messages:
        raise RuntimeError(
            "Cannot downgrade while Worker or template outbox rows exist"
        )

    op.drop_constraint(
        "ck_outbound_whatsapp_messages_message_content",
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
        "(CASE WHEN inbound_message_id IS NOT NULL THEN 1 ELSE 0 END + "
        "CASE WHEN unsupported_inbound_message_id IS NOT NULL THEN 1 ELSE 0 END + "
        "CASE WHEN inbound_event_id IS NOT NULL THEN 1 ELSE 0 END + "
        "CASE WHEN complaint_status_history_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
    )

    op.drop_index(
        "ix_outbound_whatsapp_messages_worker_otp_challenge_id",
        table_name="outbound_whatsapp_messages",
    )
    op.drop_constraint(
        "fk_outbound_whatsapp_messages_worker_otp_challenge_id",
        "outbound_whatsapp_messages",
        type_="foreignkey",
    )
    op.drop_column(
        "outbound_whatsapp_messages",
        "worker_otp_challenge_id",
    )
    op.drop_column("outbound_whatsapp_messages", "template_language_code")
    op.drop_column("outbound_whatsapp_messages", "template_name")
    op.alter_column(
        "outbound_whatsapp_messages",
        "body",
        existing_type=sa.Text(),
        nullable=False,
    )
    op.drop_column("outbound_whatsapp_messages", "message_type")
    outbound_message_type.drop(bind, checkfirst=True)
