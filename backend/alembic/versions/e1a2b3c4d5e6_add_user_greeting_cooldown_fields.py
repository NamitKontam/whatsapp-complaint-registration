"""add user greeting cooldown fields

Revision ID: e1a2b3c4d5e6
Revises: d6f14a0e9c32
Create Date: 2026-12-08 16:45:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e1a2b3c4d5e6"
down_revision: str | None = "d6f14a0e9c32"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "session_state",
            sa.String(length=32),
            server_default="NEW",
            nullable=False,
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "last_greeted_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "updated_at")
    op.drop_column("users", "last_greeted_at")
    op.drop_column("users", "session_state")
