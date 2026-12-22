import asyncio
import logging

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.services.pending_whatsapp_status_retention_service import (
    cleanup_unreconcilable_pending_whatsapp_statuses,
)

logger = logging.getLogger(__name__)


def _cleanup_batch() -> int:
    settings = get_settings()
    with SessionLocal() as db:
        return cleanup_unreconcilable_pending_whatsapp_statuses(
            db,
            retention_days=settings.pending_whatsapp_status_retention_days,
            batch_size=settings.pending_whatsapp_status_cleanup_batch_size,
        )


async def _cleanup_batch_without_blocking_event_loop() -> int:
    cleanup_task = asyncio.create_task(asyncio.to_thread(_cleanup_batch))
    try:
        return await asyncio.shield(cleanup_task)
    except asyncio.CancelledError:
        try:
            await asyncio.shield(cleanup_task)
        except Exception as error:  # noqa: BLE001
            logger.error(
                "Pending WhatsApp status cleanup failed during shutdown: error_type=%s",
                type(error).__name__,
            )
        raise


async def run_pending_whatsapp_status_cleanup_worker() -> None:
    settings = get_settings()
    while True:
        try:
            deleted_count = await _cleanup_batch_without_blocking_event_loop()
            if deleted_count:
                logger.info(
                    "Expired unreconcilable pending WhatsApp status callbacks "
                    "deleted: count=%s",
                    deleted_count,
                )
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001
            logger.error(
                "Pending WhatsApp status cleanup failed: error_type=%s",
                type(error).__name__,
            )

        await asyncio.sleep(settings.pending_whatsapp_status_cleanup_interval_seconds)
