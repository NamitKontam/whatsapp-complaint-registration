import asyncio
import logging

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.services.whatsapp_inbox_retention_service import (
    cleanup_completed_inbound_event_payloads,
)

logger = logging.getLogger(__name__)


def _cleanup_batch(retention_days: int, batch_size: int) -> int:
    with SessionLocal() as db:
        return cleanup_completed_inbound_event_payloads(
            db,
            retention_days=retention_days,
            batch_size=batch_size,
        )


async def _cleanup_batch_without_blocking_event_loop(
    retention_days: int,
    batch_size: int,
) -> int:
    cleanup_task = asyncio.create_task(
        asyncio.to_thread(_cleanup_batch, retention_days, batch_size)
    )
    try:
        return await asyncio.shield(cleanup_task)
    except asyncio.CancelledError:
        try:
            await asyncio.shield(cleanup_task)
        except Exception as error:  # noqa: BLE001
            logger.error(
                "Inbox payload cleanup failed during shutdown: error_type=%s",
                type(error).__name__,
            )
        raise


async def run_inbound_inbox_payload_cleanup_worker() -> None:
    settings = get_settings()
    retention_days = settings.whatsapp_inbox_completed_payload_retention_days
    if retention_days is None:
        return

    batch_size = settings.whatsapp_inbox_cleanup_batch_size
    while True:
        try:
            total_purged = 0
            while True:
                purged = await _cleanup_batch_without_blocking_event_loop(
                    retention_days,
                    batch_size,
                )
                total_purged += purged
                if purged < batch_size:
                    break

            if total_purged:
                logger.info(
                    "Completed inbox event payloads tombstoned: count=%s",
                    total_purged,
                )
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001
            logger.error(
                "Inbox payload cleanup failed: error_type=%s",
                type(error).__name__,
            )

        await asyncio.sleep(settings.whatsapp_inbox_cleanup_interval_seconds)
