from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.worker_dependencies import get_current_worker
from app.core.auth_cookie import (
    clear_refresh_cookie,
    set_refresh_cookie,
    validate_cookie_origin,
)
from app.core.client_ip import resolve_client_ip
from app.core.config import get_settings
from app.core.worker_jwt import create_worker_access_token
from app.db.session import get_db
from app.models.refresh_session import RefreshSession
from app.models.worker import Worker
from app.schemas.worker_auth import (
    WorkerOtpRequest,
    WorkerOtpRequestResponse,
    WorkerOtpVerifyRequest,
    WorkerProfileResponse,
    WorkerTokenResponse,
)
from app.services.refresh_session_service import (
    InvalidRefreshSessionError,
    RefreshSessionPersistenceError,
    create_refresh_session,
    revoke_refresh_session,
    rotate_refresh_session,
)
from app.services.worker_login_service import (
    WorkerLoginConfigurationError,
    create_worker_login_request,
)
from app.services.worker_otp_encryption import WorkerOtpEncryptionError
from app.services.worker_otp_service import (
    WorkerOtpConfigurationError,
    WorkerOtpPersistenceError,
    verify_worker_otp,
)

router = APIRouter(prefix="/worker", tags=["Worker Authentication"])

_GENERIC_OTP_REQUEST_MESSAGE = (
    "If the phone number is registered and active, continue in WhatsApp to receive an OTP."
)
_GENERIC_AUTHENTICATION_ERROR = "Invalid phone number or OTP"
_WORKER_LOGIN_UNAVAILABLE_MESSAGE = "Worker login is temporarily unavailable"
_WORKER_REFRESH_COOKIE_NAME = "worker_refresh_token"
_WORKER_REFRESH_COOKIE_PATH = "/api/worker/auth"
_INVALID_REFRESH_DETAIL = "Invalid or expired refresh token"


def _set_worker_refresh_cookie(
    response: Response,
    *,
    refresh_token: str,
    idle_expires_at,
) -> None:
    settings = get_settings()
    set_refresh_cookie(
        response,
        cookie_name=_WORKER_REFRESH_COOKIE_NAME,
        cookie_path=_WORKER_REFRESH_COOKIE_PATH,
        refresh_token=refresh_token,
        idle_expires_at=idle_expires_at,
        same_site=settings.worker_refresh_cookie_samesite,
        app_env=settings.app_env,
    )


def _clear_worker_refresh_cookie(response: Response) -> None:
    settings = get_settings()
    clear_refresh_cookie(
        response,
        cookie_name=_WORKER_REFRESH_COOKIE_NAME,
        cookie_path=_WORKER_REFRESH_COOKIE_PATH,
        same_site=settings.worker_refresh_cookie_samesite,
        app_env=settings.app_env,
    )


def _invalid_worker_refresh_response() -> JSONResponse:
    response = JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={"detail": _INVALID_REFRESH_DETAIL},
        headers={"WWW-Authenticate": "Bearer"},
    )
    _clear_worker_refresh_cookie(response)
    return response


