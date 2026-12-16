
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.admin_validation import normalize_admin_email
from app.core.security import hash_password, verify_password
from app.models.admin import Admin


def authenticate_admin(
    db: Session,
    email: str,
    password: str,
) -> Admin | None:
    """Authenticate an active admin using email and password."""

    normalized_email = normalize_admin_email(email)

    admin = db.scalar(
        select(Admin).where(
            Admin.email == normalized_email
        )
    )

    if admin is None:
        return None

    if not admin.is_active:
        return None

    if not verify_password(password, admin.password_hash):
        return None

    return admin


def change_admin_password(
    db: Session,
    *,
    admin_id: uuid.UUID,
    expected_token_version: int,
    current_password: str,
    new_password: str,
) -> None:
    """Change an active admin's password and invalidate existing tokens."""
    try:
        admin = db.scalar(
            select(Admin)
            .where(Admin.id == admin_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if admin is None or not admin.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired authentication credentials",
                headers={"WWW-Authenticate": "Bearer"},
            )

        if not verify_password(current_password, admin.password_hash):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password is incorrect",
            )

        if admin.token_version != expected_token_version:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired authentication credentials",
                headers={"WWW-Authenticate": "Bearer"},
            )

        if new_password == current_password:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="New password must differ from current password",
            )

        admin.password_hash = hash_password(new_password)
        admin.token_version += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
