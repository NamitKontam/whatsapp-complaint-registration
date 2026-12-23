from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.inbound_whatsapp_event import (
    InboundEventStatus,
    InboundWhatsAppEvent,
)

MAX_INBOX_CLEANUP_BATCH_SIZE = 5000


def cleanup_completed_inbound_event_payloads(
    db: Session,
    *,
    retention_days: int,
    batch_size: int,
    now: datetime | None = None,
) -> int:
    if retention_days <= 0:
        raise ValueError("retention_days must be positive")
    if not 0 < batch_size <= MAX_INBOX_CLEANUP_BATCH_SIZE:
        raise ValueError(
            f"batch_size must be between 1 and {MAX_INBOX_CLEANUP_BATCH_SIZE}"
        )

    current_time = now if now is not None else db.scalar(select(func.now()))
    if current_time is None:
        raise RuntimeError("Unable to read the database clock")
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    current_time = current_time.astimezone(UTC)
    cutoff = current_time - timedelta(days=retention_days)

    try:
        event_ids = list(
            db.scalars(
                select(InboundWhatsAppEvent.id)
                .where(
                    InboundWhatsAppEvent.status == InboundEventStatus.COMPLETED,
                    InboundWhatsAppEvent.processed_at < cutoff,
                    InboundWhatsAppEvent.event_payload.is_not(None),
                    InboundWhatsAppEvent.claimed_by.is_(None),
                    InboundWhatsAppEvent.lease_expires_at.is_(None),
                )
                .order_by(
                    InboundWhatsAppEvent.processed_at,
                    InboundWhatsAppEvent.id,
                )
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        )
        if not event_ids:
            db.commit()
            return 0

        result = db.execute(
            update(InboundWhatsAppEvent)
            .where(
                InboundWhatsAppEvent.id.in_(event_ids),
                InboundWhatsAppEvent.status == InboundEventStatus.COMPLETED,
                InboundWhatsAppEvent.processed_at < cutoff,
                InboundWhatsAppEvent.event_payload.is_not(None),
                InboundWhatsAppEvent.claimed_by.is_(None),
                InboundWhatsAppEvent.lease_expires_at.is_(None),
            )
            .values(
                event_payload=None,
                sender_identifier=None,
                updated_at=InboundWhatsAppEvent.updated_at,
            )
            .execution_options(synchronize_session=False)
        )
        db.commit()
        return result.rowcount or 0
    except Exception:
        db.rollback()
        raise
