import uuid
from datetime import datetime
from enum import Enum
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class OutboundMessageStatus(str, Enum):
    PENDING = "PENDING"
    RETRY_SCHEDULED = "RETRY_SCHEDULED"
    SENT = "SENT"
    FAILED = "FAILED"
    UNCERTAIN = "UNCERTAIN"


class OutboundMessageType(str, Enum):
    TEXT = "TEXT"
    TEMPLATE = "TEMPLATE"


class OutboundWhatsAppMessage(Base):
    __tablename__ = "outbound_whatsapp_messages"
    __table_args__ = (
        CheckConstraint(
            "(CASE WHEN inbound_message_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN unsupported_inbound_message_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN inbound_event_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN complaint_status_history_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN worker_otp_challenge_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN worker_invitation_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="ck_outbox_one_inbound_source",
        ),
        CheckConstraint(
            "(worker_otp_challenge_id IS NULL OR "
            "message_type IN ('TEXT', 'TEMPLATE')) AND "
            "(worker_invitation_id IS NULL OR message_type = 'TEMPLATE')",
            name="ck_outbox_worker_notifications_use_templates",
        ),
        CheckConstraint(
            "(message_type = 'TEXT' AND body IS NOT NULL AND "
            "template_name IS NULL AND template_language_code IS NULL) OR "
            "(message_type = 'TEMPLATE' AND body IS NULL AND "
            "(interactive_buttons IS NULL OR interactive_buttons::text = 'null') "
            "AND template_name IS NOT NULL AND "
            "template_name ~ '^[a-z0-9_]+$' AND length(template_name) <= 512 AND "
            "template_language_code IS NOT NULL AND "
            "template_language_code ~ '^[a-z]{2,3}(_[A-Z0-9]{2,4})?$')",
            name="ck_outbound_whatsapp_messages_message_content",
        ),
        Index(
            "ix_outbound_whatsapp_messages_status_next_attempt_at",
            "status",
            "next_attempt_at",
        ),
        Index(
            "ix_outbound_whatsapp_messages_worker_otp_challenge_id",
            "worker_otp_challenge_id",
            unique=True,
        ),
        Index(
            "ix_outbound_whatsapp_messages_worker_invitation_id",
            "worker_invitation_id",
            unique=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    inbound_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("complaint_messages.id"),
        unique=True,
        nullable=True,
        index=True,
    )

    unsupported_inbound_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("unsupported_whatsapp_messages.id"),
        unique=True,
        nullable=True,
        index=True,
    )

    inbound_event_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("inbound_whatsapp_events.id"),
        unique=True,
        nullable=True,
        index=True,
    )

    complaint_status_history_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(
            "complaint_status_history.id",
            ondelete="RESTRICT",
        ),
        unique=True,
        nullable=True,
        index=True,
    )

    worker_otp_challenge_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(
            "worker_otp_challenges.id",
            name="fk_outbound_whatsapp_messages_worker_otp_challenge_id",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    worker_invitation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(
            "worker_invitations.id",
            name="fk_outbound_whatsapp_messages_worker_invitation_id",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    complaint_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("complaints.id"),
        nullable=True,
        index=True,
    )

    recipient: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    body: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    interactive_buttons: Mapped[
        list[dict[str, str]] | dict[str, Any] | None
    ] = mapped_column(
        JSON,
        nullable=True,
    )

    message_type: Mapped[OutboundMessageType] = mapped_column(
        SQLAlchemyEnum(
            OutboundMessageType,
            name="outbound_message_type",
        ),
        nullable=False,
        default=OutboundMessageType.TEXT,
        server_default=text("'TEXT'"),
    )

    template_name: Mapped[str | None] = mapped_column(
        String(512),
        nullable=True,
    )

    template_language_code: Mapped[str | None] = mapped_column(
        String(16),
        nullable=True,
    )

    status: Mapped[OutboundMessageStatus] = mapped_column(
        SQLAlchemyEnum(
            OutboundMessageStatus,
            name="outbound_message_status",
        ),
        nullable=False,
        default=OutboundMessageStatus.PENDING,
    )

    attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    last_error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    last_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    whatsapp_message_id: Mapped[str | None] = mapped_column(
        String(255),
        unique=True,
        nullable=True,
    )

    provider_status: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )

    provider_status_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    inbound_message = relationship("ComplaintMessage")
    complaint = relationship("Complaint")
    complaint_status_history = relationship("ComplaintStatusHistory")
    unsupported_inbound_message = relationship("UnsupportedWhatsAppMessage")
    inbound_event = relationship("InboundWhatsAppEvent")
    worker_otp_challenge = relationship("WorkerOtpChallenge")
    worker_invitation = relationship(
        "WorkerInvitation",
        back_populates="outbound_message",
    )
