"""add admin token version

Revision ID: b7e91a4c26d3
Revises: e738b5a09c42
Create Date: 2026-12-16 12:20:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7e91a4c26d3"
down_revision: str | Sequence[str] | None = "e738b5a09c42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "admins",
        sa.Column(
            "token_version",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("admins", "token_version")
