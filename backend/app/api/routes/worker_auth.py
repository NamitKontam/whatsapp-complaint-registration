from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.worker_dependencies import get_current_worker
from app.core.client_ip import resolve_client_ip
from app.core.config import get_settings
from app.core.worker_jwt import create_worker_access_token
from app.db.session import get_db
from app.models.worker import Worker
from app.schemas.worker_auth import (
    WorkerOtpRequest,
    WorkerOtpRequestResponse,
    WorkerOtpVerifyRequest,
    WorkerProfileResponse,
    WorkerTokenResponse,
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
    db: Session = Depends(get_db),
) -> WorkerTokenResponse:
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
    if authentication is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_GENERIC_AUTHENTICATION_ERROR,
            headers={"WWW-Authenticate": "Bearer"},
        )

    return WorkerTokenResponse(
        access_token=create_worker_access_token(
            str(authentication.worker_id),
            authentication.token_version,
        ),
    )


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
