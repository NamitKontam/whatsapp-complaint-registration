"""add WhatsApp profile name to users

Revision ID: 7a1b9c3d4e5f
Revises: 2c4edcd1c744
Create Date: 2026-12-15 17:05:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7a1b9c3d4e5f"
down_revision: str | Sequence[str] | None = "2c4edcd1c744"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("whatsapp_profile_name", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "whatsapp_profile_name")
