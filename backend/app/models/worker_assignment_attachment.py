import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class WorkerAssignmentAttachment(Base):
    __tablename__ = "worker_assignment_attachments"
    __table_args__ = (
        CheckConstraint(
            "file_size_bytes > 0 AND file_size_bytes <= 10485760",
            name="ck_worker_assignment_attachments_file_size",
        ),
        CheckConstraint(
            "mime_type IN "
            "('application/pdf', 'image/jpeg', 'image/png', 'image/webp')",
            name="ck_worker_assignment_attachments_mime_type",
        ),
        Index(
            "ix_worker_assignment_attachments_assignment_id",
            "assignment_id",
        ),
        Index(
            "ix_worker_assignment_attachments_uploader_worker_id",
            "uploader_worker_id",
        ),
        Index(
            "ix_worker_assignment_attachments_action_event_id",
            "action_event_id",
        ),
        UniqueConstraint(
            "storage_key",
            name="uq_worker_assignment_attachments_storage_key",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    assignment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "worker_assignments.id",
            name="fk_waa_assignment",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    storage_key: Mapped[str] = mapped_column(
        String(1024),
        nullable=False,
    )

    original_filename: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    mime_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    file_size_bytes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    uploader_worker_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "workers.id",
            name="fk_waa_uploader_worker",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    action_event_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "worker_assignment_action_events.id",
            name="fk_waa_action_event",
            ondelete="CASCADE",
        ),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    action_event = relationship(
        "WorkerAssignmentActionEvent",
        back_populates="attachments",
    )
