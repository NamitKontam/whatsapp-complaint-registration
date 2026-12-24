import hmac
import ipaddress
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.worker import Worker
from app.models.worker_login_request import (
    WorkerLoginRequest,
    WorkerLoginRequestState,
)
from app.schemas.whatsapp_message import IncomingWhatsAppMessage
from app.services.user_service import normalize_whatsapp_number
from app.services.worker_login_code import (
    digest_worker_login_code,
    generate_worker_login_code,
)
from app.services.worker_otp_service import (
    WorkerOtpConfigurationError,
    WorkerOtpPersistenceError,
    _require_otp_delivery_configuration,
    check_worker_otp_request_rate_limits,
    issue_worker_otp_for_confirmed_login_request,
)


@dataclass(frozen=True)
class WorkerLoginRequestResult:
    login_request_id: uuid.UUID
    whatsapp_link: str


class WorkerLoginConfigurationError(RuntimeError):
    """Raised when the Worker login challenge cannot be configured securely."""


def _database_now(db: Session, value: datetime | None) -> datetime:
    current_time = value if value is not None else db.scalar(select(func.now()))
    if not isinstance(current_time, datetime):
        raise TypeError("Database clock did not return a datetime")
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime")
    return current_time.astimezone(UTC)


def _client_ip(value: str) -> str:
    try:
        return ipaddress.ip_address(value).compressed
    except ValueError:
        raise ValueError("Invalid client IP address") from None


def _whatsapp_link(settings: Settings, code: str) -> str:
    display_number = settings.whatsapp_business_display_number
    if not display_number:
        raise WorkerLoginConfigurationError(
            "WhatsApp business display number is not configured."
        )
    try:
        normalized_display_number = normalize_whatsapp_number(display_number)
    except ValueError:
        raise WorkerLoginConfigurationError(
            "WhatsApp business display number is invalid."
        ) from None
    text = quote(f"LOGIN {code}", safe="")
    return f"https://wa.me/{normalized_display_number[1:]}?text={text}"


def _decoy_result(settings: Settings) -> WorkerLoginRequestResult:
    code = generate_worker_login_code()
    return WorkerLoginRequestResult(
        login_request_id=uuid.uuid4(),
        whatsapp_link=_whatsapp_link(settings, code),
    )


def create_worker_login_request(
    db: Session,
    *,
    phone_number: str,
    client_ip: str,
    now: datetime | None = None,
) -> WorkerLoginRequestResult:
    """Persist a pending login challenge without issuing an OTP."""
    settings = get_settings()
    if settings.worker_otp_delivery_mode != "whatsapp_text":
        raise WorkerLoginConfigurationError(
            "Worker login text delivery is unavailable."
        )
    try:
        _require_otp_delivery_configuration(
            settings,
            delivery_mode="whatsapp_text",
        )
    except WorkerOtpConfigurationError as error:
        raise WorkerLoginConfigurationError(
            "Worker login request configuration is incomplete."
        ) from error

    normalized_phone = normalize_whatsapp_number(phone_number)
    normalized_ip = _client_ip(client_ip)
    decoy = _decoy_result(settings)
    try:
        within_limits = check_worker_otp_request_rate_limits(
            db,
            settings=settings,
            normalized_phone=normalized_phone,
            client_ip=normalized_ip,
        )
        if not within_limits:
            return decoy

        created_at = _database_now(db, now)
        worker = db.scalar(
            select(Worker)
            .where(Worker.phone_number == normalized_phone)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if worker is None or not worker.is_active:
            db.commit()
            return decoy

        pending_requests = db.scalars(
            select(WorkerLoginRequest)
            .where(
                WorkerLoginRequest.worker_id == worker.id,
                WorkerLoginRequest.state == WorkerLoginRequestState.PENDING,
            )
            .with_for_update()
        ).all()
        for pending_request in pending_requests:
            pending_request.state = (
                WorkerLoginRequestState.EXPIRED
                if pending_request.expires_at <= created_at
                else WorkerLoginRequestState.SUPERSEDED
            )

        request_code = generate_worker_login_code()
        request_id = uuid.uuid4()
        login_request = WorkerLoginRequest(
            id=request_id,
            worker_id=worker.id,
            request_code_digest=digest_worker_login_code(
                request_code,
                settings,
            ),
            state=WorkerLoginRequestState.PENDING,
            created_at=created_at,
            expires_at=created_at
            + timedelta(seconds=settings.worker_login_request_expiry_seconds),
        )
        db.add(login_request)
        db.commit()
        return WorkerLoginRequestResult(
            login_request_id=request_id,
            whatsapp_link=_whatsapp_link(settings, request_code),
        )
    except SQLAlchemyError:
        db.rollback()
        raise WorkerOtpPersistenceError(
            "Worker login request could not be persisted."
        ) from None
    except Exception:
        db.rollback()
        raise


def confirm_worker_login_request(
    db: Session,
    *,
    message: IncomingWhatsAppMessage,
    now: datetime | None = None,
) -> bool:
    """Consume a matching worker command and atomically enqueue its OTP."""
    if not message.is_worker_login_command:
        return False
    code_digest = message.login_request_code_digest
    if code_digest is None:
        return True

    try:
        sender = normalize_whatsapp_number(message.whatsapp_number)
    except ValueError:
        return True

    try:
        request_worker_id = db.scalar(
            select(WorkerLoginRequest.worker_id).where(
                WorkerLoginRequest.request_code_digest == code_digest,
            )
        )
        if request_worker_id is None:
            db.commit()
            return True

        worker = db.scalar(
            select(Worker)
            .where(Worker.id == request_worker_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        login_request = db.scalar(
            select(WorkerLoginRequest)
            .where(
                WorkerLoginRequest.worker_id == request_worker_id,
                WorkerLoginRequest.request_code_digest == code_digest,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if login_request is None or worker is None:
            db.commit()
            return True
        if not hmac.compare_digest(login_request.request_code_digest, code_digest):
            db.commit()
            return True
        if sender != worker.phone_number:
            db.commit()
            return True
        if login_request.state is not WorkerLoginRequestState.PENDING:
            db.commit()
            return True

        confirmed_at = _database_now(db, now)
        if login_request.expires_at <= confirmed_at:
            login_request.state = WorkerLoginRequestState.EXPIRED
            db.commit()
            return True
        if not worker.is_active:
            login_request.state = WorkerLoginRequestState.SUPERSEDED
            db.commit()
            return True

        login_request.state = WorkerLoginRequestState.CONFIRMED
        login_request.confirmed_at = confirmed_at
        issue_worker_otp_for_confirmed_login_request(
            db,
            worker_id=worker.id,
            login_request_id=login_request.id,
            now=confirmed_at,
        )
        db.commit()
        return True
    except SQLAlchemyError:
        db.rollback()
        raise WorkerOtpPersistenceError(
            "Worker login confirmation could not be persisted."
        ) from None
    except Exception:
        db.rollback()
        raise