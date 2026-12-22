import uuid
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from math import isfinite

from pydantic import ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundMessageType,
    OutboundWhatsAppMessage,
)
from app.models.worker_otp_challenge import WorkerOtpChallenge
from app.schemas.whatsapp_template import WhatsAppTemplateSendRequest
from app.services.whatsapp_sender_service import (
    WhatsAppRetryableSendError,
    WhatsAppSendError,
    WhatsAppUncertainSendError,
    send_whatsapp_interactive_message,
    send_whatsapp_list_message,
    send_whatsapp_template_message,
    send_whatsapp_text_message,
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
) -> None:
    settings = get_settings()
    outbound_message.last_error = str(error)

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

    if (
        outbound_message.message_type is OutboundMessageType.TEMPLATE
        and outbound_message.worker_otp_challenge_id is not None
    ):
        return False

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

    if outbound_message.status == OutboundMessageStatus.RETRY_SCHEDULED and (
        outbound_message.next_attempt_at is None
        or outbound_message.next_attempt_at > processing_time
    ):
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
                OutboundWhatsAppMessage.worker_otp_challenge_id.is_(None),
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
