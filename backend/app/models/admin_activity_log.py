import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import (
    JSON,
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


class AdminActivityAction(str, Enum):
    ADMIN_CREATED = "ADMIN_CREATED"
    PROFILE_UPDATED = "PROFILE_UPDATED"
    ROLE_CHANGED = "ROLE_CHANGED"
    ACTIVATED = "ACTIVATED"
    DEACTIVATED = "DEACTIVATED"


class AdminActivitySource(str, Enum):
    API = "API"
    BOOTSTRAP = "BOOTSTRAP"


class AdminActivityLog(Base):
    __tablename__ = "admin_activity_logs"
    __table_args__ = (
        CheckConstraint(
            "source <> 'API' OR actor_admin_id IS NOT NULL",
            name="ck_admin_activity_logs_api_actor_required",
        ),
        Index(
            "ix_admin_activity_logs_target_created_at",
            "target_admin_id",
            "created_at",
        ),
        Index(
            "ix_admin_activity_logs_actor_created_at",
            "actor_admin_id",
            "created_at",
        ),
        Index(
            "ix_admin_activity_logs_action_created_at",
            "action",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    actor_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "admins.id",
            name="fk_admin_activity_logs_actor_admin_id_admins",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    target_admin_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "admins.id",
            name="fk_admin_activity_logs_target_admin_id_admins",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    action: Mapped[AdminActivityAction] = mapped_column(
        SQLAlchemyEnum(
            AdminActivityAction,
            name="admin_activity_action",
        ),
        nullable=False,
    )

    source: Mapped[AdminActivitySource] = mapped_column(
        SQLAlchemyEnum(
            AdminActivitySource,
            name="admin_activity_source",
        ),
        nullable=False,
    )

    before_values: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
    )

    after_values: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
