"""add complaint status history source to WhatsApp outbox

Revision ID: f1d8a4c23b60
Revises: 2f6d9c1a4b83
Create Date: 2026-12-14

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f1d8a4c23b60"
down_revision: str | Sequence[str] | None = "2f6d9c1a4b83"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "outbound_whatsapp_messages",
        sa.Column("complaint_status_history_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_outbound_whatsapp_messages_complaint_status_history_id",
        "outbound_whatsapp_messages",
        "complaint_status_history",
        ["complaint_status_history_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_outbound_whatsapp_messages_complaint_status_history_id",
        "outbound_whatsapp_messages",
        ["complaint_status_history_id"],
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
        "CASE WHEN complaint_status_history_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_status_history_linked_outbox_rows = bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM outbound_whatsapp_messages "
            "WHERE complaint_status_history_id IS NOT NULL)"
        )
    ).scalar()
    if has_status_history_linked_outbox_rows:
        raise RuntimeError(
            "Cannot downgrade while outbound messages reference complaint status history"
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
    op.drop_index(
        "ix_outbound_whatsapp_messages_complaint_status_history_id",
        table_name="outbound_whatsapp_messages",
    )
    op.drop_constraint(
        "fk_outbound_whatsapp_messages_complaint_status_history_id",
        "outbound_whatsapp_messages",
        type_="foreignkey",
    )
    op.drop_column(
        "outbound_whatsapp_messages",
        "complaint_status_history_id",
    )
