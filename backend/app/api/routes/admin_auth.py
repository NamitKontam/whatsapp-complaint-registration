from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin
from app.core.auth_cookie import (
    clear_refresh_cookie,
    set_refresh_cookie,
    validate_cookie_origin,
)
from app.core.client_ip import resolve_client_ip
from app.core.config import get_settings
from app.core.jwt import create_access_token
from app.db.session import get_db
from app.models.admin import Admin
from app.models.refresh_session import RefreshSession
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
from app.services.refresh_session_service import (
    InvalidRefreshSessionError,
    create_refresh_session,
    revoke_refresh_session,
    rotate_refresh_session,
)

router = APIRouter()
_ADMIN_REFRESH_COOKIE_NAME = "admin_refresh_token"
_ADMIN_REFRESH_COOKIE_PATH = "/api/admin/auth"
_INVALID_REFRESH_DETAIL = "Invalid or expired refresh token"


def _validate_admin_auth_origin(request: Request) -> None:
    validate_cookie_origin(request, get_settings())


def _set_admin_refresh_cookie(response: Response, *, refresh_token: str, idle_expires_at) -> None:
    settings = get_settings()
    set_refresh_cookie(
        response,
        cookie_name=_ADMIN_REFRESH_COOKIE_NAME,
        cookie_path=_ADMIN_REFRESH_COOKIE_PATH,
        refresh_token=refresh_token,
        idle_expires_at=idle_expires_at,
        same_site=settings.admin_refresh_cookie_samesite,
        app_env=settings.app_env,
    )


def _clear_admin_refresh_cookie(response: Response) -> None:
    settings = get_settings()
    clear_refresh_cookie(
        response,
        cookie_name=_ADMIN_REFRESH_COOKIE_NAME,
        cookie_path=_ADMIN_REFRESH_COOKIE_PATH,
        same_site=settings.admin_refresh_cookie_samesite,
        app_env=settings.app_env,
    )


def _invalid_refresh_response() -> JSONResponse:
    response = JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={"detail": _INVALID_REFRESH_DETAIL},
        headers={"WWW-Authenticate": "Bearer"},
    )
    _clear_admin_refresh_cookie(response)
    return response


async def admin_auth_validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
) -> Response:
    if request.url.path in {
        "/api/admin/auth/me/password",
        "/api/worker/auth/verify-otp",
    }:
        sanitized_errors = [
            {key: value for key, value in error.items() if key != "input"}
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
    response: Response,
    db: Session = Depends(get_db),
) -> AdminLoginResponse:
    """Authenticate an admin and return an access token."""
    _validate_admin_auth_origin(request)

    admin: Admin | None = authenticate_admin(
        db=db,
        email=str(login_data.email),
        password=login_data.password,
        client_ip=resolve_client_ip(
            request,
            get_settings().trusted_proxy_ips,
        ),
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
    refresh_session = create_refresh_session(
        db,
        admin_id=admin.id,
    )
    _set_admin_refresh_cookie(
        response,
        refresh_token=refresh_session.refresh_token,
        idle_expires_at=refresh_session.idle_expires_at,
    )

    return AdminLoginResponse(
        access_token=access_token,
    )


@router.post(
    "/refresh",
    response_model=AdminLoginResponse,
)
def post_admin_refresh(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AdminLoginResponse | Response:
    _validate_admin_auth_origin(request)
    refresh_token = request.cookies.get(_ADMIN_REFRESH_COOKIE_NAME, "")

    try:
        rotated_session = rotate_refresh_session(
            db,
            refresh_token=refresh_token,
            expected_account_type="admin",
        )
    except InvalidRefreshSessionError:
        return _invalid_refresh_response()

    session = db.scalar(
        select(RefreshSession)
        .where(RefreshSession.id == rotated_session.session_id)
        .execution_options(populate_existing=True)
    )
    admin = (
        db.get(Admin, session.admin_id)
        if session is not None and session.admin_id is not None
        else None
    )
    if (
        session is None
        or session.admin_id is None
        or session.worker_id is not None
        or session.revoked_at is not None
        or session.replaced_by_id is not None
        or admin is None
        or not admin.is_active
        or admin.token_version != session.token_version
    ):
        if session is not None and session.admin_id is not None:
            revoke_refresh_session(
                db,
                refresh_token=rotated_session.refresh_token,
                expected_account_type="admin",
            )
        return _invalid_refresh_response()

    _set_admin_refresh_cookie(
        response,
        refresh_token=rotated_session.refresh_token,
        idle_expires_at=rotated_session.idle_expires_at,
    )
    return AdminLoginResponse(
        access_token=create_access_token(
            str(admin.id),
            admin.token_version,
        ),
    )


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def post_admin_logout(
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    _validate_admin_auth_origin(request)
    refresh_token = request.cookies.get(_ADMIN_REFRESH_COOKIE_NAME)
    if refresh_token:
        try:
            revoke_refresh_session(
                db,
                refresh_token=refresh_token,
                expected_account_type="admin",
            )
        except InvalidRefreshSessionError:
            pass

    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_admin_refresh_cookie(response)
    return response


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
