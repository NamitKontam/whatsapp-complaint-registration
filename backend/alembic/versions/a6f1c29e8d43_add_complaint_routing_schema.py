"""add complaint routing and assignment history

Revision ID: a6f1c29e8d43
Revises: d390c7a6e21f
Create Date: 2026-12-21 14:30:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a6f1c29e8d43"
down_revision: str | Sequence[str] | None = "d390c7a6e21f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "complaints",
        sa.Column("department_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "complaints",
        sa.Column("category_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "complaints",
        sa.Column("assigned_admin_id", sa.Uuid(), nullable=True),
    )

    op.create_foreign_key(
        "fk_complaints_department",
        "complaints",
        "departments",
        ["department_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_complaints_category",
        "complaints",
        "complaint_categories",
        ["category_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_complaints_assigned_admin",
        "complaints",
        "admins",
        ["assigned_admin_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_complaints_department_category",
        "complaints",
        "department_categories",
        ["department_id", "category_id"],
        ["department_id", "category_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_complaints_department_assigned_admin",
        "complaints",
        "department_memberships",
        ["department_id", "assigned_admin_id"],
        ["department_id", "admin_id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_complaints_department_category_pair",
        "complaints",
        "(department_id IS NULL AND category_id IS NULL) OR "
        "(department_id IS NOT NULL AND category_id IS NOT NULL)",
    )
    op.create_check_constraint(
        "ck_complaints_assignment_requires_department",
        "complaints",
        "department_id IS NOT NULL OR assigned_admin_id IS NULL",
    )
    op.create_index(
        "ix_complaints_department_id",
        "complaints",
        ["department_id"],
        unique=False,
    )
    op.create_index(
        "ix_complaints_category_id",
        "complaints",
        ["category_id"],
        unique=False,
    )
    op.create_index(
        "ix_complaints_assigned_admin_id",
        "complaints",
        ["assigned_admin_id"],
        unique=False,
    )

    op.create_table(
        "complaint_routing_history",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("complaint_id", sa.Uuid(), nullable=False),
        sa.Column("old_department_id", sa.Uuid(), nullable=True),
        sa.Column("new_department_id", sa.Uuid(), nullable=True),
        sa.Column("old_category_id", sa.Uuid(), nullable=True),
        sa.Column("new_category_id", sa.Uuid(), nullable=True),
        sa.Column("old_assigned_admin_id", sa.Uuid(), nullable=True),
        sa.Column("new_assigned_admin_id", sa.Uuid(), nullable=True),
        sa.Column("changed_by_admin_id", sa.Uuid(), nullable=False),
        sa.Column(
            "assignment_source",
            sa.Enum(
                "MANUAL",
                "AUTOMATIC",
                name="complaint_assignment_source",
            ),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(old_department_id IS NULL AND old_category_id IS NULL) OR "
            "(old_department_id IS NOT NULL AND old_category_id IS NOT NULL)",
            name="ck_complaint_routing_history_old_pair",
        ),
        sa.CheckConstraint(
            "(new_department_id IS NULL AND new_category_id IS NULL) OR "
            "(new_department_id IS NOT NULL AND new_category_id IS NOT NULL)",
            name="ck_complaint_routing_history_new_pair",
        ),
        sa.CheckConstraint(
            "old_department_id IS NOT NULL OR old_assigned_admin_id IS NULL",
            name="ck_complaint_routing_history_old_assignment",
        ),
        sa.CheckConstraint(
            "new_department_id IS NOT NULL OR new_assigned_admin_id IS NULL",
            name="ck_complaint_routing_history_new_assignment",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_admin_id"],
            ["admins.id"],
            name="fk_complaint_routing_history_changed_by_admin",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["complaint_id"],
            ["complaints.id"],
            name="fk_complaint_routing_history_complaint",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["new_assigned_admin_id"],
            ["admins.id"],
            name="fk_complaint_routing_history_new_admin",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["new_category_id"],
            ["complaint_categories.id"],
            name="fk_complaint_routing_history_new_category",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["new_department_id"],
            ["departments.id"],
            name="fk_complaint_routing_history_new_department",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["old_assigned_admin_id"],
            ["admins.id"],
            name="fk_complaint_routing_history_old_admin",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["old_category_id"],
            ["complaint_categories.id"],
            name="fk_complaint_routing_history_old_category",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["old_department_id"],
            ["departments.id"],
            name="fk_complaint_routing_history_old_department",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_complaint_routing_history_complaint_created_at",
        "complaint_routing_history",
        ["complaint_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("LOCK TABLE complaints IN ACCESS EXCLUSIVE MODE"))
    bind.execute(
        sa.text(
            "LOCK TABLE complaint_routing_history IN ACCESS EXCLUSIVE MODE"
        )
    )
    has_routing_data = bind.execute(
        sa.text(
            "SELECT EXISTS ("
            "SELECT 1 FROM complaints "
            "WHERE department_id IS NOT NULL "
            "OR category_id IS NOT NULL "
            "OR assigned_admin_id IS NOT NULL)"
        )
    ).scalar()
    has_routing_history = bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM complaint_routing_history)"
        )
    ).scalar()
    if has_routing_data or has_routing_history:
        raise RuntimeError(
            "Cannot downgrade while complaint routing or assignment data "
            "exists; this would discard routing history"
        )

    op.drop_index(
        "ix_complaint_routing_history_complaint_created_at",
        table_name="complaint_routing_history",
    )
    op.drop_table("complaint_routing_history")
    op.execute("DROP TYPE IF EXISTS complaint_assignment_source")

    op.drop_index("ix_complaints_assigned_admin_id", table_name="complaints")
    op.drop_index("ix_complaints_category_id", table_name="complaints")
    op.drop_index("ix_complaints_department_id", table_name="complaints")
    op.drop_constraint(
        "ck_complaints_assignment_requires_department",
        "complaints",
        type_="check",
    )
    op.drop_constraint(
        "ck_complaints_department_category_pair",
        "complaints",
        type_="check",
    )
    op.drop_constraint(
        "fk_complaints_department_assigned_admin",
        "complaints",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_complaints_department_category",
        "complaints",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_complaints_assigned_admin",
        "complaints",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_complaints_category",
        "complaints",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_complaints_department",
        "complaints",
        type_="foreignkey",
    )
    op.drop_column("complaints", "assigned_admin_id")
    op.drop_column("complaints", "category_id")
    op.drop_column("complaints", "department_id")
