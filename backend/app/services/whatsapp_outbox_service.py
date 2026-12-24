import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from math import isfinite

from pydantic import ValidationError
from sqlalchemy import and_, case, or_, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundMessageType,
    OutboundWhatsAppMessage,
)
from app.models.worker import Worker
from app.models.worker_invitation import WorkerInvitation
from app.models.worker_otp_challenge import (
    WorkerOtpChallenge,
    WorkerOtpDeliveryState,
    WorkerOtpPurpose,
)
from app.schemas.whatsapp_template import WhatsAppTemplateSendRequest
from app.services.user_service import normalize_whatsapp_number
from app.services.whatsapp_sender_service import (
    WhatsAppRetryableSendError,
    WhatsAppSendError,
    WhatsAppUncertainSendError,
    send_whatsapp_interactive_message,
    send_whatsapp_list_message,
    send_whatsapp_template_message,
    send_whatsapp_text_message,
)
from app.services.worker_otp_encryption import (
    WorkerOtpEncryptionError,
    decrypt_worker_otp_delivery_material,
)


def _normalize_now(now: datetime | None) -> datetime:
    value = now or datetime.now(UTC)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime")
    return value.astimezone(UTC)


def _retry_after_at(value: str | None, now: datetime) -> datetime | None:
    if not value:
        return None

    try:
        seconds = float(value)
        if not isfinite(seconds):
            return None
        if seconds <= 0:
            return now
        try:
            return now + timedelta(seconds=seconds)
        except OverflowError:
            return datetime.max.replace(tzinfo=UTC)
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None

    if retry_at.tzinfo is None:
        retry_at = retry_at.replace(tzinfo=UTC)
    try:
        retry_at = retry_at.astimezone(UTC)
    except OverflowError:
        return datetime.max.replace(tzinfo=UTC)
    return max(now, retry_at)


def _add_seconds_safely(value: datetime, seconds: float) -> datetime:
    try:
        return value + timedelta(seconds=seconds)
    except OverflowError:
        return datetime.max.replace(tzinfo=UTC)


def _next_retry_at(
    attempts: int,
    *,
    base_seconds: int,
    max_seconds: int,
    retry_after: str | None,
    now: datetime,
) -> datetime:
    delay = min(base_seconds, max_seconds)
    for _ in range(max(0, attempts - 1)):
        delay = min(delay * 2, max_seconds)

    backoff_at = _add_seconds_safely(now, delay)
    retry_after_at = _retry_after_at(retry_after, now)
    maximum_at = _add_seconds_safely(now, max_seconds)
    return min(max(backoff_at, retry_after_at or backoff_at), maximum_at)


def _set_safe_retry(
    outbound_message: OutboundWhatsAppMessage,
    error: WhatsAppRetryableSendError,
    *,
    now: datetime,
    redact_error: bool = False,
    safe_error: str | None = None,
) -> None:
    settings = get_settings()
    outbound_message.last_error = (
        safe_error or "Worker OTP send failed before provider acceptance."
        if redact_error
        else str(error)
    )

    if outbound_message.attempts >= settings.whatsapp_outbox_max_attempts:
        outbound_message.status = OutboundMessageStatus.FAILED
        outbound_message.next_attempt_at = None
        return

    outbound_message.next_attempt_at = _next_retry_at(
        outbound_message.attempts,
        base_seconds=settings.whatsapp_outbox_retry_base_seconds,
        max_seconds=settings.whatsapp_outbox_retry_max_seconds,
        retry_after=error.retry_after,
        now=now,
    )
    outbound_message.status = OutboundMessageStatus.RETRY_SCHEDULED


def _fail_worker_otp_dispatch(
    db: Session,
    *,
    outbound_message: OutboundWhatsAppMessage,
    challenge: WorkerOtpChallenge | None,
    now: datetime,
    error: str,
) -> bool:
    outbound_message.status = OutboundMessageStatus.FAILED
    outbound_message.next_attempt_at = None
    outbound_message.last_error = error
    if challenge is not None:
        challenge.delivery_ciphertext = None
        if challenge.delivery_state is not WorkerOtpDeliveryState.API_ACCEPTED:
            challenge.delivery_state = WorkerOtpDeliveryState.FAILED
        if challenge.consumed_at is None and challenge.superseded_at is None:
            challenge.superseded_at = now
    db.commit()
    return False


