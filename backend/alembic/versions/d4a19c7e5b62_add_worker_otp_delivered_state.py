"""add Worker OTP delivery-confirmed state

Revision ID: d4a19c7e5b62
Revises: c9f3a7d1e6b2
Create Date: 2026-12-22 16:40:00.000000

"""

from collections.abc import Sequence

from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "d4a19c7e5b62"
down_revision: str | Sequence[str] | None = "c9f3a7d1e6b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TYPE worker_otp_delivery_state "
        "ADD VALUE 'DELIVERED' AFTER 'API_ACCEPTED'"
    )


def downgrade() -> None:
    bind = op.get_bind()
    op.execute(
        "ALTER TABLE worker_otp_challenges ALTER COLUMN delivery_state DROP DEFAULT"
    )
    op.execute(
        "ALTER TYPE worker_otp_delivery_state "
        "RENAME TO worker_otp_delivery_state_with_delivered"
    )
    delivery_state = postgresql.ENUM(
        "QUEUED",
        "SENDING",
        "API_ACCEPTED",
        "UNCERTAIN",
        "FAILED",
        name="worker_otp_delivery_state",
    )
    delivery_state.create(bind, checkfirst=True)
    op.execute(
        "ALTER TABLE worker_otp_challenges "
        "ALTER COLUMN delivery_state TYPE worker_otp_delivery_state "
        "USING (CASE WHEN delivery_state::text = 'DELIVERED' "
        "THEN 'API_ACCEPTED' ELSE delivery_state::text END)"
        "::worker_otp_delivery_state"
    )
    op.execute(
        "ALTER TABLE worker_otp_challenges "
        "ALTER COLUMN delivery_state SET DEFAULT 'QUEUED'"
    )
    op.execute("DROP TYPE worker_otp_delivery_state_with_delivered")
