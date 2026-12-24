import hashlib
import hmac
import ipaddress
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.worker import Worker
from app.models.worker_login_request import (
    WorkerLoginRequest,
    WorkerLoginRequestState,
)
from app.models.worker_otp_challenge import (
    WorkerOtpChallenge,
    WorkerOtpDeliveryState,
    WorkerOtpPurpose,
)
from app.models.worker_otp_rate_limit import WorkerOtpRateLimitBucket
from app.services.user_service import normalize_whatsapp_number
from app.services.whatsapp_outbox_service import (
    enqueue_worker_otp_template_notification,
    enqueue_worker_otp_text_notification,
)
from app.services.worker_otp_encryption import (
    encrypt_worker_otp_delivery_material,
)


@dataclass(frozen=True)
class WorkerOtpRequestResult:
    accepted: bool = True


@dataclass(frozen=True)
class WorkerOtpAuthenticationResult:
    worker_id: uuid.UUID
    token_version: int


_GENERIC_REQUEST_RESULT = WorkerOtpRequestResult()


class WorkerOtpConfigurationError(RuntimeError):
    """Raised when Worker OTP cannot be securely configured."""


class WorkerOtpPersistenceError(RuntimeError):
    """Raised when Worker OTP persistence fails without exposing DB details."""


def generate_worker_otp() -> str:
    """Generate a zero-padded six-digit OTP using a cryptographic RNG."""
    return f"{secrets.randbelow(1_000_000):06d}"


def _digest_secret(settings: Settings) -> bytes:
    secret = settings.worker_otp_digest_secret
    if secret is None:
        raise WorkerOtpConfigurationError(
            "Worker OTP digest secret is not configured"
        )
    value = secret.get_secret_value()
    encoded = value.encode("utf-8")
    if len(encoded) < 32:
        raise WorkerOtpConfigurationError(
            "Worker OTP digest secret must contain at least 32 bytes"
        )
    return encoded


def check_worker_otp_request_rate_limits(
    db: Session,
    *,
    settings: Settings,
    normalized_phone: str,
    client_ip: str,
) -> bool:
    secret = _digest_secret(settings)
    return _check_rate_limits(
        db,
        settings=settings,
        secret=secret,
        scope_prefix="REQUEST",
        normalized_phone=normalized_phone,
        client_ip=client_ip,
    )


def _require_otp_delivery_configuration(
    settings: Settings,
    *,
    delivery_mode: str | None = None,
) -> bytes:
    selected_mode = delivery_mode or settings.worker_otp_delivery_mode
    if selected_mode not in {"whatsapp_template", "whatsapp_text"}:
        raise WorkerOtpConfigurationError("Worker OTP delivery is unavailable")

    required_settings = [
        settings.worker_otp_encryption_key,
        settings.whatsapp_access_token,
        settings.whatsapp_phone_number_id,
        settings.whatsapp_api_version,
    ]
    if selected_mode == "whatsapp_template":
        required_settings.extend(
            [
                settings.worker_otp_auth_template_name,
                settings.worker_otp_auth_template_language_code,
            ]
        )
    if any(value is None or not str(value).strip() for value in required_settings):
        raise WorkerOtpConfigurationError(
            "Worker OTP delivery configuration is incomplete"
        )
    return _digest_secret(settings)


def _otp_digest(
    secret: bytes,
    *,
    worker_id: uuid.UUID,
    challenge_id: uuid.UUID,
    purpose: WorkerOtpPurpose,
    otp_code: str,
) -> str:
    message = (
        "worker-otp-v1\0"
        f"{purpose.value}\0{worker_id}\0{challenge_id}\0{otp_code}"
    ).encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def _rate_limit_key_digest(
    secret: bytes,
    *,
    scope: str,
    value: str,
) -> str:
    message = f"worker-otp-rate-v1\0{scope}\0{value}".encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def _normalize_client_ip(client_ip: str) -> str:
    try:
        return ipaddress.ip_address(client_ip).compressed
    except ValueError:
        raise ValueError("Invalid client IP address") from None


def _database_now(
    db: Session,
    now: datetime | None,
) -> datetime:
    if now is not None:
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        return now.astimezone(UTC)

    database_time = db.scalar(select(func.now()))
    if not isinstance(database_time, datetime):
        raise TypeError("Database clock did not return a datetime")
    if database_time.tzinfo is None or database_time.utcoffset() is None:
        raise RuntimeError("Database clock did not return a timezone")
    return database_time.astimezone(UTC)


