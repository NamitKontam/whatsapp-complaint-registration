import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.admin_auth import (
    admin_auth_validation_exception_handler,
)
from app.api.routes.admin_auth import (
    router as admin_auth_router,
)
from app.api.routes.admin_complaints import router as admin_complaints_router
from app.api.routes.admin_dashboard import router as admin_dashboard_router
from app.api.routes.admin_management import router as admin_management_router
from app.api.routes.admin_worker_assignments import (
    router as admin_worker_assignments_router,
)
from app.api.routes.admin_workers import router as admin_workers_router
from app.api.routes.department_management import (
    router as department_management_router,
)
from app.api.routes.health import router as health_router
from app.api.routes.webhooks import (
    development_router as development_webhook_router,
)
from app.api.routes.webhooks import router as webhook_router
from app.api.routes.worker_assignments import (
    router as worker_assignments_router,
)
from app.api.routes.worker_auth import router as worker_auth_router
from app.core.config import get_settings
from app.services.email_outbox_worker import run_email_outbox_worker
from app.services.pending_whatsapp_status_cleanup_worker import (
    run_pending_whatsapp_status_cleanup_worker,
)
from app.services.whatsapp_inbox_cleanup_worker import (
    run_inbound_inbox_payload_cleanup_worker,
)
from app.services.whatsapp_inbox_worker import run_inbound_inbox_worker
from app.services.whatsapp_outbox_worker import run_outbox_retry_worker

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    settings.validate_production_settings()
    workers = [
        asyncio.create_task(run_outbox_retry_worker()),
        asyncio.create_task(run_inbound_inbox_worker()),
        asyncio.create_task(run_email_outbox_worker()),
        asyncio.create_task(run_pending_whatsapp_status_cleanup_worker()),
    ]
    if settings.whatsapp_inbox_completed_payload_retention_days is not None:
        workers.append(asyncio.create_task(run_inbound_inbox_payload_cleanup_worker()))
    try:
        yield
    finally:
        for worker in workers:
            worker.cancel()
        results = await asyncio.gather(*workers, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception) and not isinstance(
                result,
                asyncio.CancelledError,
            ):
                logger.error(
                    "Background worker stopped with %s.",
                    type(result).__name__,
                )


app = FastAPI(
    title="WhatsApp Complaint Registration System",
    description="Backend API for registering and managing complaints through WhatsApp.",
    version="1.0.0",
    lifespan=lifespan,
)


def add_cors_middleware(
    target_app: FastAPI,
    allowed_origins: tuple[str, ...],
) -> None:
    if allowed_origins:
        target_app.add_middleware(
            CORSMiddleware,
            allow_origins=list(allowed_origins),
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "Accept",
                "ngrok-skip-browser-warning",
            ],
        )


_settings = get_settings()
add_cors_middleware(app, _settings.get_cors_allowed_origins())

app.add_exception_handler(
    RequestValidationError,
    admin_auth_validation_exception_handler,
)
app.include_router(health_router)


def register_webhook_routes(target_app: FastAPI, app_env: str) -> None:
    target_app.include_router(webhook_router, prefix="/api/webhooks")
    if app_env.strip().casefold() in {"development", "test"}:
        target_app.include_router(
            development_webhook_router,
            prefix="/api/webhooks",
        )


register_webhook_routes(app, get_settings().app_env)
app.include_router(worker_auth_router, prefix="/api")
app.include_router(worker_assignments_router, prefix="/api")

app.include_router(
    admin_auth_router,
    prefix="/api/admin/auth",
    tags=["Admin Authentication"],
)
app.include_router(admin_dashboard_router, prefix="/api")
app.include_router(admin_complaints_router, prefix="/api")
app.include_router(admin_management_router, prefix="/api")
app.include_router(admin_workers_router, prefix="/api")
app.include_router(admin_worker_assignments_router, prefix="/api")
app.include_router(department_management_router, prefix="/api")


@app.get("/")
def root():
    return {"message": "Complaint Registration System API is running"}
