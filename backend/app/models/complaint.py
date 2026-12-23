
import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ComplaintStatus(str, Enum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    UNDER_REVIEW = "UNDER_REVIEW"
    RESOLVED = "RESOLVED"
    REJECTED = "REJECTED"
    ABANDONED = "ABANDONED"

    @property
    def display_name(self) -> str:
        return self.value.replace("_", " ").title()


class ConversationState(str, Enum):
    AWAITING_COMPLAINT = "AWAITING_COMPLAINT"
    ASKING_FOR_MORE_INFO = "ASKING_FOR_MORE_INFO"
    AWAITING_ADDITIONAL_INFO = "AWAITING_ADDITIONAL_INFO"
    COMPLETED = "COMPLETED"


class Complaint(Base):
    __tablename__ = "complaints"
    __table_args__ = (
        CheckConstraint(
            "(department_id IS NULL AND category_id IS NULL) OR "
            "(department_id IS NOT NULL AND category_id IS NOT NULL)",
            name="ck_complaints_department_category_pair",
        ),
        CheckConstraint(
            "department_id IS NOT NULL OR assigned_admin_id IS NULL",
            name="ck_complaints_assignment_requires_department",
        ),
        ForeignKeyConstraint(
            ["department_id", "category_id"],
            [
                "department_categories.department_id",
                "department_categories.category_id",
            ],
            name="fk_complaints_department_category",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["department_id", "assigned_admin_id"],
            [
                "department_memberships.department_id",
                "department_memberships.admin_id",
            ],
            name="fk_complaints_department_assigned_admin",
            ondelete="RESTRICT",
        ),
        Index("ix_complaints_department_id", "department_id"),
        Index("ix_complaints_category_id", "category_id"),
        Index("ix_complaints_assigned_admin_id", "assigned_admin_id"),
        Index(
            "uq_complaints_one_draft_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'DRAFT'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    complaint_number: Mapped[str | None] = mapped_column(
        String(30),
        unique=True,
        nullable=True,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )

    department_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "departments.id",
            name="fk_complaints_department",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    category_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "complaint_categories.id",
            name="fk_complaints_category",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    assigned_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "admins.id",
            name="fk_complaints_assigned_admin",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    status: Mapped[ComplaintStatus] = mapped_column(
        SQLAlchemyEnum(ComplaintStatus, name="complaint_status"),
        nullable=False,
        default=ComplaintStatus.DRAFT,
    )

    conversation_state: Mapped[ConversationState] = mapped_column(
        SQLAlchemyEnum(ConversationState, name="conversation_state"),
        nullable=False,
        default=ConversationState.AWAITING_COMPLAINT,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    last_activity_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    user = relationship("User", back_populates="complaints")

    messages = relationship("ComplaintMessage", back_populates="complaint")

    worker_assignments = relationship(
        "WorkerAssignment",
        back_populates="complaint",
        passive_deletes="all",
    )
