"""drop redundant users.name column

Revision ID: e738b5a09c42
Revises: 7a1b9c3d4e5f
Create Date: 2026-12-16 07:18:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e738b5a09c42"
down_revision: str | Sequence[str] | None = "7a1b9c3d4e5f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("users", "name")


def downgrade() -> None:
    op.add_column(
        "users",
        sa.Column("name", sa.String(length=255), nullable=True),
    )
