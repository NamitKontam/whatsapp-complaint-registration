"""add optional email to workers

Revision ID: 1a4e6f8b2c31
Revises: e18f3a5b7c42
Create Date: 2026-12-26 10:12:34

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "1a4e6f8b2c31"
down_revision: str | Sequence[str] | None = "e18f3a5b7c42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "workers",
        sa.Column("email", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("workers", "email")
