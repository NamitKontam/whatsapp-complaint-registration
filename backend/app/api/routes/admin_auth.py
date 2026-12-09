
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin
from app.core.jwt import create_access_token
from app.db.session import get_db
from app.models.admin import Admin
from app.schemas.admin_auth import (
    AdminLoginRequest,
    AdminLoginResponse,
)
from app.services.admin_auth_service import authenticate_admin

router = APIRouter()


@router.post(
    "/login",
    response_model=AdminLoginResponse,
)
def admin_login(
    login_data: AdminLoginRequest,
    db: Session = Depends(get_db),
) -> AdminLoginResponse:
    """Authenticate an admin and return an access token."""

    admin: Admin | None = authenticate_admin(
        db=db,
        email=str(login_data.email),
        password=login_data.password,
    )

    if admin is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = create_access_token(str(admin.id))

    return AdminLoginResponse(
        access_token=access_token,
    )

@router.get("/me")
def get_admin_profile(
    current_admin: Admin = Depends(get_current_admin),
):
    return {
        "id": str(current_admin.id),
        "name": current_admin.name,
        "email": current_admin.email,
        "role": current_admin.role.value,
    }