def _consume_rate_limit_bucket(
    db: Session,
    *,
    scope: str,
    key_digest: str,
    limit: int,
    window_seconds: int,
) -> bool:
    now = func.now()
    reset_window = WorkerOtpRateLimitBucket.window_expires_at <= now
    statement = (
        insert(WorkerOtpRateLimitBucket)
        .values(
            id=uuid.uuid4(),
            scope=scope,
            key_digest=key_digest,
            request_count=1,
            window_started_at=now,
            window_expires_at=now + timedelta(seconds=window_seconds),
        )
        .on_conflict_do_update(
            index_elements=[
                WorkerOtpRateLimitBucket.scope,
                WorkerOtpRateLimitBucket.key_digest,
            ],
            set_={
                "request_count": case(
                    (reset_window, 1),
                    else_=WorkerOtpRateLimitBucket.request_count + 1,
                ),
                "window_started_at": case(
                    (reset_window, now),
                    else_=WorkerOtpRateLimitBucket.window_started_at,
                ),
                "window_expires_at": case(
                    (
                        reset_window,
                        now + timedelta(seconds=window_seconds),
                    ),
                    else_=WorkerOtpRateLimitBucket.window_expires_at,
                ),
                "updated_at": now,
            },
        )
        .returning(WorkerOtpRateLimitBucket.request_count)
    )
    request_count = db.scalar(statement)
    if request_count is None:
        raise RuntimeError("Unable to update Worker OTP rate limit")
    return request_count <= limit


def _check_rate_limits(
    db: Session,
    *,
    settings: Settings,
    secret: bytes,
    scope_prefix: str,
    normalized_phone: str,
    client_ip: str,
) -> bool:
    if scope_prefix == "REQUEST":
        phone_limit = settings.worker_otp_request_phone_limit
        ip_limit = settings.worker_otp_request_ip_limit
    elif scope_prefix == "VERIFY":
        phone_limit = settings.worker_otp_verify_phone_limit
        ip_limit = settings.worker_otp_verify_ip_limit
    else:
        raise ValueError("Unsupported Worker OTP rate limit scope")

    within_limits = True
    try:
        within_limits = _consume_rate_limit_bucket(
            db,
            scope=f"{scope_prefix}_PHONE",
            key_digest=_rate_limit_key_digest(
                secret,
                scope=f"{scope_prefix}_PHONE",
                value=normalized_phone,
            ),
            limit=phone_limit,
            window_seconds=settings.worker_otp_rate_limit_window_seconds,
        ) and within_limits
        within_limits = _consume_rate_limit_bucket(
            db,
            scope=f"{scope_prefix}_IP",
            key_digest=_rate_limit_key_digest(
                secret,
                scope=f"{scope_prefix}_IP",
                value=client_ip,
            ),
            limit=ip_limit,
            window_seconds=settings.worker_otp_rate_limit_window_seconds,
        ) and within_limits
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise WorkerOtpPersistenceError(
            "Worker OTP rate limiting could not be persisted."
        ) from None
    except Exception:
        db.rollback()
        raise
    return within_limits


