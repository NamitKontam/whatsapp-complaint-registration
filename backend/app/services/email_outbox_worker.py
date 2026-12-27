import asyncio
import logging

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.services.email_outbox_service import (
    ClaimedEmailOutboxMessage,
    claim_due_emails,
    mark_email_failed,
    mark_email_sent,
    mark_email_uncertain,
    recover_expired_email_leases,
    schedule_email_retry,
)
from app.services.email_sender_service import (
    EmailDeliveryError,
    EmailDeliveryErrorCategory,
    send_email_async,
)

logger = logging.getLogger(__name__)


def _run_db_operation(operation, *args, **kwargs):
    session = SessionLocal()
    try:
        return operation(session, *args, **kwargs)
    finally:
        session.close()


def _finalize_email_delivery_error(
    email: ClaimedEmailOutboxMessage,
    error: EmailDeliveryError,
) -> bool:
    if error.category is EmailDeliveryErrorCategory.RETRYABLE_PRE_SEND:
        operation = schedule_email_retry
    elif error.category is EmailDeliveryErrorCategory.PERMANENT:
        operation = mark_email_failed
    elif error.category is EmailDeliveryErrorCategory.UNCERTAIN:
        operation = mark_email_uncertain
    else:
        raise ValueError("Unsupported email delivery error category.")

    return _run_db_operation(
        operation,
        email.id,
        email.claim_token,
        error,
    )


async def _process_claimed_email(email: ClaimedEmailOutboxMessage) -> None:
    try:
        await send_email_async(
            recipient=email.recipient,
            subject=email.subject,
            body=email.body,
        )
    except asyncio.CancelledError:
        raise
    except EmailDeliveryError as error:
        finalized = _finalize_email_delivery_error(email, error)
    else:
        finalized = _run_db_operation(
            mark_email_sent,
            email.id,
            email.claim_token,
        )

    if not finalized:
        logger.warning(
            "Email outbox finalization skipped because the claim is no longer "
            "current: email_id=%s",
            email.id,
        )


async def _poll_email_outbox_once() -> None:
    settings = get_settings()
    try:
        recovered_count = _run_db_operation(recover_expired_email_leases)
        if recovered_count:
            logger.warning(
                "Marked %s expired email outbox claims uncertain.",
                recovered_count,
            )
    except asyncio.CancelledError:
        raise
    except Exception as error:  # noqa: BLE001
        logger.error(
            "Email outbox lease recovery failed with %s.",
            type(error).__name__,
        )

    for _ in range(settings.email_outbox_batch_size):
        try:
            # Claim just before sending so later emails do not age in PROCESSING.
            emails = _run_db_operation(claim_due_emails, limit=1)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001
            logger.error(
                "Email outbox claim poll failed with %s.",
                type(error).__name__,
            )
            return
        if not emails:
            return

        email = emails[0]
        try:
            await _process_claimed_email(email)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001
            logger.error(
                "Email outbox item failed with %s: email_id=%s",
                type(error).__name__,
                email.id,
            )
            return


async def run_email_outbox_worker() -> None:
    """Poll, deliver and finalize emails until the task is cancelled."""

    settings = get_settings()
    while True:
        try:
            await _poll_email_outbox_once()
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001
            logger.error(
                "Email outbox worker poll failed with %s.",
                type(error).__name__,
            )

        await asyncio.sleep(settings.email_outbox_poll_interval_seconds)
