"""create Worker assignment attachments

Revision ID: f0c4e7a59d21
Revises: 1a4e6f8b2c31
Create Date: 2026-12-27 11:20:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.engine import make_url

from alembic import context, op
from app.core.config import get_settings

revision: str = "f0c4e7a59d21"
down_revision: str | Sequence[str] | None = "1a4e6f8b2c31"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "worker_assignment_attachments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("assignment_id", sa.Uuid(), nullable=False),
        sa.Column("storage_key", sa.String(length=1024), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=100), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("uploader_worker_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "file_size_bytes > 0 AND file_size_bytes <= 10485760",
            name="ck_worker_assignment_attachments_file_size",
        ),
        sa.CheckConstraint(
            "mime_type IN "
            "('application/pdf', 'image/jpeg', 'image/png', 'image/webp')",
            name="ck_worker_assignment_attachments_mime_type",
        ),
        sa.ForeignKeyConstraint(
            ["assignment_id"],
            ["worker_assignments.id"],
            name="fk_waa_assignment",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["uploader_worker_id"],
            ["workers.id"],
            name="fk_waa_uploader_worker",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "storage_key",
            name="uq_worker_assignment_attachments_storage_key",
        ),
    )
    op.create_index(
        "ix_worker_assignment_attachments_assignment_id",
        "worker_assignment_attachments",
        ["assignment_id"],
    )
    op.create_index(
        "ix_worker_assignment_attachments_uploader_worker_id",
        "worker_assignment_attachments",
        ["uploader_worker_id"],
    )

    environment = context.get_x_argument(as_dictionary=True).get(
        "environment",
        "development",
    )
    settings = get_settings()
    runtime_database_url = (
        settings.test_database_url
        if environment == "test"
        else settings.database_url
    )
    if not runtime_database_url:
        raise RuntimeError(
            "The application database URL is required to grant attachment "
            "table permissions"
        )
    runtime_role = make_url(runtime_database_url).username
    if not runtime_role:
        raise RuntimeError(
            "The application database role is required to grant attachment "
            "table permissions"
        )
    quoted_role = op.get_bind().dialect.identifier_preparer.quote(runtime_role)
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE "
        "ON TABLE worker_assignment_attachments "
        f"TO {quoted_role}"
    )


def downgrade() -> None:
    op.drop_index(
        "ix_worker_assignment_attachments_uploader_worker_id",
        table_name="worker_assignment_attachments",
    )
    op.drop_index(
        "ix_worker_assignment_attachments_assignment_id",
        table_name="worker_assignment_attachments",
    )
    op.drop_table("worker_assignment_attachments")
