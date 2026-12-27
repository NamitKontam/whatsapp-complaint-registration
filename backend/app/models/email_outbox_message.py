import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class EmailOutboxStatus(str, Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    RETRY_SCHEDULED = "RETRY_SCHEDULED"
    SENT = "SENT"
    FAILED = "FAILED"
    UNCERTAIN = "UNCERTAIN"


class EmailOutboxMessage(Base):
    __tablename__ = "email_outbox_messages"
    __table_args__ = (
        UniqueConstraint(
            "idempotency_key",
            name="uq_email_outbox_messages_idempotency_key",
        ),
        CheckConstraint(
            "attempts >= 0",
            name="ck_email_outbox_messages_attempts_nonnegative",
        ),
        CheckConstraint(
            "(status = 'PROCESSING' AND claim_token IS NOT NULL AND "
            "lease_expires_at IS NOT NULL) OR "
            "(status <> 'PROCESSING' AND claim_token IS NULL AND "
            "lease_expires_at IS NULL)",
            name="ck_email_outbox_messages_processing_lease",
        ),
        CheckConstraint(
            "status <> 'RETRY_SCHEDULED' OR next_attempt_at IS NOT NULL",
            name="ck_email_outbox_messages_retry_schedule",
        ),
        CheckConstraint(
            "status <> 'SENT' OR sent_at IS NOT NULL",
            name="ck_email_outbox_messages_sent_timestamp",
        ),
        Index(
            "ix_email_outbox_messages_status_next_attempt_at",
            "status",
            "next_attempt_at",
        ),
        Index(
            "ix_email_outbox_messages_status_lease_expires_at",
            "status",
            "lease_expires_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    idempotency_key: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    recipient: Mapped[str] = mapped_column(
        String(320),
        nullable=False,
    )

    subject: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    body: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    status: Mapped[EmailOutboxStatus] = mapped_column(
        SQLAlchemyEnum(
            EmailOutboxStatus,
            name="email_outbox_status",
        ),
        nullable=False,
        default=EmailOutboxStatus.PENDING,
        server_default=text("'PENDING'"),
    )

    attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    last_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    claim_token: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
    )

    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    last_error_code: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    last_error: Mapped[str | None] = mapped_column(
        Text,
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

    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
