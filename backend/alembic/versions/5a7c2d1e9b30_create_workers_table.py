"""create workers table

Revision ID: 5a7c2d1e9b30
Revises: a6f1c29e8d43
Create Date: 2026-12-22 11:40:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "5a7c2d1e9b30"
down_revision: str | Sequence[str] | None = "a6f1c29e8d43"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "workers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("phone_number", sa.String(length=32), nullable=False),
        sa.Column("department_id", sa.Uuid(), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["departments.id"],
            name="fk_workers_department_id_departments",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_workers_department_id",
        "workers",
        ["department_id"],
        unique=False,
    )
    op.create_index(
        "ix_workers_phone_number",
        "workers",
        ["phone_number"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_workers_phone_number", table_name="workers")
    op.drop_index("ix_workers_department_id", table_name="workers")
    op.drop_table("workers")
