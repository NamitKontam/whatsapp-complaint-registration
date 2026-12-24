import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import (
    CheckConstraint,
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


class WorkerLoginRequestState(str, Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    EXPIRED = "EXPIRED"
    SUPERSEDED = "SUPERSEDED"


class WorkerLoginRequest(Base):
    __tablename__ = "worker_login_requests"
    __table_args__ = (
        CheckConstraint(
            "length(request_code_digest) = 64",
            name="ck_worker_login_requests_digest_length",
        ),
        CheckConstraint(
            "expires_at > created_at",
            name="ck_worker_login_requests_expiry_after_creation",
        ),
        CheckConstraint(
            "(state = 'CONFIRMED' AND confirmed_at IS NOT NULL) OR "
            "(state <> 'CONFIRMED' AND confirmed_at IS NULL)",
            name="ck_worker_login_requests_confirmation_state",
        ),
        Index(
            "uq_worker_login_requests_pending_worker",
            "worker_id",
            unique=True,
            postgresql_where=text("state = 'PENDING'"),
        ),
        Index(
            "uq_worker_login_requests_request_code_digest",
            "request_code_digest",
            unique=True,
        ),
        Index(
            "ix_worker_login_requests_worker_created_at",
            "worker_id",
            "created_at",
        ),
        Index(
            "ix_worker_login_requests_expires_at",
            "expires_at",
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
            name="fk_worker_login_requests_worker_id_workers",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    request_code_digest: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )
    state: Mapped[WorkerLoginRequestState] = mapped_column(
        SQLAlchemyEnum(
            WorkerLoginRequestState,
            name="worker_login_request_state",
        ),
        nullable=False,
        default=WorkerLoginRequestState.PENDING,
        server_default=text("'PENDING'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    worker = relationship("Worker")