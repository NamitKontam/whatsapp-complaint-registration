from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.outbound_whatsapp_message import OutboundWhatsAppMessage
from app.models.pending_whatsapp_status import PendingWhatsAppStatus
from app.services.user_service import normalize_whatsapp_number


def _recipients_match(first: str, second: str) -> bool:
    try:
        return normalize_whatsapp_number(first) == normalize_whatsapp_number(second)
    except ValueError:
        return False


def cleanup_unreconcilable_pending_whatsapp_statuses(
    db: Session,
    *,
    retention_days: int,
    batch_size: int,
    now: datetime | None = None,
) -> int:
    """Delete only old callbacks whose provider ID belongs to another recipient.

    Unknown provider IDs and callbacks matching their outbound recipient are
    retained because they may still be reconciled.
    """
    if retention_days <= 0:
        raise ValueError("retention_days must be positive")
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")

    current_time = now or datetime.now(UTC)
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    cutoff = current_time.astimezone(UTC) - timedelta(days=retention_days)

    pending_digits = func.regexp_replace(
        PendingWhatsAppStatus.recipient_id,
        "[^0-9]",
        "",
        "g",
    )
    outbound_digits = func.regexp_replace(
        OutboundWhatsAppMessage.recipient,
        "[^0-9]",
        "",
        "g",
    )
    candidates_statement = (
        select(PendingWhatsAppStatus, OutboundWhatsAppMessage)
        .join(
            OutboundWhatsAppMessage,
            OutboundWhatsAppMessage.whatsapp_message_id
            == PendingWhatsAppStatus.whatsapp_message_id,
        )
        .where(
            PendingWhatsAppStatus.received_at < cutoff,
            pending_digits != outbound_digits,
        )
        .order_by(
            PendingWhatsAppStatus.received_at,
            PendingWhatsAppStatus.id,
        )
        .limit(batch_size)
        .with_for_update(
            of=OutboundWhatsAppMessage,
            skip_locked=True,
        )
    )

    try:
        candidates = db.execute(candidates_statement).all()
        deletable_ids = {
            pending.id
            for pending, outbound in candidates
            if not _recipients_match(
                pending.recipient_id,
                outbound.recipient,
            )
        }

        deleted_count = 0
        if deletable_ids:
            pending_rows = db.scalars(
                select(PendingWhatsAppStatus)
                .where(
                    PendingWhatsAppStatus.id.in_(deletable_ids),
                    PendingWhatsAppStatus.received_at < cutoff,
                )
                .order_by(PendingWhatsAppStatus.id)
                .with_for_update(skip_locked=True)
            )
            for pending in pending_rows:
                db.delete(pending)
                deleted_count += 1

        db.commit()
        return deleted_count
    except Exception:
        db.rollback()
        raise
