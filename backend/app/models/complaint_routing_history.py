import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Uuid,
    func,
)
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AssignmentSource(str, Enum):
    MANUAL = "MANUAL"
    AUTOMATIC = "AUTOMATIC"


class ComplaintRoutingHistory(Base):
    __tablename__ = "complaint_routing_history"
    __table_args__ = (
        CheckConstraint(
            "(old_department_id IS NULL AND old_category_id IS NULL) OR "
            "(old_department_id IS NOT NULL AND old_category_id IS NOT NULL)",
            name="ck_complaint_routing_history_old_pair",
        ),
        CheckConstraint(
            "(new_department_id IS NULL AND new_category_id IS NULL) OR "
            "(new_department_id IS NOT NULL AND new_category_id IS NOT NULL)",
            name="ck_complaint_routing_history_new_pair",
        ),
        CheckConstraint(
            "old_department_id IS NOT NULL OR old_assigned_admin_id IS NULL",
            name="ck_complaint_routing_history_old_assignment",
        ),
        CheckConstraint(
            "new_department_id IS NOT NULL OR new_assigned_admin_id IS NULL",
            name="ck_complaint_routing_history_new_assignment",
        ),
        Index(
            "ix_complaint_routing_history_complaint_created_at",
            "complaint_id",
            "created_at",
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
            name="fk_complaint_routing_history_complaint",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    old_department_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "departments.id",
            name="fk_complaint_routing_history_old_department",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    new_department_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "departments.id",
            name="fk_complaint_routing_history_new_department",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    old_category_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "complaint_categories.id",
            name="fk_complaint_routing_history_old_category",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    new_category_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "complaint_categories.id",
            name="fk_complaint_routing_history_new_category",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    old_assigned_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "admins.id",
            name="fk_complaint_routing_history_old_admin",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    new_assigned_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "admins.id",
            name="fk_complaint_routing_history_new_admin",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    changed_by_admin_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "admins.id",
            name="fk_complaint_routing_history_changed_by_admin",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    assignment_source: Mapped[AssignmentSource] = mapped_column(
        SQLAlchemyEnum(
            AssignmentSource,
            name="complaint_assignment_source",
        ),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
