
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.admin_validation import normalize_admin_email
from app.core.security import verify_password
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
