import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class WorkerOtpRateLimitBucket(Base):
    __tablename__ = "worker_otp_rate_limit_buckets"
    __table_args__ = (
        UniqueConstraint(
            "scope",
            "key_digest",
            name="uq_worker_otp_rate_limit_scope_key",
        ),
        CheckConstraint(
            "scope IN ('REQUEST_PHONE', 'REQUEST_IP', "
            "'VERIFY_PHONE', 'VERIFY_IP')",
            name="ck_worker_otp_rate_limit_scope",
        ),
        CheckConstraint(
            "request_count > 0",
            name="ck_worker_otp_rate_limit_request_count_positive",
        ),
        CheckConstraint(
            "length(key_digest) = 64",
            name="ck_worker_otp_rate_limit_key_digest_length",
        ),
        CheckConstraint(
            "window_expires_at > window_started_at",
            name="ck_worker_otp_rate_limit_window",
        ),
        Index(
            "ix_worker_otp_rate_limit_window_expires_at",
            "window_expires_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    scope: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )

    key_digest: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    request_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default="1",
    )

    window_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    window_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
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
