"""secure Worker OTP delivery through the WhatsApp outbox

Revision ID: c9f3a7d1e6b2
Revises: f27b8c19a4d6
Create Date: 2026-12-22 15:41:30.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c9f3a7d1e6b2"
down_revision: str | Sequence[str] | None = "f27b8c19a4d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    op.add_column(
        "worker_otp_challenges",
        sa.Column("delivery_ciphertext", sa.LargeBinary(), nullable=True),
    )
    op.execute(
        "UPDATE worker_otp_challenges "
        "SET delivery_state = 'FAILED', "
        "superseded_at = CASE "
        "WHEN consumed_at IS NULL AND superseded_at IS NULL THEN now() "
        "ELSE superseded_at END"
    )
    op.execute(
        "ALTER TYPE worker_otp_delivery_state "
        "RENAME TO worker_otp_delivery_state_legacy"
    )
    new_delivery_state = postgresql.ENUM(
        "QUEUED",
        "SENDING",
        "API_ACCEPTED",
        "UNCERTAIN",
        "FAILED",
        name="worker_otp_delivery_state",
    )
    new_delivery_state.create(bind, checkfirst=True)
    op.execute(
        "ALTER TABLE worker_otp_challenges ALTER COLUMN delivery_state DROP DEFAULT"
    )
    op.execute(
        "ALTER TABLE worker_otp_challenges "
        "ALTER COLUMN delivery_state TYPE worker_otp_delivery_state "
        "USING delivery_state::text::worker_otp_delivery_state"
    )
    op.execute(
        "ALTER TABLE worker_otp_challenges "
        "ALTER COLUMN delivery_state SET DEFAULT 'QUEUED'"
    )
    op.execute("DROP TYPE worker_otp_delivery_state_legacy")


def downgrade() -> None:
    bind = op.get_bind()
    has_encrypted_material = bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM worker_otp_challenges "
            "WHERE delivery_ciphertext IS NOT NULL)"
        )
    ).scalar()
    if has_encrypted_material:
        raise RuntimeError(
            "Cannot downgrade while encrypted Worker OTP delivery material exists"
        )

    op.execute(
        "ALTER TABLE worker_otp_challenges ALTER COLUMN delivery_state DROP DEFAULT"
    )
    op.execute(
        "ALTER TYPE worker_otp_delivery_state "
        "RENAME TO worker_otp_delivery_state_current"
    )
    legacy_delivery_state = postgresql.ENUM(
        "PENDING",
        "DELIVERED",
        "FAILED",
        name="worker_otp_delivery_state",
    )
    legacy_delivery_state.create(bind, checkfirst=True)
    op.execute(
        "ALTER TABLE worker_otp_challenges "
        "ALTER COLUMN delivery_state TYPE worker_otp_delivery_state "
        "USING CASE delivery_state::text "
        "WHEN 'API_ACCEPTED' THEN 'DELIVERED'::worker_otp_delivery_state "
        "ELSE 'FAILED'::worker_otp_delivery_state END"
    )
    op.execute(
        "ALTER TABLE worker_otp_challenges "
        "ALTER COLUMN delivery_state SET DEFAULT 'PENDING'"
    )
    op.execute("DROP TYPE worker_otp_delivery_state_current")

    op.execute(
        "ALTER TABLE worker_otp_challenges "
        "DROP CONSTRAINT IF EXISTS "
        "ck_worker_otp_challenges_delivery_ciphertext_length"
    )
    op.drop_column("worker_otp_challenges", "delivery_ciphertext")
