import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class DepartmentMembership(Base):
    __tablename__ = "department_memberships"
    __table_args__ = (
        UniqueConstraint(
            "department_id",
            "admin_id",
            name="uq_department_memberships_department_admin",
        ),
        Index("ix_department_memberships_admin_id", "admin_id"),
        Index(
            "ix_department_memberships_created_by_admin_id",
            "created_by_admin_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    department_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "departments.id",
            name="fk_department_memberships_department_id_departments",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    admin_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "admins.id",
            name="fk_department_memberships_admin_id_admins",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="true",
    )

    created_by_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "admins.id",
            name=(
                "fk_department_memberships_created_by_admin_id_admins"
            ),
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    department = relationship(
        "Department",
        back_populates="memberships",
        passive_deletes="all",
    )

    admin = relationship(
        "Admin",
        back_populates="department_memberships",
        foreign_keys=[admin_id],
        passive_deletes="all",
    )

    created_by_admin = relationship(
        "Admin",
        foreign_keys=[created_by_admin_id],
        passive_deletes="all",
    )