def request_worker_otp(
    db: Session,
    *,
    phone_number: str,
    client_ip: str,
    now: datetime | None = None,
) -> WorkerOtpRequestResult:
    """Atomically enqueue a login OTP for an existing active Worker."""
    settings = get_settings()
    secret = _require_otp_delivery_configuration(settings)
    normalized_phone = normalize_whatsapp_number(phone_number)
    normalized_ip = _normalize_client_ip(client_ip)

    if not _check_rate_limits(
        db,
        settings=settings,
        secret=secret,
        scope_prefix="REQUEST",
        normalized_phone=normalized_phone,
        client_ip=normalized_ip,
    ):
        return _GENERIC_REQUEST_RESULT
    issued_at = _database_now(db, now)
    try:
        worker = db.scalar(
            select(Worker)
            .where(Worker.phone_number == normalized_phone)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if worker is None or not worker.is_active:
            db.commit()
            return _GENERIC_REQUEST_RESULT

        active_challenges = db.scalars(
            select(WorkerOtpChallenge)
            .where(
                WorkerOtpChallenge.worker_id == worker.id,
                WorkerOtpChallenge.purpose == WorkerOtpPurpose.LOGIN,
                WorkerOtpChallenge.consumed_at.is_(None),
                WorkerOtpChallenge.superseded_at.is_(None),
            )
            .with_for_update()
        ).all()
        for challenge in active_challenges:
            if challenge.expires_at <= issued_at:
                challenge.superseded_at = issued_at
                challenge.delivery_ciphertext = None

        latest_challenge = db.scalar(
            select(WorkerOtpChallenge)
            .where(
                WorkerOtpChallenge.worker_id == worker.id,
                WorkerOtpChallenge.purpose == WorkerOtpPurpose.LOGIN,
            )
            .order_by(WorkerOtpChallenge.created_at.desc())
            .limit(1)
            .with_for_update()
        )
        cooldown_edge = issued_at - timedelta(
            seconds=settings.worker_otp_resend_cooldown_seconds
        )
        if (
            latest_challenge is not None
            and latest_challenge.delivery_state is WorkerOtpDeliveryState.SENDING
            and latest_challenge.expires_at > issued_at
            and latest_challenge.superseded_at is None
        ):
            db.commit()
            return _GENERIC_REQUEST_RESULT
        if (
            latest_challenge is not None
            and latest_challenge.created_at > cooldown_edge
        ):
            db.commit()
            return _GENERIC_REQUEST_RESULT

        for challenge in active_challenges:
            challenge.superseded_at = issued_at
            challenge.delivery_ciphertext = None

        challenge = _new_worker_otp_challenge(
            worker=worker,
            login_request_id=None,
            issued_at=issued_at,
            settings=settings,
            secret=secret,
        )
        db.add(challenge)
        enqueue_worker_otp_template_notification(
            db,
            challenge=challenge,
            recipient=normalized_phone,
            template_name=settings.worker_otp_auth_template_name,
            language_code=settings.worker_otp_auth_template_language_code,
        )
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise WorkerOtpPersistenceError(
            "Worker OTP request could not be persisted."
        ) from None
    except Exception:
        db.rollback()
        raise

    return _GENERIC_REQUEST_RESULT


def _new_worker_otp_challenge(
    *,
    worker: Worker,
    login_request_id: uuid.UUID | None,
    issued_at: datetime,
    settings: Settings,
    secret: bytes,
) -> WorkerOtpChallenge:
    otp_code = generate_worker_otp()
    challenge_id = uuid.uuid4()
    try:
        return WorkerOtpChallenge(
            id=challenge_id,
            worker_id=worker.id,
            login_request_id=login_request_id,
            purpose=WorkerOtpPurpose.LOGIN,
            otp_digest=_otp_digest(
                secret,
                worker_id=worker.id,
                challenge_id=challenge_id,
                purpose=WorkerOtpPurpose.LOGIN,
                otp_code=otp_code,
            ),
            delivery_ciphertext=encrypt_worker_otp_delivery_material(
                otp_code,
                worker_id=worker.id,
                challenge_id=challenge_id,
                purpose=WorkerOtpPurpose.LOGIN,
                settings=settings,
            ),
            created_at=issued_at,
            expires_at=issued_at
            + timedelta(seconds=settings.worker_otp_expiry_seconds),
            failed_attempt_count=0,
            max_attempts=settings.worker_otp_max_attempts,
            delivery_state=WorkerOtpDeliveryState.QUEUED,
        )
    finally:
        otp_code = ""


def issue_worker_otp_for_confirmed_login_request(
    db: Session,
    *,
    worker_id: uuid.UUID,
    login_request_id: uuid.UUID,
    now: datetime,
) -> WorkerOtpChallenge:
    """Create the OTP bound to a WhatsApp-confirmed portal login request."""
    settings = get_settings()
    secret = _require_otp_delivery_configuration(
        settings,
        delivery_mode="whatsapp_text",
    )
    issued_at = _database_now(db, now)
    worker = db.scalar(
        select(Worker)
        .where(Worker.id == worker_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if worker is None or not worker.is_active:
        raise WorkerOtpPersistenceError(
            "Worker OTP request could not be persisted."
        )

    active_challenges = db.scalars(
        select(WorkerOtpChallenge)
        .where(
            WorkerOtpChallenge.worker_id == worker.id,
            WorkerOtpChallenge.purpose == WorkerOtpPurpose.LOGIN,
            WorkerOtpChallenge.consumed_at.is_(None),
            WorkerOtpChallenge.superseded_at.is_(None),
        )
        .with_for_update()
    ).all()
    if any(
        challenge.delivery_state is WorkerOtpDeliveryState.SENDING
        and challenge.expires_at > issued_at
        for challenge in active_challenges
    ):
        raise WorkerOtpPersistenceError(
            "Worker OTP delivery is currently in progress."
        )
    for existing in active_challenges:
        existing.superseded_at = issued_at
        existing.delivery_ciphertext = None

    challenge = _new_worker_otp_challenge(
        worker=worker,
        login_request_id=login_request_id,
        issued_at=issued_at,
        settings=settings,
        secret=secret,
    )
    db.add(challenge)
    enqueue_worker_otp_text_notification(
        db,
        challenge=challenge,
        recipient=worker.phone_number,
    )
    return challenge


def verify_worker_otp(
    db: Session,
    *,
    phone_number: str,
    otp_code: str,
    client_ip: str,
    login_request_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> WorkerOtpAuthenticationResult | None:
    """Consume a valid login OTP and return its locked Worker snapshot."""
    if not isinstance(login_request_id, uuid.UUID):
        return None

    settings = get_settings()
    secret = _require_otp_delivery_configuration(settings)
    normalized_phone = normalize_whatsapp_number(phone_number)
    normalized_ip = _normalize_client_ip(client_ip)

    if not _check_rate_limits(
        db,
        settings=settings,
        secret=secret,
        scope_prefix="VERIFY",
        normalized_phone=normalized_phone,
        client_ip=normalized_ip,
    ):
        return None

    verification_time = _database_now(db, now)
    try:
        worker = db.scalar(
            select(Worker)
            .where(Worker.phone_number == normalized_phone)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if worker is None:
            db.commit()
            return None

        login_request = db.scalar(
            select(WorkerLoginRequest)
            .where(
                WorkerLoginRequest.id == login_request_id,
                WorkerLoginRequest.worker_id == worker.id,
                WorkerLoginRequest.state == WorkerLoginRequestState.CONFIRMED,
                WorkerLoginRequest.confirmed_at.is_not(None),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if login_request is None:
            db.commit()
            return None

        challenge = db.scalar(
            select(WorkerOtpChallenge)
            .where(
                WorkerOtpChallenge.worker_id == worker.id,
                WorkerOtpChallenge.purpose == WorkerOtpPurpose.LOGIN,
                WorkerOtpChallenge.login_request_id == login_request_id,
                WorkerOtpChallenge.consumed_at.is_(None),
                WorkerOtpChallenge.superseded_at.is_(None),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if challenge is None:
            db.commit()
            return None

        if not worker.is_active:
            challenge.superseded_at = verification_time
            challenge.delivery_ciphertext = None
            db.commit()
            return None

        if (
            challenge.delivery_state
            not in {
                WorkerOtpDeliveryState.API_ACCEPTED,
                WorkerOtpDeliveryState.DELIVERED,
            }
            or challenge.expires_at <= verification_time
            or challenge.failed_attempt_count >= challenge.max_attempts
        ):
            if challenge.expires_at <= verification_time:
                challenge.superseded_at = verification_time
                challenge.delivery_ciphertext = None
            db.commit()
            return None

        candidate_digest = _otp_digest(
            secret,
            worker_id=worker.id,
            challenge_id=challenge.id,
            purpose=challenge.purpose,
            otp_code=otp_code,
        )
        if not hmac.compare_digest(challenge.otp_digest, candidate_digest):
            challenge.failed_attempt_count += 1
            if challenge.failed_attempt_count >= challenge.max_attempts:
                challenge.superseded_at = verification_time
                challenge.delivery_ciphertext = None
            db.commit()
            return None

        authentication_result = WorkerOtpAuthenticationResult(
            worker_id=worker.id,
            token_version=worker.token_version,
        )
        challenge.consumed_at = verification_time
        challenge.delivery_ciphertext = None
        db.commit()
        return authentication_result
    except SQLAlchemyError:
        db.rollback()
        raise WorkerOtpPersistenceError(
            "Worker OTP verification could not be persisted."
        ) from None
    except Exception:
        db.rollback()
        raise
