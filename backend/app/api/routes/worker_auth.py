import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.worker_dependencies import get_current_worker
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
from app.services.worker_otp_delivery import WorkerOtpDeliveryError
from app.services.worker_otp_service import (
    request_worker_otp,
    verify_worker_otp,
)

router = APIRouter(prefix="/worker", tags=["Worker Authentication"])
logger = logging.getLogger(__name__)

_GENERIC_OTP_REQUEST_MESSAGE = (
    "If the phone number is registered and active, an OTP will be sent."
)
_GENERIC_AUTHENTICATION_ERROR = "Invalid phone number or OTP"


def _client_ip(request: Request) -> str:
    if request.client is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to determine client address",
        )
    return request.client.host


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
        request_worker_otp(
            db,
            phone_number=payload.phone_number,
            client_ip=_client_ip(request),
        )
    except WorkerOtpDeliveryError:
        logger.warning("Worker OTP delivery failed")
    return WorkerOtpRequestResponse(
        message=_GENERIC_OTP_REQUEST_MESSAGE,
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
    authentication = verify_worker_otp(
        db,
        phone_number=payload.phone_number,
        otp_code=payload.otp,
        client_ip=_client_ip(request),
    )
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
