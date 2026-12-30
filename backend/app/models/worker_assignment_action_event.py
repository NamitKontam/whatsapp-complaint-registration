import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Uuid, func
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.worker_assignment import WorkerAssignmentStatus


class WorkerAssignmentActionEvent(Base):
    __tablename__ = "worker_assignment_action_events"
    __table_args__ = (
        Index("ix_worker_assignment_action_events_assignment_id", "assignment_id"),
        Index("ix_worker_assignment_action_events_worker_id", "worker_id"),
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
            name="fk_worker_assignment_action_events_assignment",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    worker_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "workers.id",
            name="fk_worker_assignment_action_events_worker",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    action_type: Mapped[WorkerAssignmentStatus] = mapped_column(
        SQLAlchemyEnum(
            WorkerAssignmentStatus,
            name="worker_assignment_status",
            create_type=False,
        ),
        nullable=False,
    )
    comments: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    attachments = relationship(
        "WorkerAssignmentAttachment",
        back_populates="action_event",
        passive_deletes="all",
    )
