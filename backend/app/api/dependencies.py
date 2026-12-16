import uuid
from collections.abc import Callable

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.jwt import decode_access_token
from app.db.session import get_db
from app.models.admin import Admin, AdminRole

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_admin(
    credentials: HTTPAuthorizationCredentials | None = Depends(
        bearer_scheme
    ),
    db: Session = Depends(get_db),
) -> Admin:
    """Retrieve the currently authenticated active admin."""

    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None:
        raise unauthorized

    payload = decode_access_token(credentials.credentials)

    if payload is None:
        raise unauthorized

    try:
        admin_id = uuid.UUID(payload["sub"])
    except (ValueError, TypeError):
        raise unauthorized from None

    admin = db.scalar(
        select(Admin).where(Admin.id == admin_id)
    )

    if (
        admin is None
        or not admin.is_active
        or admin.token_version != payload["token_version"]
    ):
        raise unauthorized

    return admin


def require_admin_role(
    *allowed_roles: AdminRole,
) -> Callable:
    """Restrict an endpoint to specific admin roles."""

    def role_checker(
        current_admin: Admin = Depends(get_current_admin),
    ) -> Admin:
        if current_admin.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action",
            )

        return current_admin

    return role_checker