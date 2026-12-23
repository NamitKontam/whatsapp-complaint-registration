"""index pending WhatsApp status retention timestamps

Revision ID: ca71e9b60d42
Revises: f9a62c41d8e3
Create Date: 2026-12-22 19:56:00.000000

"""

from collections.abc import Sequence

from alembic import op

revision: str = "ca71e9b60d42"
down_revision: str | Sequence[str] | None = "f9a62c41d8e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_pending_whatsapp_status_received_at",
        "pending_whatsapp_statuses",
        ["received_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_pending_whatsapp_status_received_at",
        table_name="pending_whatsapp_statuses",
    )
