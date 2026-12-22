import sys
from typing import Protocol

from app.core.config import Settings


class WorkerOtpDeliveryError(RuntimeError):
    """Raised when a configured Worker OTP delivery provider fails."""


class WorkerOtpDeliveryProvider(Protocol):
    """Deliver OTPs; implementations must wrap send failures in the typed error."""

    def deliver(
        self,
        *,
        phone_number: str,
        otp_code: str,
    ) -> None: ...


class DevelopmentConsoleWorkerOtpDeliveryProvider:
    def __init__(self, *, app_env: str) -> None:
        if app_env.casefold() != "development":
            raise WorkerOtpDeliveryError(
                "Console OTP delivery is available only in development"
            )

    def deliver(
        self,
        *,
        phone_number: str,
        otp_code: str,
    ) -> None:
        masked_number = f"***{phone_number[-4:]}"
        try:
            sys.stdout.write(
                "[Worker OTP development delivery] "
                f"to {masked_number}: {otp_code}\n"
            )
            sys.stdout.flush()
        except OSError:
            raise WorkerOtpDeliveryError(
                "Development OTP console delivery failed"
            ) from None


def create_worker_otp_delivery_provider(
    settings: Settings,
) -> WorkerOtpDeliveryProvider:
    if settings.worker_otp_delivery_mode == "development_console":
        return DevelopmentConsoleWorkerOtpDeliveryProvider(
            app_env=settings.app_env,
        )
    raise WorkerOtpDeliveryError("Worker OTP delivery is disabled")
