import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class WorkerInvitation(Base):
    """One durable event per consent grant; delivery state lives in the outbox."""

    __tablename__ = "worker_invitations"
    __table_args__ = (
        UniqueConstraint(
            "worker_id",
            "consent_granted_at",
            name="uq_worker_invitations_worker_consent_grant",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    worker_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "workers.id",
            name="fk_worker_invitations_worker_id_workers",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    consent_granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    consent_source: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    worker = relationship("Worker", back_populates="invitations")
    outbound_message = relationship(
        "OutboundWhatsAppMessage",
        back_populates="worker_invitation",
        uselist=False,
        passive_deletes="all",
    )
