import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.email_outbox_message import (
    EmailOutboxMessage,
    EmailOutboxStatus,
)
from app.services.email_sender_service import (
    EmailDeliveryError,
    EmailDeliveryErrorCategory,
)


class EmailOutboxIdempotencyConflict(ValueError):
    """Raised when an idempotency key is reused for a different email payload."""


@dataclass(frozen=True)
class ClaimedEmailOutboxMessage:
    id: uuid.UUID
    claim_token: uuid.UUID
    recipient: str
    subject: str
    body: str
    attempts: int
    lease_expires_at: datetime


def _normalize_now(now: datetime | None) -> datetime:
    value = now or datetime.now(UTC)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime")
    return value.astimezone(UTC)


def _add_seconds_safely(value: datetime, seconds: int) -> datetime:
    try:
        return value + timedelta(seconds=seconds)
    except OverflowError:
        return datetime.max.replace(tzinfo=UTC)


def enqueue_email(
    db: Session,
    *,
    idempotency_key: str,
    recipient: str,
    subject: str,
    body: str,
) -> EmailOutboxMessage:
    """Enqueue without committing; the caller owns this transaction."""

    if not idempotency_key.strip():
        raise ValueError("Email idempotency key must not be empty.")

    db.flush()
    statement = (
        postgresql_insert(EmailOutboxMessage)
        .values(
            id=uuid.uuid4(),
            idempotency_key=idempotency_key,
            recipient=recipient,
            subject=subject,
            body=body,
            status=EmailOutboxStatus.PENDING,
            attempts=0,
        )
        .on_conflict_do_nothing(
            constraint="uq_email_outbox_messages_idempotency_key"
        )
        .returning(EmailOutboxMessage.id)
    )
    inserted_id = db.scalar(statement)

    if inserted_id is not None:
        inserted = db.get(EmailOutboxMessage, inserted_id)
        if inserted is None:
            raise RuntimeError("Inserted email outbox message could not be loaded.")
        return inserted

    existing = db.scalar(
        select(EmailOutboxMessage)
        .where(EmailOutboxMessage.idempotency_key == idempotency_key)
        .execution_options(populate_existing=True)
    )
    if existing is None:
        raise RuntimeError(
            "Email idempotency conflict occurred but the existing message "
            "could not be loaded."
        )

    if (
        existing.recipient != recipient
        or existing.subject != subject
        or existing.body != body
    ):
        raise EmailOutboxIdempotencyConflict(
            "Email idempotency key already exists with a different payload."
        )

    return existing


def claim_due_emails(
    db: Session,
    *,
    now: datetime | None = None,
    limit: int | None = None,
) -> list[ClaimedEmailOutboxMessage]:
    """Claim a batch and commit this dedicated session before external sends.

    Do not pass a session containing unrelated business changes.
    """

    processing_time = _normalize_now(now)
    settings = get_settings()
    batch_size = settings.email_outbox_batch_size if limit is None else limit
    if batch_size <= 0:
        raise ValueError("Email outbox claim limit must be greater than zero.")

    due_filter = or_(
        EmailOutboxMessage.status == EmailOutboxStatus.PENDING,
        and_(
            EmailOutboxMessage.status == EmailOutboxStatus.RETRY_SCHEDULED,
            EmailOutboxMessage.next_attempt_at <= processing_time,
        ),
    )

    try:
        messages = list(
            db.scalars(
                select(EmailOutboxMessage)
                .where(due_filter)
                .order_by(
                    EmailOutboxMessage.created_at,
                    EmailOutboxMessage.id,
                )
                .limit(batch_size)
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )
        )

        lease_expires_at = _add_seconds_safely(
            processing_time,
            settings.email_outbox_lease_seconds,
        )
        claimed = []
        for message in messages:
            claim_token = uuid.uuid4()
            message.status = EmailOutboxStatus.PROCESSING
            message.claim_token = claim_token
            message.lease_expires_at = lease_expires_at
            message.next_attempt_at = None
            message.attempts += 1
            message.last_attempt_at = processing_time
            claimed.append(
                ClaimedEmailOutboxMessage(
                    id=message.id,
                    claim_token=claim_token,
                    recipient=message.recipient,
                    subject=message.subject,
                    body=message.body,
                    attempts=message.attempts,
                    lease_expires_at=lease_expires_at,
                )
            )

        db.commit()
        return claimed
    except Exception:
        db.rollback()
        raise


