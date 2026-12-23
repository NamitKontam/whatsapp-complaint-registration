"""allow completed inbox payload tombstones

Revision ID: 9d7c1a4b8e63
Revises: ca71e9b60d42
Create Date: 2026-12-22

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "9d7c1a4b8e63"
down_revision: str | Sequence[str] | None = "ca71e9b60d42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COMPLETED_PAYLOAD_INDEX = "ix_inbound_whatsapp_events_completed_processed_at_id"


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
            f"{_COMPLETED_PAYLOAD_INDEX} "
            "ON inbound_whatsapp_events (processed_at, id) "
            "WHERE status = 'COMPLETED' AND processed_at IS NOT NULL"
        )

    op.alter_column(
        "inbound_whatsapp_events",
        "event_payload",
        existing_type=sa.JSON(),
        nullable=True,
    )
    op.create_check_constraint(
        "ck_inbound_whatsapp_events_payload_for_uncompleted",
        "inbound_whatsapp_events",
        "status = 'COMPLETED' OR event_payload IS NOT NULL",
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_tombstones = bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM inbound_whatsapp_events "
            "WHERE event_payload IS NULL)"
        )
    ).scalar()
    if has_tombstones:
        raise RuntimeError(
            "Cannot downgrade while completed inbox payload tombstones exist"
        )

    with op.get_context().autocommit_block():
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {_COMPLETED_PAYLOAD_INDEX}")

    op.drop_constraint(
        "ck_inbound_whatsapp_events_payload_for_uncompleted",
        "inbound_whatsapp_events",
        type_="check",
    )
    op.alter_column(
        "inbound_whatsapp_events",
        "event_payload",
        existing_type=sa.JSON(),
        nullable=False,
    )
