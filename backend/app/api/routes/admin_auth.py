
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin
from app.core.jwt import create_access_token
from app.db.session import get_db
from app.models.admin import Admin
from app.schemas.admin_auth import (
    AdminLoginRequest,
    AdminLoginResponse,
    AdminPasswordChangeRequest,
    AdminSelfProfileResponse,
)
from app.schemas.admin_management import AdminProfileUpdateRequest
from app.services.admin_auth_service import (
    authenticate_admin,
    change_admin_password,
)
from app.services.admin_management_service import (
    update_admin_profile as update_admin_profile_service,
)

router = APIRouter()


async def admin_auth_validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
) -> Response:
    if request.url.path in {
        "/api/admin/auth/me/password",
        "/api/worker/auth/verify-otp",
    }:
        sanitized_errors = [
            {
                key: value
                for key, value in error.items()
                if key != "input"
            }
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": jsonable_encoder(sanitized_errors)},
        )

    return await request_validation_exception_handler(request, exc)


@router.post(
    "/login",
    response_model=AdminLoginResponse,
)
def admin_login(
    login_data: AdminLoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AdminLoginResponse:
    """Authenticate an admin and return an access token."""

    if request.client is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to determine client address",
        )

    admin: Admin | None = authenticate_admin(
        db=db,
        email=str(login_data.email),
        password=login_data.password,
        client_ip=request.client.host,
    )

    if admin is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = create_access_token(
        str(admin.id),
        admin.token_version,
    )

    return AdminLoginResponse(
        access_token=access_token,
    )

@router.get("/me", response_model=AdminSelfProfileResponse)
def get_admin_profile(
    current_admin: Admin = Depends(get_current_admin),
) -> AdminSelfProfileResponse:
    return current_admin


@router.patch("/me", response_model=AdminSelfProfileResponse)
def patch_admin_profile(
    payload: AdminProfileUpdateRequest,
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminSelfProfileResponse:
    return update_admin_profile_service(
        db,
        actor_admin_id=current_admin.id,
        admin_id=current_admin.id,
        payload=payload,
    )


@router.patch(
    "/me/password",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def patch_admin_password(
    payload: AdminPasswordChangeRequest,
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> Response:
    change_admin_password(
        db,
        admin_id=current_admin.id,
        expected_token_version=current_admin.token_version,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