def recover_expired_email_leases(
    db: Session,
    *,
    now: datetime | None = None,
    limit: int | None = None,
) -> int:
    """Mark expired SMTP claims uncertain using a dedicated session.

    An expired claim may already have reached the SMTP server, so it is never
    returned to the retry queue. Do not pass a session with unrelated changes.
    """

    recovery_time = _normalize_now(now)
    settings = get_settings()
    batch_size = settings.email_outbox_batch_size if limit is None else limit
    if batch_size <= 0:
        raise ValueError("Email outbox recovery limit must be greater than zero.")

    try:
        expired_claims = list(
            db.execute(
                select(
                    EmailOutboxMessage.id,
                    EmailOutboxMessage.claim_token,
                )
                .where(
                    EmailOutboxMessage.status == EmailOutboxStatus.PROCESSING,
                    EmailOutboxMessage.lease_expires_at <= recovery_time,
                )
                .order_by(
                    EmailOutboxMessage.lease_expires_at,
                    EmailOutboxMessage.created_at,
                    EmailOutboxMessage.id,
                )
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        )

        recovered_count = 0
        for message_id, claim_token in expired_claims:
            if claim_token is None:
                raise RuntimeError(
                    "Processing email outbox row has no claim token."
                )
            result = db.execute(
                update(EmailOutboxMessage)
                .where(
                    EmailOutboxMessage.id == message_id,
                    EmailOutboxMessage.status == EmailOutboxStatus.PROCESSING,
                    EmailOutboxMessage.claim_token == claim_token,
                    EmailOutboxMessage.lease_expires_at <= recovery_time,
                )
                .values(
                    status=EmailOutboxStatus.UNCERTAIN,
                    next_attempt_at=None,
                    claim_token=None,
                    lease_expires_at=None,
                    last_error_code="LEASE_EXPIRED",
                    last_error=(
                        "Worker lease expired before the SMTP delivery outcome "
                        "was recorded; delivery is uncertain."
                    ),
                    updated_at=recovery_time,
                )
                .execution_options(synchronize_session=False)
            )
            recovered_count += result.rowcount or 0

        db.commit()
        return recovered_count
    except Exception:
        db.rollback()
        raise


def _claim_filter(
    message_id: uuid.UUID,
    claim_token: uuid.UUID,
):
    return (
        EmailOutboxMessage.id == message_id,
        EmailOutboxMessage.status == EmailOutboxStatus.PROCESSING,
        EmailOutboxMessage.claim_token == claim_token,
    )


def _update_claimed_email(
    db: Session,
    message_id: uuid.UUID,
    claim_token: uuid.UUID,
    values: dict,
) -> bool:
    try:
        result = db.execute(
            update(EmailOutboxMessage)
            .where(*_claim_filter(message_id, claim_token))
            .values(
                **values,
                claim_token=None,
                lease_expires_at=None,
                updated_at=func.now(),
            )
            .execution_options(synchronize_session=False)
        )
        db.commit()
        return result.rowcount == 1
    except Exception:
        db.rollback()
        raise


def mark_email_sent(
    db: Session,
    message_id: uuid.UUID,
    claim_token: uuid.UUID,
    *,
    sent_at: datetime | None = None,
) -> bool:
    """Finalize a successful send and commit this dedicated session.

    Do not pass a session containing unrelated business changes.
    """
    return _update_claimed_email(
        db,
        message_id,
        claim_token,
        {
            "status": EmailOutboxStatus.SENT,
            "sent_at": _normalize_now(sent_at),
            "next_attempt_at": None,
            "last_error_code": None,
            "last_error": None,
        },
    )


def _safe_error_values(
    error: EmailDeliveryError,
    expected_category: EmailDeliveryErrorCategory,
) -> dict[str, str]:
    if error.category is not expected_category:
        raise ValueError(
            f"Email error must have category {expected_category.value}."
        )
    return {
        "last_error_code": error.error_code,
        "last_error": error.safe_description,
    }


def schedule_email_retry(
    db: Session,
    message_id: uuid.UUID,
    claim_token: uuid.UUID,
    error: EmailDeliveryError,
    *,
    now: datetime | None = None,
) -> bool:
    """Schedule a retry and commit this dedicated session.

    Do not pass a session containing unrelated business changes.
    """

    error_values = _safe_error_values(
        error,
        EmailDeliveryErrorCategory.RETRYABLE_PRE_SEND,
    )
    processing_time = _normalize_now(now)
    settings = get_settings()

    try:
        attempts = db.scalar(
            select(EmailOutboxMessage.attempts)
            .where(*_claim_filter(message_id, claim_token))
            .with_for_update()
        )
        if attempts is None:
            db.commit()
            return False

        if attempts >= settings.email_outbox_max_attempts:
            values = {
                "status": EmailOutboxStatus.FAILED,
                "next_attempt_at": None,
                "last_error_code": "MAX_ATTEMPTS",
                "last_error": (
                    "Maximum email delivery attempts reached after a "
                    "retryable pre-submission failure."
                ),
            }
        else:
            delay = min(
                settings.email_outbox_retry_base_seconds
                * (2 ** max(0, attempts - 1)),
                settings.email_outbox_retry_max_seconds,
            )
            values = {
                "status": EmailOutboxStatus.RETRY_SCHEDULED,
                "next_attempt_at": _add_seconds_safely(processing_time, delay),
                **error_values,
            }

        result = db.execute(
            update(EmailOutboxMessage)
            .where(*_claim_filter(message_id, claim_token))
            .values(
                **values,
                claim_token=None,
                lease_expires_at=None,
                updated_at=func.now(),
            )
            .execution_options(synchronize_session=False)
        )
        db.commit()
        return result.rowcount == 1
    except Exception:
        db.rollback()
        raise


def mark_email_failed(
    db: Session,
    message_id: uuid.UUID,
    claim_token: uuid.UUID,
    error: EmailDeliveryError,
) -> bool:
    """Mark a permanent failure and commit this dedicated session.

    Do not pass a session containing unrelated business changes.
    """
    return _update_claimed_email(
        db,
        message_id,
        claim_token,
        {
            "status": EmailOutboxStatus.FAILED,
            "next_attempt_at": None,
            **_safe_error_values(
                error,
                EmailDeliveryErrorCategory.PERMANENT,
            ),
        },
    )


def mark_email_uncertain(
    db: Session,
    message_id: uuid.UUID,
    claim_token: uuid.UUID,
    error: EmailDeliveryError,
) -> bool:
    """Mark an uncertain delivery and commit this dedicated session.

    Do not pass a session containing unrelated business changes.
    """
    return _update_claimed_email(
        db,
        message_id,
        claim_token,
        {
            "status": EmailOutboxStatus.UNCERTAIN,
            "next_attempt_at": None,
            **_safe_error_values(
                error,
                EmailDeliveryErrorCategory.UNCERTAIN,
            ),
        },
    )
