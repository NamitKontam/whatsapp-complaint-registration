"""add department and category models

Revision ID: d390c7a6e21f
Revises: b7e91a4c26d3
Create Date: 2026-12-21 11:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d390c7a6e21f"
down_revision: str | Sequence[str] | None = "b7e91a4c26d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "departments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_departments_name_lower",
        "departments",
        [sa.text("lower(name)")],
        unique=True,
    )

    op.create_table(
        "complaint_categories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("slug", sa.String(length=100), nullable=False),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )

    op.create_table(
        "department_categories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("department_id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["complaint_categories.id"],
            name=(
                "fk_department_categories_category_id_"
                "complaint_categories"
            ),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["departments.id"],
            name="fk_department_categories_department_id_departments",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "department_id",
            "category_id",
            name="uq_department_categories_department_category",
        ),
    )
    op.create_index(
        "ix_department_categories_category_id",
        "department_categories",
        ["category_id"],
        unique=False,
    )

    op.create_table(
        "department_memberships",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("department_id", sa.Uuid(), nullable=False),
        sa.Column("admin_id", sa.Uuid(), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column("created_by_admin_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["admin_id"],
            ["admins.id"],
            name="fk_department_memberships_admin_id_admins",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_admin_id"],
            ["admins.id"],
            name="fk_department_memberships_created_by_admin_id_admins",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["departments.id"],
            name="fk_department_memberships_department_id_departments",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "department_id",
            "admin_id",
            name="uq_department_memberships_department_admin",
        ),
    )
    op.create_index(
        "ix_department_memberships_admin_id",
        "department_memberships",
        ["admin_id"],
        unique=False,
    )
    op.create_index(
        "ix_department_memberships_created_by_admin_id",
        "department_memberships",
        ["created_by_admin_id"],
        unique=False,
    )


def downgrade() -> None:
    bind = op.get_bind()
    for table_name in (
        "department_memberships",
        "department_categories",
        "complaint_categories",
        "departments",
    ):
        bind.execute(sa.text(f"LOCK TABLE {table_name} IN ACCESS EXCLUSIVE MODE"))
        has_records = bind.execute(
            sa.text(f"SELECT EXISTS (SELECT 1 FROM {table_name})")
        ).scalar()
        if has_records:
            raise RuntimeError(
                f"Cannot downgrade while {table_name} records exist"
            )

    op.drop_index(
        "ix_department_memberships_created_by_admin_id",
        table_name="department_memberships",
    )
    op.drop_index(
        "ix_department_memberships_admin_id",
        table_name="department_memberships",
    )
    op.drop_table("department_memberships")
    op.drop_index(
        "ix_department_categories_category_id",
        table_name="department_categories",
    )
    op.drop_table("department_categories")
    op.drop_table("complaint_categories")
    op.drop_index(
        "uq_departments_name_lower",
        table_name="departments",
    )
    op.drop_table("departments")
