from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.outbound_whatsapp_message import OutboundWhatsAppMessage
from app.models.pending_whatsapp_status import PendingWhatsAppStatus
from app.models.worker_otp_challenge import (
    WorkerOtpChallenge,
    WorkerOtpDeliveryState,
)
from app.services.user_service import normalize_whatsapp_number
from app.services.whatsapp_payload_service import NormalizedStatus

_STATUS_ORDER = {
    "sent": 1,
    "failed": 2,
    "delivered": 3,
    "read": 4,
}


def _parse_provider_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromtimestamp(float(value), tz=UTC)
    except (OverflowError, OSError, TypeError, ValueError):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.astimezone(UTC)


def _get_error_code(errors: list[dict[str, Any]] | None) -> str | None:
    if not errors:
        return None
    code = errors[0].get("code")
    if isinstance(code, (str, int)):
        return str(code)[:100]
    return None


def _recipients_match(first: str, second: str) -> bool:
    try:
        return normalize_whatsapp_number(first) == normalize_whatsapp_number(second)
    except ValueError:
        return False


def _apply_provider_status(
    outbound_message: OutboundWhatsAppMessage,
    *,
    status: str,
    provider_timestamp: str | None,
    error_code: str | None,
    allow_delivery_after_failure: bool = False,
) -> bool:
    incoming_time = _parse_provider_timestamp(provider_timestamp)
    current_time = outbound_message.provider_status_timestamp
    current_status = outbound_message.provider_status

    if (
        current_status == "failed"
        and status != "failed"
        and not (allow_delivery_after_failure and status in {"delivered", "read"})
    ):
        return False
    if current_status == status and (
        incoming_time is None or incoming_time == current_time
    ):
        return False
    if (
        current_time is not None
        and incoming_time is not None
        and incoming_time < current_time
    ):
        return False
    if (
        current_status is not None
        and _STATUS_ORDER[status] < _STATUS_ORDER[current_status]
    ):
        return False

    if (
        allow_delivery_after_failure
        and current_status == "failed"
        and status in {"delivered", "read"}
    ):
        outbound_message.last_error = None

    outbound_message.provider_status = status
    if incoming_time is not None and (
        current_time is None or incoming_time >= current_time
    ):
        outbound_message.provider_status_timestamp = incoming_time

    if status == "failed":
        if error_code:
            outbound_message.last_error = (
                f"WhatsApp reported delivery failure (error code {error_code})."
            )
        else:
            outbound_message.last_error = "WhatsApp reported delivery failure."
    return True


def _sync_worker_otp_delivery_state(
    db: Session,
    outbound_message: OutboundWhatsAppMessage,
) -> bool:
    challenge_id = outbound_message.worker_otp_challenge_id
    status = outbound_message.provider_status
    if challenge_id is None or status not in {"sent", "delivered", "read", "failed"}:
        return False

    challenge = db.scalar(
        select(WorkerOtpChallenge)
        .where(WorkerOtpChallenge.id == challenge_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        challenge is None
        or challenge.consumed_at is not None
        or challenge.superseded_at is not None
        or challenge.expires_at <= datetime.now(UTC)
        or challenge.failed_attempt_count >= challenge.max_attempts
    ):
        return False

    if status in {"delivered", "read"}:
        if challenge.delivery_state not in {
            WorkerOtpDeliveryState.API_ACCEPTED,
            WorkerOtpDeliveryState.FAILED,
        }:
            return False
        challenge.delivery_state = WorkerOtpDeliveryState.DELIVERED
        return True
    if status == "failed":
        if challenge.delivery_state is not WorkerOtpDeliveryState.API_ACCEPTED:
            return False
        challenge.delivery_state = WorkerOtpDeliveryState.FAILED
        return True
    return False


def _pending_sort_key(event: PendingWhatsAppStatus) -> tuple[datetime, int]:
    timestamp = _parse_provider_timestamp(event.provider_timestamp)
    return (
        timestamp or datetime.min.replace(tzinfo=UTC),
        _STATUS_ORDER[event.status],
    )


def reconcile_pending_whatsapp_statuses(
    db: Session,
    whatsapp_message_id: str,
) -> int:
    """Apply callbacks received before a sent row had its provider ID."""

    outbound_message = db.scalar(
        select(OutboundWhatsAppMessage)
        .where(OutboundWhatsAppMessage.whatsapp_message_id == whatsapp_message_id)
        .with_for_update()
    )
    if outbound_message is None:
        return 0

    staged_events = list(
        db.scalars(
            select(PendingWhatsAppStatus).where(
                PendingWhatsAppStatus.whatsapp_message_id == whatsapp_message_id,
            )
        )
    )
    events = [
        event
        for event in staged_events
        if _recipients_match(event.recipient_id, outbound_message.recipient)
    ]
    if not events:
        return 0

    for event in sorted(events, key=_pending_sort_key):
        _apply_provider_status(
            outbound_message,
            status=event.status,
            provider_timestamp=event.provider_timestamp,
            error_code=event.error_code,
            allow_delivery_after_failure=(
                outbound_message.worker_otp_challenge_id is not None
            ),
        )
        db.delete(event)

    _sync_worker_otp_delivery_state(db, outbound_message)
    db.commit()
    return len(events)


def process_whatsapp_status_callback(
    db: Session,
    status_event: NormalizedStatus,
) -> bool:
    """Apply a Meta status callback, staging it if its outbox row is not linked yet."""

    status = status_event.status.lower()
    if status not in _STATUS_ORDER:
        return False

    outbound_message = db.scalar(
        select(OutboundWhatsAppMessage)
        .where(
            OutboundWhatsAppMessage.whatsapp_message_id
            == status_event.whatsapp_message_id
        )
        .with_for_update()
    )
    if outbound_message is not None:
        if not _recipients_match(
            outbound_message.recipient,
            status_event.recipient_id,
        ):
            return False
        changed = _apply_provider_status(
            outbound_message,
            status=status,
            provider_timestamp=status_event.timestamp,
            error_code=_get_error_code(status_event.errors),
            allow_delivery_after_failure=(
                outbound_message.worker_otp_challenge_id is not None
            ),
        )
        challenge_changed = _sync_worker_otp_delivery_state(db, outbound_message)
        if changed or challenge_changed:
            db.commit()
        pending_count = reconcile_pending_whatsapp_statuses(
            db,
            status_event.whatsapp_message_id,
        )
        return changed or challenge_changed or pending_count > 0

    existing_event = db.scalar(
        select(PendingWhatsAppStatus).where(
            PendingWhatsAppStatus.whatsapp_message_id
            == status_event.whatsapp_message_id,
            PendingWhatsAppStatus.status == status,
        )
    )
    if existing_event is None:
        pending_event = PendingWhatsAppStatus(
            whatsapp_message_id=status_event.whatsapp_message_id,
            recipient_id=status_event.recipient_id,
            status=status,
            provider_timestamp=status_event.timestamp,
            error_code=_get_error_code(status_event.errors),
        )
        db.add(pending_event)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()

    # Close the race where the send response was committed while this callback
    # was being staged.
    return bool(
        reconcile_pending_whatsapp_statuses(
            db,
            status_event.whatsapp_message_id,
        )
    )
