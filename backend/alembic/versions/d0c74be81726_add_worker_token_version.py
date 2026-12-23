"""add Worker token version for JWT revocation

Revision ID: d0c74be81726
Revises: bca730d85142
Create Date: 2026-12-22 14:18:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d0c74be81726"
down_revision: str | Sequence[str] | None = "bca730d85142"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "workers",
        sa.Column(
            "token_version",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("workers", "token_version")
