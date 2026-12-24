import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class WorkerOtpPurpose(str, Enum):
    LOGIN = "LOGIN"


class WorkerOtpDeliveryState(str, Enum):
    QUEUED = "QUEUED"
    SENDING = "SENDING"
    API_ACCEPTED = "API_ACCEPTED"
    DELIVERED = "DELIVERED"
    UNCERTAIN = "UNCERTAIN"
    FAILED = "FAILED"


class WorkerOtpChallenge(Base):
    __tablename__ = "worker_otp_challenges"
    __table_args__ = (
        CheckConstraint(
            "failed_attempt_count >= 0",
            name="ck_worker_otp_challenges_failed_attempt_count_nonnegative",
        ),
        CheckConstraint(
            "max_attempts > 0",
            name="ck_worker_otp_challenges_max_attempts_positive",
        ),
        CheckConstraint(
            "expires_at > created_at",
            name="ck_worker_otp_challenges_expiry_after_creation",
        ),
        CheckConstraint(
            "length(otp_digest) = 64",
            name="ck_worker_otp_challenges_digest_length",
        ),
        CheckConstraint(
            "failed_attempt_count <= max_attempts",
            name="ck_worker_otp_challenges_attempts_within_limit",
        ),
        Index(
            "uq_worker_otp_challenges_active_worker_purpose",
            "worker_id",
            "purpose",
            unique=True,
            postgresql_where=text(
                "consumed_at IS NULL AND superseded_at IS NULL"
            ),
        ),
        Index(
            "ix_worker_otp_challenges_worker_created_at",
            "worker_id",
            "created_at",
        ),
        Index(
            "ix_worker_otp_challenges_expires_at",
            "expires_at",
        ),
        Index(
            "uq_worker_otp_challenges_login_request_id",
            "login_request_id",
            unique=True,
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
            name="fk_worker_otp_challenges_worker_id_workers",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    login_request_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "worker_login_requests.id",
            name="fk_worker_otp_challenges_login_request_id",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    purpose: Mapped[WorkerOtpPurpose] = mapped_column(
        SQLAlchemyEnum(
            WorkerOtpPurpose,
            name="worker_otp_purpose",
        ),
        nullable=False,
        default=WorkerOtpPurpose.LOGIN,
    )

    otp_digest: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    delivery_ciphertext: Mapped[bytes | None] = mapped_column(
        LargeBinary,
        nullable=True,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    failed_attempt_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    max_attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    superseded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    delivery_state: Mapped[WorkerOtpDeliveryState] = mapped_column(
        SQLAlchemyEnum(
            WorkerOtpDeliveryState,
            name="worker_otp_delivery_state",
        ),
        nullable=False,
        default=WorkerOtpDeliveryState.QUEUED,
        server_default=text("'QUEUED'"),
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

    worker = relationship("Worker")
    login_request = relationship("WorkerLoginRequest")