@router.post(
    "/auth/request-otp",
    response_model=WorkerOtpRequestResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def post_worker_otp_request(
    payload: WorkerOtpRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> WorkerOtpRequestResponse:
    try:
        login_request = create_worker_login_request(
            db,
            phone_number=payload.phone_number,
            client_ip=resolve_client_ip(
                request,
                get_settings().trusted_proxy_ips,
            ),
        )
    except (
        WorkerLoginConfigurationError,
        WorkerOtpConfigurationError,
        WorkerOtpPersistenceError,
        WorkerOtpEncryptionError,
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_WORKER_LOGIN_UNAVAILABLE_MESSAGE,
        ) from None
    return WorkerOtpRequestResponse(
        message=_GENERIC_OTP_REQUEST_MESSAGE,
        whatsapp_link=login_request.whatsapp_link,
        login_request_id=login_request.login_request_id,
    )


@router.post(
    "/auth/verify-otp",
    response_model=WorkerTokenResponse,
)
def post_worker_otp_verification(
    payload: WorkerOtpVerifyRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> WorkerTokenResponse:
    validate_cookie_origin(request, get_settings())
    try:
        authentication = verify_worker_otp(
            db,
            phone_number=payload.phone_number,
            otp_code=payload.otp,
            client_ip=resolve_client_ip(
                request,
                get_settings().trusted_proxy_ips,
            ),
            login_request_id=payload.login_request_id,
        )
    except WorkerOtpConfigurationError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_WORKER_LOGIN_UNAVAILABLE_MESSAGE,
        ) from None
    except WorkerOtpPersistenceError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_WORKER_LOGIN_UNAVAILABLE_MESSAGE,
        ) from None
    if authentication is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_GENERIC_AUTHENTICATION_ERROR,
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        refresh_session = create_refresh_session(
            db,
            worker_id=authentication.worker_id,
        )
    except RefreshSessionPersistenceError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_WORKER_LOGIN_UNAVAILABLE_MESSAGE,
        ) from None
    _set_worker_refresh_cookie(
        response,
        refresh_token=refresh_session.refresh_token,
        idle_expires_at=refresh_session.idle_expires_at,
    )

    return WorkerTokenResponse(
        access_token=create_worker_access_token(
            str(authentication.worker_id),
            authentication.token_version,
        ),
    )


@router.post(
    "/auth/refresh",
    response_model=WorkerTokenResponse,
)
def post_worker_refresh(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> WorkerTokenResponse | Response:
    validate_cookie_origin(request, get_settings())
    refresh_token = request.cookies.get(_WORKER_REFRESH_COOKIE_NAME, "")

    try:
        rotated_session = rotate_refresh_session(
            db,
            refresh_token=refresh_token,
            expected_account_type="worker",
        )
    except InvalidRefreshSessionError:
        return _invalid_worker_refresh_response()
    except RefreshSessionPersistenceError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_WORKER_LOGIN_UNAVAILABLE_MESSAGE,
        ) from None

    session = db.scalar(
        select(RefreshSession)
        .where(RefreshSession.id == rotated_session.session_id)
        .execution_options(populate_existing=True)
    )
    worker = (
        db.get(Worker, session.worker_id)
        if session is not None and session.worker_id is not None
        else None
    )
    if (
        session is None
        or session.admin_id is not None
        or session.worker_id is None
        or session.revoked_at is not None
        or session.replaced_by_id is not None
        or worker is None
        or not worker.is_active
        or worker.token_version != session.token_version
    ):
        if session is not None and session.worker_id is not None:
            revoke_refresh_session(
                db,
                refresh_token=rotated_session.refresh_token,
                expected_account_type="worker",
            )
        return _invalid_worker_refresh_response()

    _set_worker_refresh_cookie(
        response,
        refresh_token=rotated_session.refresh_token,
        idle_expires_at=rotated_session.idle_expires_at,
    )
    return WorkerTokenResponse(
        access_token=create_worker_access_token(
            str(worker.id),
            worker.token_version,
        ),
    )


@router.post(
    "/auth/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def post_worker_logout(
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    validate_cookie_origin(request, get_settings())
    refresh_token = request.cookies.get(_WORKER_REFRESH_COOKIE_NAME)
    if refresh_token:
        try:
            revoke_refresh_session(
                db,
                refresh_token=refresh_token,
                expected_account_type="worker",
            )
        except InvalidRefreshSessionError:
            pass

    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_worker_refresh_cookie(response)
    return response


@router.get(
    "/me",
    response_model=WorkerProfileResponse,
)
def get_worker_profile(
    current_worker: Worker = Depends(get_current_worker),
) -> WorkerProfileResponse:
    return WorkerProfileResponse(
        id=current_worker.id,
        name=current_worker.name,
        phone_number=current_worker.phone_number,
        department_id=current_worker.department_id,
        department_name=current_worker.department.name,
        is_active=current_worker.is_active,
    )
