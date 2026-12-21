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


class DepartmentCategory(Base):
    __tablename__ = "department_categories"
    __table_args__ = (
        UniqueConstraint(
            "department_id",
            "category_id",
            name="uq_department_categories_department_category",
        ),
        Index("ix_department_categories_category_id", "category_id"),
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
            name="fk_department_categories_department_id_departments",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    category_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "complaint_categories.id",
            name="fk_department_categories_category_id_complaint_categories",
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

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    department = relationship(
        "Department",
        back_populates="category_mappings",
        passive_deletes="all",
    )

    category = relationship(
        "ComplaintCategory",
        back_populates="department_mappings",
        passive_deletes="all",
    )