def cleanup_expired_worker_otp_delivery_material(
    db: Session,
    *,
    now: datetime | None = None,
) -> int:
    """Erase expired delivery ciphertext and retire expired challenges."""

    cleanup_time = _normalize_now(now)
    expired_challenge_ids = select(WorkerOtpChallenge.id).where(
        WorkerOtpChallenge.expires_at <= cleanup_time
    )
    db.execute(
        update(OutboundWhatsAppMessage)
        .where(
            OutboundWhatsAppMessage.worker_otp_challenge_id.in_(expired_challenge_ids),
            OutboundWhatsAppMessage.status.in_(
                [
                    OutboundMessageStatus.PENDING,
                    OutboundMessageStatus.RETRY_SCHEDULED,
                ]
            ),
        )
        .values(
            status=OutboundMessageStatus.FAILED,
            next_attempt_at=None,
            last_error="Worker OTP challenge expired before delivery.",
        )
        .execution_options(synchronize_session=False)
    )
    result = db.execute(
        update(WorkerOtpChallenge)
        .where(
            WorkerOtpChallenge.expires_at <= cleanup_time,
            or_(
                WorkerOtpChallenge.delivery_ciphertext.is_not(None),
                and_(
                    WorkerOtpChallenge.consumed_at.is_(None),
                    WorkerOtpChallenge.superseded_at.is_(None),
                ),
            ),
        )
        .values(
            delivery_ciphertext=None,
            superseded_at=case(
                (
                    and_(
                        WorkerOtpChallenge.consumed_at.is_(None),
                        WorkerOtpChallenge.superseded_at.is_(None),
                    ),
                    cleanup_time,
                ),
                else_=WorkerOtpChallenge.superseded_at,
            ),
        )
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return result.rowcount or 0


def _lock_worker_and_otp_challenge(
    db: Session,
    *,
    challenge_id: uuid.UUID,
) -> tuple[uuid.UUID | None, Worker | None, WorkerOtpChallenge | None]:
    worker_id = db.scalar(
        select(WorkerOtpChallenge.worker_id).where(
            WorkerOtpChallenge.id == challenge_id
        )
    )
    if worker_id is None:
        return None, None, None

    worker = db.scalar(
        select(Worker)
        .where(Worker.id == worker_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    challenge = db.scalar(
        select(WorkerOtpChallenge)
        .where(WorkerOtpChallenge.id == challenge_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return worker_id, worker, challenge


def _worker_phone_matches_recipient(
    worker: Worker | None,
    recipient: str,
) -> bool:
    if worker is None or not worker.is_active:
        return False
    try:
        return normalize_whatsapp_number(worker.phone_number) == recipient
    except ValueError:
        return False


async def _dispatch_worker_otp_message(
    db: Session,
    outbound_message: OutboundWhatsAppMessage,
    *,
    now: datetime,
) -> bool:
    settings = get_settings()
    challenge_id = outbound_message.worker_otp_challenge_id
    if challenge_id is None:
        return _fail_worker_otp_dispatch(
            db,
            outbound_message=outbound_message,
            challenge=None,
            now=now,
            error="Worker OTP challenge is missing.",
        )

    worker_id, worker, challenge = _lock_worker_and_otp_challenge(
        db,
        challenge_id=challenge_id,
    )
    if challenge is None:
        return _fail_worker_otp_dispatch(
            db,
            outbound_message=outbound_message,
            challenge=None,
            now=now,
            error="Worker OTP challenge is missing.",
        )

    if worker_id is None or challenge.worker_id != worker_id or worker is None:
        return _fail_worker_otp_dispatch(
            db,
            outbound_message=outbound_message,
            challenge=challenge,
            now=now,
            error="Worker OTP challenge is not eligible for delivery.",
        )

    if outbound_message.message_type not in {
        OutboundMessageType.TEXT,
        OutboundMessageType.TEMPLATE,
    }:
        return _fail_worker_otp_dispatch(
            db,
            outbound_message=outbound_message,
            challenge=challenge,
            now=now,
            error="Worker OTP outbox message type is invalid.",
        )

    if outbound_message.message_type is OutboundMessageType.TEMPLATE:
        try:
            template_request = WhatsAppTemplateSendRequest(
                recipient=outbound_message.recipient,
                template_name=outbound_message.template_name,
                language_code=outbound_message.template_language_code,
            )
        except ValidationError:
            return _fail_worker_otp_dispatch(
                db,
                outbound_message=outbound_message,
                challenge=challenge,
                now=now,
                error="Worker OTP template metadata is invalid.",
            )

        if (
            settings.worker_otp_delivery_mode != "whatsapp_template"
            or settings.worker_otp_auth_template_name is None
            or settings.worker_otp_auth_template_language_code is None
            or template_request.template_name
            != settings.worker_otp_auth_template_name
            or template_request.language_code
            != settings.worker_otp_auth_template_language_code
        ):
            return _fail_worker_otp_dispatch(
                db,
                outbound_message=outbound_message,
                challenge=challenge,
                now=now,
                error="Worker OTP template configuration is invalid.",
            )
        recipient = template_request.recipient
    else:
        if (
            settings.worker_otp_delivery_mode != "whatsapp_text"
            or outbound_message.body != "Worker login verification code"
            or outbound_message.template_name is not None
            or outbound_message.template_language_code is not None
        ):
            return _fail_worker_otp_dispatch(
                db,
                outbound_message=outbound_message,
                challenge=challenge,
                now=now,
                error="Worker OTP text delivery configuration is invalid.",
            )
        recipient = outbound_message.recipient

    if (
        challenge.purpose is not WorkerOtpPurpose.LOGIN
        or challenge.consumed_at is not None
        or challenge.superseded_at is not None
        or challenge.expires_at <= now
        or challenge.failed_attempt_count >= challenge.max_attempts
        or challenge.delivery_state is not WorkerOtpDeliveryState.QUEUED
        or challenge.delivery_ciphertext is None
        or not _worker_phone_matches_recipient(
            worker,
            recipient,
        )
    ):
        return _fail_worker_otp_dispatch(
            db,
            outbound_message=outbound_message,
            challenge=challenge,
            now=now,
            error="Worker OTP challenge is not eligible for delivery.",
        )

    if (
        outbound_message.status is OutboundMessageStatus.PENDING
        and outbound_message.attempts > 0
    ):
        outbound_message.status = OutboundMessageStatus.UNCERTAIN
        outbound_message.next_attempt_at = None
        outbound_message.last_error = "A prior Worker OTP send outcome is unknown."
        challenge.delivery_state = WorkerOtpDeliveryState.UNCERTAIN
        challenge.delivery_ciphertext = None
        db.commit()
        return False

    if outbound_message.attempts >= settings.whatsapp_outbox_max_attempts:
        return _fail_worker_otp_dispatch(
            db,
            outbound_message=outbound_message,
            challenge=challenge,
            now=now,
            error="Maximum Worker OTP send attempts reached.",
        )

    outbound_message.attempts += 1
    outbound_message.status = OutboundMessageStatus.UNCERTAIN
    outbound_message.last_attempt_at = now
    outbound_message.next_attempt_at = None
    outbound_message.last_error = (
        "Worker OTP send attempt started; provider acceptance is unconfirmed."
    )
    challenge.delivery_state = WorkerOtpDeliveryState.SENDING
    db.commit()

    locked_worker_id, worker, challenge = _lock_worker_and_otp_challenge(
        db,
        challenge_id=challenge_id,
    )
    outcome_time = max(now, datetime.now(UTC))
    if (
        challenge is None
        or locked_worker_id != worker_id
        or challenge.worker_id != locked_worker_id
        or challenge.delivery_state is not WorkerOtpDeliveryState.SENDING
        or challenge.purpose is not WorkerOtpPurpose.LOGIN
        or challenge.consumed_at is not None
        or challenge.superseded_at is not None
        or challenge.expires_at <= outcome_time
        or challenge.failed_attempt_count >= challenge.max_attempts
        or challenge.delivery_ciphertext is None
        or not _worker_phone_matches_recipient(
            worker,
            recipient,
        )
    ):
        return _fail_worker_otp_dispatch(
            db,
            outbound_message=outbound_message,
            challenge=challenge,
            now=outcome_time,
            error="Worker OTP challenge became ineligible before sending.",
        )

    try:
        otp_code = decrypt_worker_otp_delivery_material(
            challenge.delivery_ciphertext,
            worker_id=challenge.worker_id,
            challenge_id=challenge.id,
            purpose=challenge.purpose,
            settings=settings,
        )
    except WorkerOtpEncryptionError:
        return _fail_worker_otp_dispatch(
            db,
            outbound_message=outbound_message,
            challenge=challenge,
            now=outcome_time,
            error="Worker OTP delivery material could not be authenticated.",
        )

    body_parameters = []
    text = ""
    try:
        if outbound_message.message_type is OutboundMessageType.TEMPLATE:
            body_parameters = [otp_code]
            otp_code = ""
            response = await send_whatsapp_template_message(
                recipient=recipient,
                template_name=template_request.template_name,
                language_code=template_request.language_code,
                body_parameters=body_parameters,
            )
        else:
            text = f"Your Worker login code is {otp_code}."
            otp_code = ""
            response = await send_whatsapp_text_message(
                recipient=recipient,
                text=text,
            )
    except asyncio.CancelledError:
        outbound_message.status = OutboundMessageStatus.UNCERTAIN
        outbound_message.next_attempt_at = None
        outbound_message.last_error = (
            "Worker OTP send outcome is uncertain; automatic retry is disabled."
        )
        challenge.delivery_state = WorkerOtpDeliveryState.UNCERTAIN
        challenge.delivery_ciphertext = None
        db.commit()
        raise
    except WhatsAppRetryableSendError as exc:
        outcome_time = max(outcome_time, datetime.now(UTC))
        _set_safe_retry(
            outbound_message,
            exc,
            now=outcome_time,
            redact_error=True,
        )
        if (
            outbound_message.status is OutboundMessageStatus.RETRY_SCHEDULED
            and challenge.expires_at > outcome_time
            and challenge.superseded_at is None
            and worker.is_active
        ):
            challenge.delivery_state = WorkerOtpDeliveryState.QUEUED
        else:
            outbound_message.status = OutboundMessageStatus.FAILED
            outbound_message.next_attempt_at = None
            outbound_message.last_error = (
                "Worker OTP retry is no longer safe or eligible."
            )
            challenge.delivery_state = WorkerOtpDeliveryState.FAILED
            challenge.superseded_at = challenge.superseded_at or outcome_time
            challenge.delivery_ciphertext = None
        db.commit()
        return False
    except WhatsAppUncertainSendError:
        outbound_message.status = OutboundMessageStatus.UNCERTAIN
        outbound_message.next_attempt_at = None
        outbound_message.last_error = (
            "Worker OTP send outcome is uncertain; automatic retry is disabled."
        )
        challenge.delivery_state = WorkerOtpDeliveryState.UNCERTAIN
        challenge.delivery_ciphertext = None
        db.commit()
        return False
    except WhatsAppSendError:
        outbound_message.status = OutboundMessageStatus.FAILED
        outbound_message.next_attempt_at = None
        outbound_message.last_error = (
            "Meta rejected the Worker OTP template."
            if outbound_message.message_type is OutboundMessageType.TEMPLATE
            else "Meta rejected the Worker OTP text message."
        )
        challenge.delivery_state = WorkerOtpDeliveryState.FAILED
        challenge.superseded_at = challenge.superseded_at or outcome_time
        challenge.delivery_ciphertext = None
        db.commit()
        return False
    except Exception:  # noqa: BLE001
        outbound_message.status = OutboundMessageStatus.UNCERTAIN
        outbound_message.next_attempt_at = None
        outbound_message.last_error = (
            "Worker OTP send outcome is unknown; automatic retry is disabled."
        )
        challenge.delivery_state = WorkerOtpDeliveryState.UNCERTAIN
        challenge.delivery_ciphertext = None
        db.commit()
        return False
    finally:
        if outbound_message.message_type is OutboundMessageType.TEMPLATE:
            body_parameters.clear()
        else:
            text = ""

    if not isinstance(response, dict):
        response = {}
    messages = response.get("messages")
    first_message = messages[0] if isinstance(messages, list) and messages else None
    whatsapp_message_id = (
        first_message.get("id") if isinstance(first_message, dict) else None
    )
    if not isinstance(whatsapp_message_id, str) or not whatsapp_message_id.strip():
        outbound_message.status = OutboundMessageStatus.UNCERTAIN
        outbound_message.next_attempt_at = None
        outbound_message.last_error = (
            "Meta response did not confirm Worker OTP acceptance."
        )
        challenge.delivery_state = WorkerOtpDeliveryState.UNCERTAIN
        challenge.delivery_ciphertext = None
        db.commit()
        return False

    outbound_message.status = OutboundMessageStatus.SENT
    outbound_message.whatsapp_message_id = whatsapp_message_id.strip()
    outbound_message.sent_at = outcome_time
    outbound_message.next_attempt_at = None
    outbound_message.last_error = None
    challenge.delivery_state = WorkerOtpDeliveryState.API_ACCEPTED
    challenge.delivery_ciphertext = None
    db.commit()

    from app.services.whatsapp_status_service import (
        reconcile_pending_whatsapp_statuses,
    )

    reconcile_pending_whatsapp_statuses(db, outbound_message.whatsapp_message_id)
    return True


def _lock_worker_and_invitation(
    db: Session,
    *,
    invitation_id: uuid.UUID,
) -> tuple[uuid.UUID | None, Worker | None, WorkerInvitation | None]:
    worker_id = db.scalar(
        select(WorkerInvitation.worker_id).where(WorkerInvitation.id == invitation_id)
    )
    if worker_id is None:
        return None, None, None

    worker = db.scalar(
        select(Worker)
        .where(Worker.id == worker_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    invitation = db.scalar(
        select(WorkerInvitation)
        .where(WorkerInvitation.id == invitation_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return worker_id, worker, invitation


def _worker_invitation_is_current(
    worker_id: uuid.UUID | None,
    worker: Worker | None,
    invitation: WorkerInvitation | None,
    *,
    recipient: str,
) -> bool:
    if (
        worker_id is None
        or worker is None
        or invitation is None
        or invitation.worker_id != worker_id
        or worker.id != worker_id
        or not worker.whatsapp_notification_consent
        or worker.whatsapp_notification_consent_at is None
        or invitation.consent_granted_at != worker.whatsapp_notification_consent_at
        or invitation.consent_source != worker.whatsapp_notification_consent_source
    ):
        return False
    try:
        return normalize_whatsapp_number(worker.phone_number) == recipient
    except ValueError:
        return False


def _invitation_template_request(
    outbound_message: OutboundWhatsAppMessage,
    worker: Worker,
    settings,
) -> WhatsAppTemplateSendRequest | None:
    if (
        outbound_message.message_type is not OutboundMessageType.TEMPLATE
        or settings.worker_invitation_template_name is None
        or settings.worker_invitation_template_language_code is None
        or settings.worker_portal_entry_url is None
        or outbound_message.template_name != settings.worker_invitation_template_name
        or outbound_message.template_language_code
        != settings.worker_invitation_template_language_code
    ):
        return None
    try:
        return WhatsAppTemplateSendRequest(
            recipient=outbound_message.recipient,
            template_name=outbound_message.template_name,
            language_code=outbound_message.template_language_code,
            body_parameters=[
                worker.name,
                str(settings.worker_portal_entry_url),
            ],
        )
    except ValidationError:
        return None


def _fail_worker_invitation_dispatch(
    db: Session,
    *,
    outbound_message: OutboundWhatsAppMessage,
    error: str,
) -> bool:
    outbound_message.status = OutboundMessageStatus.FAILED
    outbound_message.next_attempt_at = None
    outbound_message.last_error = error
    db.commit()
    return False


async def _dispatch_worker_invitation_message(
    db: Session,
    outbound_message: OutboundWhatsAppMessage,
    *,
    now: datetime,
) -> bool:
    settings = get_settings()
    invitation_id = outbound_message.worker_invitation_id
    if invitation_id is None:
        return _fail_worker_invitation_dispatch(
            db,
            outbound_message=outbound_message,
            error="Worker invitation reference is missing.",
        )

    worker_id, worker, invitation = _lock_worker_and_invitation(
        db,
        invitation_id=invitation_id,
    )
    if (
        not _worker_invitation_is_current(
            worker_id,
            worker,
            invitation,
            recipient=outbound_message.recipient,
        )
        or worker is None
    ):
        return _fail_worker_invitation_dispatch(
            db,
            outbound_message=outbound_message,
            error="Worker invitation consent is no longer current.",
        )

    template_request = _invitation_template_request(
        outbound_message,
        worker,
        settings,
    )
    if worker is None or template_request is None:
        return _fail_worker_invitation_dispatch(
            db,
            outbound_message=outbound_message,
            error="Worker invitation template configuration is invalid.",
        )

    if (
        outbound_message.status is OutboundMessageStatus.PENDING
        and outbound_message.attempts > 0
    ):
        outbound_message.status = OutboundMessageStatus.UNCERTAIN
        outbound_message.next_attempt_at = None
        outbound_message.last_error = (
            "A prior Worker invitation send outcome is unknown."
        )
        db.commit()
        return False

    if outbound_message.attempts >= settings.whatsapp_outbox_max_attempts:
        return _fail_worker_invitation_dispatch(
            db,
            outbound_message=outbound_message,
            error="Maximum Worker invitation send attempts reached.",
        )

    outbound_message.attempts += 1
    outbound_message.status = OutboundMessageStatus.UNCERTAIN
    outbound_message.last_attempt_at = now
    outbound_message.next_attempt_at = None
    outbound_message.last_error = (
        "Worker invitation send attempt started; provider acceptance is unconfirmed."
    )
    db.commit()

    locked_worker_id, worker, invitation = _lock_worker_and_invitation(
        db,
        invitation_id=invitation_id,
    )
    if (
        not _worker_invitation_is_current(
            locked_worker_id,
            worker,
            invitation,
            recipient=outbound_message.recipient,
        )
        or worker is None
    ):
        return _fail_worker_invitation_dispatch(
            db,
            outbound_message=outbound_message,
            error="Worker invitation consent changed before sending.",
        )

    template_request = _invitation_template_request(
        outbound_message,
        worker,
        settings,
    )
    if worker is None or template_request is None:
        return _fail_worker_invitation_dispatch(
            db,
            outbound_message=outbound_message,
            error="Worker invitation template configuration is invalid.",
        )

    body_parameters = template_request.body_parameters
    try:
        response = await send_whatsapp_template_message(
            recipient=template_request.recipient,
            template_name=template_request.template_name,
            language_code=template_request.language_code,
            body_parameters=body_parameters,
        )
    except asyncio.CancelledError:
        outbound_message.status = OutboundMessageStatus.UNCERTAIN
        outbound_message.next_attempt_at = None
        outbound_message.last_error = (
            "Worker invitation send outcome is uncertain; automatic retry is disabled."
        )
        db.commit()
        raise
    except WhatsAppRetryableSendError as exc:
        _set_safe_retry(
            outbound_message,
            exc,
            now=max(now, datetime.now(UTC)),
            redact_error=True,
            safe_error="Worker invitation send failed before provider acceptance.",
        )
        db.commit()
        return False
    except WhatsAppUncertainSendError:
        outbound_message.status = OutboundMessageStatus.UNCERTAIN
        outbound_message.next_attempt_at = None
        outbound_message.last_error = (
            "Worker invitation send outcome is uncertain; automatic retry is disabled."
        )
        db.commit()
        return False
    except WhatsAppSendError:
        outbound_message.status = OutboundMessageStatus.FAILED
        outbound_message.next_attempt_at = None
        outbound_message.last_error = "Meta rejected the Worker invitation template."
        db.commit()
        return False
    except Exception:  # noqa: BLE001
        outbound_message.status = OutboundMessageStatus.UNCERTAIN
        outbound_message.next_attempt_at = None
        outbound_message.last_error = (
            "Worker invitation send outcome is unknown; automatic retry is disabled."
        )
        db.commit()
        return False
    messages = response.get("messages") if isinstance(response, dict) else None
    first_message = messages[0] if isinstance(messages, list) and messages else None
    whatsapp_message_id = (
        first_message.get("id") if isinstance(first_message, dict) else None
    )
    if not isinstance(whatsapp_message_id, str) or not whatsapp_message_id.strip():
        outbound_message.status = OutboundMessageStatus.UNCERTAIN
        outbound_message.next_attempt_at = None
        outbound_message.last_error = (
            "Meta response did not confirm Worker invitation acceptance."
        )
        db.commit()
        return False

    outbound_message.status = OutboundMessageStatus.SENT
    outbound_message.whatsapp_message_id = whatsapp_message_id.strip()
    outbound_message.sent_at = max(now, datetime.now(UTC))
    outbound_message.next_attempt_at = None
    outbound_message.last_error = None
    db.commit()

    from app.services.whatsapp_status_service import (
        reconcile_pending_whatsapp_statuses,
    )

    reconcile_pending_whatsapp_statuses(db, outbound_message.whatsapp_message_id)
    return True


def enqueue_worker_invitation_notification(
    db: Session,
    *,
    worker: Worker,
    template_name: str,
    language_code: str,
) -> WorkerInvitation:
    """Create one invitation event for an explicit consent grant."""

    if (
        not worker.whatsapp_notification_consent
        or worker.whatsapp_notification_consent_at is None
        or worker.whatsapp_notification_consent_source is None
    ):
        raise ValueError("Worker invitation requires current recorded consent.")

    try:
        request = WhatsAppTemplateSendRequest(
            recipient=normalize_whatsapp_number(worker.phone_number),
            template_name=template_name,
            language_code=language_code,
        )
    except (ValidationError, ValueError):
        raise ValueError("Invalid Worker invitation template metadata.") from None

    existing = db.scalar(
        select(WorkerInvitation).where(
            WorkerInvitation.worker_id == worker.id,
            WorkerInvitation.consent_granted_at
            == worker.whatsapp_notification_consent_at,
        )
    )
    if existing is not None:
        return existing

    invitation = WorkerInvitation(
        worker_id=worker.id,
        consent_granted_at=worker.whatsapp_notification_consent_at,
        consent_source=worker.whatsapp_notification_consent_source,
    )
    db.add(invitation)
    db.flush()
    outbound_message = OutboundWhatsAppMessage(
        worker_invitation_id=invitation.id,
        recipient=request.recipient,
        body=None,
        interactive_buttons=None,
        message_type=OutboundMessageType.TEMPLATE,
        template_name=request.template_name,
        template_language_code=request.language_code,
        status=OutboundMessageStatus.PENDING,
        attempts=0,
    )
    db.add(outbound_message)
    db.flush()
    return invitation


def enqueue_worker_otp_template_notification(
    db: Session,
    *,
    challenge: WorkerOtpChallenge,
    recipient: str,
    template_name: str,
    language_code: str,
) -> OutboundWhatsAppMessage:
    """Enqueue Worker OTP template metadata without storing the OTP value."""

    try:
        request = WhatsAppTemplateSendRequest(
            recipient=recipient,
            template_name=template_name,
            language_code=language_code,
        )
    except ValidationError:
        raise ValueError("Invalid Worker template notification metadata.") from None

    db.flush()
    existing = db.scalar(
        select(OutboundWhatsAppMessage).where(
            OutboundWhatsAppMessage.worker_otp_challenge_id == challenge.id
        )
    )
    if existing is not None:
        if (
            existing.message_type is not OutboundMessageType.TEMPLATE
            or existing.recipient != request.recipient
            or existing.template_name != request.template_name
            or existing.template_language_code != request.language_code
        ):
            raise ValueError(
                "Worker OTP challenge already has a different outbox message."
            )
        return existing

    statement = (
        postgresql_insert(OutboundWhatsAppMessage)
        .values(
            id=uuid.uuid4(),
            worker_otp_challenge_id=challenge.id,
            recipient=request.recipient,
            body=None,
            interactive_buttons=None,
            message_type=OutboundMessageType.TEMPLATE,
            template_name=request.template_name,
            template_language_code=request.language_code,
            status=OutboundMessageStatus.PENDING,
            attempts=0,
        )
        .on_conflict_do_nothing(
            index_elements=[OutboundWhatsAppMessage.worker_otp_challenge_id]
        )
        .returning(OutboundWhatsAppMessage.id)
    )
    outbound_message_id = db.scalar(statement)
    if outbound_message_id is None:
        existing = db.scalar(
            select(OutboundWhatsAppMessage).where(
                OutboundWhatsAppMessage.worker_otp_challenge_id == challenge.id
            )
        )
        if existing is None:
            raise RuntimeError("Worker template outbox enqueue did not persist.")
        if (
            existing.message_type is not OutboundMessageType.TEMPLATE
            or existing.recipient != request.recipient
            or existing.template_name != request.template_name
            or existing.template_language_code != request.language_code
        ):
            raise ValueError(
                "Worker OTP challenge already has a different outbox message."
            )
        return existing

    outbound_message = db.get(OutboundWhatsAppMessage, outbound_message_id)
    if outbound_message is None:
        raise RuntimeError("Worker template outbox enqueue did not persist.")
    return outbound_message


def enqueue_worker_otp_text_notification(
    db: Session,
    *,
    challenge: WorkerOtpChallenge,
    recipient: str,
) -> OutboundWhatsAppMessage:
    """Enqueue a plain-text OTP reply without persisting the OTP itself."""
    try:
        normalized_recipient = normalize_whatsapp_number(recipient)
    except ValueError:
        raise ValueError("Invalid Worker OTP recipient.") from None

    db.flush()
    existing = db.scalar(
        select(OutboundWhatsAppMessage).where(
            OutboundWhatsAppMessage.worker_otp_challenge_id == challenge.id
        )
    )
    if existing is not None:
        if (
            existing.message_type is not OutboundMessageType.TEXT
            or existing.recipient != normalized_recipient
            or existing.body != "Worker login verification code"
        ):
            raise ValueError(
                "Worker OTP challenge already has a different outbox message."
            )
        return existing

    statement = (
        postgresql_insert(OutboundWhatsAppMessage)
        .values(
            id=uuid.uuid4(),
            worker_otp_challenge_id=challenge.id,
            recipient=normalized_recipient,
            body="Worker login verification code",
            interactive_buttons=None,
            message_type=OutboundMessageType.TEXT,
            template_name=None,
            template_language_code=None,
            status=OutboundMessageStatus.PENDING,
            attempts=0,
        )
        .on_conflict_do_nothing(
            index_elements=[OutboundWhatsAppMessage.worker_otp_challenge_id]
        )
        .returning(OutboundWhatsAppMessage.id)
    )
    outbound_message_id = db.scalar(statement)
    if outbound_message_id is None:
        existing = db.scalar(
            select(OutboundWhatsAppMessage).where(
                OutboundWhatsAppMessage.worker_otp_challenge_id == challenge.id
            )
        )
        if (
            existing is None
            or existing.message_type is not OutboundMessageType.TEXT
            or existing.recipient != normalized_recipient
            or existing.body != "Worker login verification code"
        ):
            raise ValueError(
                "Worker OTP challenge already has a different outbox message."
            )
        return existing

    outbound_message = db.get(OutboundWhatsAppMessage, outbound_message_id)
    if outbound_message is None:
        raise RuntimeError("Worker text outbox enqueue did not persist.")
    return outbound_message


async def dispatch_outbound_message(
    db: Session,
    outbound_message_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> bool:
    """Dispatch an eligible outbox row without retrying uncertain deliveries."""

    processing_time = _normalize_now(now)
    outbound_message = db.scalar(
        select(OutboundWhatsAppMessage)
        .where(OutboundWhatsAppMessage.id == outbound_message_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if outbound_message is None:
        return False

    if outbound_message.status == OutboundMessageStatus.SENT:
        return True

    if outbound_message.status not in {
        OutboundMessageStatus.PENDING,
        OutboundMessageStatus.RETRY_SCHEDULED,
    }:
        return False

    if outbound_message.status == OutboundMessageStatus.RETRY_SCHEDULED and (
        outbound_message.next_attempt_at is None
        or outbound_message.next_attempt_at > processing_time
    ):
        return False

    if outbound_message.worker_otp_challenge_id is not None:
        return await _dispatch_worker_otp_message(
            db,
            outbound_message,
            now=processing_time,
        )

    if outbound_message.worker_invitation_id is not None:
        return await _dispatch_worker_invitation_message(
            db,
            outbound_message,
            now=processing_time,
        )

    if outbound_message.message_type is OutboundMessageType.TEMPLATE:
        try:
            WhatsAppTemplateSendRequest(
                recipient=outbound_message.recipient,
                template_name=outbound_message.template_name,
                language_code=outbound_message.template_language_code,
            )
        except ValidationError:
            outbound_message.status = OutboundMessageStatus.FAILED
            outbound_message.next_attempt_at = None
            outbound_message.last_error = (
                "Template message has invalid or incomplete metadata."
            )
            db.commit()
            return False

    if outbound_message.worker_otp_challenge_id is not None:
        return await _dispatch_worker_otp_message(
            db,
            outbound_message,
            now=processing_time,
        )

    if (
        outbound_message.status == OutboundMessageStatus.PENDING
        and outbound_message.attempts > 0
    ):
        outbound_message.status = OutboundMessageStatus.UNCERTAIN
        outbound_message.next_attempt_at = None
        outbound_message.last_error = (
            "A legacy send attempt has no recorded outcome; reconciliation is required."
        )
        db.commit()
        return False

    settings = get_settings()
    if outbound_message.attempts >= settings.whatsapp_outbox_max_attempts:
        outbound_message.status = OutboundMessageStatus.FAILED
        outbound_message.next_attempt_at = None
        outbound_message.last_error = (
            outbound_message.last_error or "Maximum send attempts reached."
        )
        db.commit()
        return False

    # Persist uncertainty before the external call. A process crash at any
    # point after this commit must not cause an automatic duplicate send.
    outbound_message.attempts += 1
    outbound_message.status = OutboundMessageStatus.UNCERTAIN
    outbound_message.last_attempt_at = processing_time
    outbound_message.next_attempt_at = None
    outbound_message.last_error = (
        "Send attempt started; provider acceptance is not yet confirmed."
    )
    db.commit()

    try:
        if outbound_message.message_type is OutboundMessageType.TEMPLATE:
            response = await send_whatsapp_template_message(
                recipient=outbound_message.recipient,
                template_name=outbound_message.template_name,
                language_code=outbound_message.template_language_code,
            )
        elif outbound_message.message_type is OutboundMessageType.TEXT:
            if outbound_message.interactive_buttons is None:
                response = await send_whatsapp_text_message(
                    recipient=outbound_message.recipient,
                    text=outbound_message.body,
                )
            else:
                interactive_payload = outbound_message.interactive_buttons
                if isinstance(interactive_payload, list):
                    response = await send_whatsapp_interactive_message(
                        recipient=outbound_message.recipient,
                        text=outbound_message.body,
                        buttons=interactive_payload,
                    )
                elif (
                    isinstance(interactive_payload, dict)
                    and interactive_payload.get("type") == "list"
                ):
                    rows = interactive_payload.get("rows")
                    if not isinstance(rows, list) or not all(
                        isinstance(row, dict) for row in rows
                    ):
                        raise WhatsAppSendError(
                            "Stored WhatsApp list message has invalid rows."
                        )

                    header_title = interactive_payload.get("header_title")
                    button_title = interactive_payload.get("button_title")
                    section_title = interactive_payload.get("section_title")
                    if not all(
                        isinstance(value, str)
                        for value in (header_title, button_title, section_title)
                    ):
                        raise WhatsAppSendError(
                            "Stored WhatsApp list message is missing required labels."
                        )

                    response = await send_whatsapp_list_message(
                        recipient=outbound_message.recipient,
                        text=outbound_message.body,
                        rows=rows,
                        header_title=header_title,
                        button_title=button_title,
                        section_title=section_title,
                    )
                else:
                    raise WhatsAppSendError(
                        "Stored WhatsApp interactive message has an unsupported format."
                    )
        else:
            raise WhatsAppSendError("Unsupported outbound WhatsApp message type.")

        if not isinstance(response, dict):
            raise WhatsAppUncertainSendError(
                "WhatsApp returned an invalid success response."
            )

        messages = response.get("messages")
        first_message = messages[0] if isinstance(messages, list) and messages else None
        whatsapp_message_id = (
            first_message.get("id") if isinstance(first_message, dict) else None
        )
        if not isinstance(whatsapp_message_id, str) or not whatsapp_message_id.strip():
            raise WhatsAppUncertainSendError(
                "WhatsApp returned no provider message ID; acceptance is uncertain."
            )

    except WhatsAppRetryableSendError as exc:
        _set_safe_retry(outbound_message, exc, now=processing_time)
        db.commit()
        return False

    except WhatsAppUncertainSendError as exc:
        outbound_message.status = OutboundMessageStatus.UNCERTAIN
        outbound_message.next_attempt_at = None
        outbound_message.last_error = str(exc)
        db.commit()
        return False

    except WhatsAppSendError as exc:
        outbound_message.status = OutboundMessageStatus.FAILED
        outbound_message.next_attempt_at = None
        outbound_message.last_error = str(exc)
        db.commit()
        return False

    outbound_message.status = OutboundMessageStatus.SENT
    outbound_message.whatsapp_message_id = whatsapp_message_id.strip()
    outbound_message.sent_at = processing_time
    outbound_message.next_attempt_at = None
    outbound_message.last_error = None
    db.commit()

    from app.services.whatsapp_status_service import (
        reconcile_pending_whatsapp_statuses,
    )

    reconcile_pending_whatsapp_statuses(db, outbound_message.whatsapp_message_id)
    return True


async def dispatch_due_outbound_messages(
    db: Session,
    *,
    now: datetime | None = None,
    limit: int = 20,
) -> int:
    """Dispatch a bounded batch of due outbox messages."""

    processing_time = _normalize_now(now)
    due_filter = or_(
        and_(
            OutboundWhatsAppMessage.status == OutboundMessageStatus.PENDING,
            OutboundWhatsAppMessage.next_attempt_at.is_(None),
        ),
        and_(
            OutboundWhatsAppMessage.status == OutboundMessageStatus.RETRY_SCHEDULED,
            OutboundWhatsAppMessage.next_attempt_at <= processing_time,
        ),
    )
    message_ids = list(
        db.scalars(
            select(OutboundWhatsAppMessage.id)
            .where(
                due_filter,
            )
            .order_by(OutboundWhatsAppMessage.created_at)
            .limit(limit)
        )
    )

    for message_id in message_ids:
        await dispatch_outbound_message(
            db,
            message_id,
            now=processing_time,
        )

    return len(message_ids)
