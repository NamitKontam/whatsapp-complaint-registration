"""create admin activity log

Revision ID: 2c4edcd1c744
Revises: f1d8a4c23b60
Create Date: 2026-12-15 12:51:25.358828

"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '2c4edcd1c744'
down_revision: str | Sequence[str] | None = 'f1d8a4c23b60'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


admin_activity_action = postgresql.ENUM(
    "ADMIN_CREATED",
    "PROFILE_UPDATED",
    "ROLE_CHANGED",
    "ACTIVATED",
    "DEACTIVATED",
    name="admin_activity_action",
    create_type=False,
)
admin_activity_source = postgresql.ENUM(
    "API",
    "BOOTSTRAP",
    name="admin_activity_source",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    admin_activity_action.create(bind, checkfirst=True)
    admin_activity_source.create(bind, checkfirst=True)

    op.create_table(
        "admin_activity_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("actor_admin_id", sa.Uuid(), nullable=True),
        sa.Column("target_admin_id", sa.Uuid(), nullable=False),
        sa.Column("action", admin_activity_action, nullable=False),
        sa.Column("source", admin_activity_source, nullable=False),
        sa.Column("before_values", sa.JSON(), nullable=True),
        sa.Column("after_values", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source <> 'API' OR actor_admin_id IS NOT NULL",
            name="ck_admin_activity_logs_api_actor_required",
        ),
        sa.ForeignKeyConstraint(
            ["actor_admin_id"],
            ["admins.id"],
            name="fk_admin_activity_logs_actor_admin_id_admins",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["target_admin_id"],
            ["admins.id"],
            name="fk_admin_activity_logs_target_admin_id_admins",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_admin_activity_logs_target_created_at",
        "admin_activity_logs",
        ["target_admin_id", "created_at"],
    )
    op.create_index(
        "ix_admin_activity_logs_actor_created_at",
        "admin_activity_logs",
        ["actor_admin_id", "created_at"],
    )
    op.create_index(
        "ix_admin_activity_logs_action_created_at",
        "admin_activity_logs",
        ["action", "created_at"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text("LOCK TABLE admin_activity_logs IN ACCESS EXCLUSIVE MODE")
    )
    has_activity_records = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM admin_activity_logs)")
    ).scalar()
    if has_activity_records:
        raise RuntimeError(
            "Cannot downgrade while admin activity log records exist"
        )

    op.drop_index(
        "ix_admin_activity_logs_action_created_at",
        table_name="admin_activity_logs",
    )
    op.drop_index(
        "ix_admin_activity_logs_actor_created_at",
        table_name="admin_activity_logs",
    )
    op.drop_index(
        "ix_admin_activity_logs_target_created_at",
        table_name="admin_activity_logs",
    )
    op.drop_table("admin_activity_logs")
    admin_activity_source.drop(bind, checkfirst=True)
    admin_activity_action.drop(bind, checkfirst=True)
