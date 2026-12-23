
import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    whatsapp_number: Mapped[str] = mapped_column(
        String(20),
        unique=True,
        nullable=False,
    )

    whatsapp_profile_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    session_state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default="NEW",
        default="NEW",
    )

    last_greeted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    complaints = relationship("Complaint", back_populates="user")
