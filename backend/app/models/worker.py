import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Worker(Base):
    """Track consent while preserving the latest grant and revocation audit data.

    Revocation preserves the last grant timestamp and source; re-granting updates
    those fields and retains the most recent revocation timestamp.
    """

    __tablename__ = "workers"
    __table_args__ = (
        CheckConstraint(
            "(NOT whatsapp_notification_consent OR "
            "(whatsapp_notification_consent_at IS NOT NULL AND "
            "whatsapp_notification_consent_source IS NOT NULL))",
            name="ck_workers_notification_consent_grant_metadata",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    phone_number: Mapped[str] = mapped_column(
        String(32),
        unique=True,
        index=True,
        nullable=False,
    )

    email: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    department_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "departments.id",
            name="fk_workers_department_id_departments",
            ondelete="RESTRICT",
        ),
        index=True,
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="true",
    )

    token_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    whatsapp_notification_consent: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )

    whatsapp_notification_consent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    whatsapp_notification_consent_source: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    whatsapp_notification_consent_revoked_at: Mapped[datetime | None] = mapped_column(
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

    department = relationship(
        "Department",
        back_populates="workers",
    )

    assignments = relationship(
        "WorkerAssignment",
        back_populates="worker",
        passive_deletes="all",
    )

    invitations = relationship(
        "WorkerInvitation",
        back_populates="worker",
        passive_deletes="all",
    )
