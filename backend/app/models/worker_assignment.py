import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class WorkerAssignmentStatus(str, Enum):
    ASSIGNED = "ASSIGNED"
    ACCEPTED = "ACCEPTED"
    IN_PROGRESS = "IN_PROGRESS"
    WORK_COMPLETED = "WORK_COMPLETED"
    ISSUE_REPORTED = "ISSUE_REPORTED"
    NEEDS_REWORK = "NEEDS_REWORK"


class WorkerAssignment(Base):
    __tablename__ = "worker_assignments"
    __table_args__ = (
        Index("ix_worker_assignments_complaint_id", "complaint_id"),
        Index("ix_worker_assignments_worker_id", "worker_id"),
        Index("ix_worker_assignments_department_id", "department_id"),
        Index("ix_worker_assignments_status", "status"),
        Index(
            "uq_worker_assignments_current_complaint",
            "complaint_id",
            unique=True,
            postgresql_where=text("is_current = TRUE"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    complaint_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "complaints.id",
            name="fk_worker_assignments_complaint_id_complaints",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    worker_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "workers.id",
            name="fk_worker_assignments_worker_id_workers",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    department_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "departments.id",
            name="fk_worker_assignments_department_id_departments",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    assigned_by_admin_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "admins.id",
            name="fk_worker_assignments_assigned_by_admin_id_admins",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    status: Mapped[WorkerAssignmentStatus] = mapped_column(
        SQLAlchemyEnum(
            WorkerAssignmentStatus,
            name="worker_assignment_status",
        ),
        nullable=False,
        default=WorkerAssignmentStatus.ASSIGNED,
    )

    is_current: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="true",
    )

    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    issue_reported_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    issue_description: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    rework_reason: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    rework_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    complaint = relationship(
        "Complaint",
        back_populates="worker_assignments",
    )

    worker = relationship(
        "Worker",
        back_populates="assignments",
    )

    department = relationship(
        "Department",
        back_populates="worker_assignments",
        passive_deletes="all",
    )

    assigned_by_admin = relationship(
        "Admin",
        back_populates="worker_assignments",
        foreign_keys=[assigned_by_admin_id],
    )
