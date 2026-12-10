"""add inbound event source to WhatsApp outbox

Revision ID: 2f6d9c1a4b83
Revises: 990e6f5bdc4d
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "2f6d9c1a4b83"
down_revision: str | Sequence[str] | None = "990e6f5bdc4d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "outbound_whatsapp_messages",
        sa.Column("inbound_event_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_outbound_whatsapp_messages_inbound_event_id",
        "outbound_whatsapp_messages",
        "inbound_whatsapp_events",
        ["inbound_event_id"],
        ["id"],
    )
    op.create_index(
        "ix_outbound_whatsapp_messages_inbound_event_id",
        "outbound_whatsapp_messages",
        ["inbound_event_id"],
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
        "CASE WHEN inbound_event_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_event_linked_outbox_rows = bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM outbound_whatsapp_messages "
            "WHERE inbound_event_id IS NOT NULL)"
        )
    ).scalar()
    if has_event_linked_outbox_rows:
        raise RuntimeError(
            "Cannot downgrade while outbound messages reference inbound events"
        )

    op.drop_constraint(
        "ck_outbox_one_inbound_source",
        "outbound_whatsapp_messages",
        type_="check",
    )
    op.create_check_constraint(
        "ck_outbox_one_inbound_source",
        "outbound_whatsapp_messages",
        "(inbound_message_id IS NOT NULL AND "
        "unsupported_inbound_message_id IS NULL) OR "
        "(inbound_message_id IS NULL AND "
        "unsupported_inbound_message_id IS NOT NULL)",
    )
    op.drop_index(
        "ix_outbound_whatsapp_messages_inbound_event_id",
        table_name="outbound_whatsapp_messages",
    )
    op.drop_constraint(
        "fk_outbound_whatsapp_messages_inbound_event_id",
        "outbound_whatsapp_messages",
        type_="foreignkey",
    )
    op.drop_column("outbound_whatsapp_messages", "inbound_event_id")
