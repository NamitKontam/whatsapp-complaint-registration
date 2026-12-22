import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.services.worker_otp_delivery import (
    DevelopmentConsoleWorkerOtpDeliveryProvider,
    WorkerOtpDeliveryError,
    create_worker_otp_delivery_provider,
)

_DIGEST_SECRET = "worker-otp-test-secret-value-at-least-32-bytes"


def test_worker_otp_defaults_are_disabled_and_bounded():
    settings = Settings(_env_file=None)

    assert settings.worker_otp_expiry_seconds == 300
    assert settings.worker_otp_max_attempts == 5
    assert settings.worker_otp_resend_cooldown_seconds == 60
    assert settings.worker_otp_delivery_mode == "disabled"
    assert settings.worker_otp_request_phone_limit == 5
    assert settings.worker_otp_verify_phone_limit == 10


@pytest.mark.parametrize(
    "values",
    [
        {"worker_jwt_secret_key": "short"},
        {
            "jwt_secret_key": "same-secret-value-at-least-32-bytes",
            "worker_jwt_secret_key": "same-secret-value-at-least-32-bytes",
        },
        {
            "worker_jwt_secret_key": _DIGEST_SECRET,
            "worker_otp_digest_secret": _DIGEST_SECRET,
        },
    ],
)
def test_worker_jwt_configuration_rejects_weak_or_reused_secrets(values):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **values)


def test_worker_jwt_configuration_is_separate_and_has_bounded_expiry():
    settings = Settings(
        _env_file=None,
        worker_jwt_secret_key="separate-worker-jwt-secret-at-least-32-bytes",
        worker_access_token_expire_minutes=45,
    )

    assert settings.worker_access_token_expire_minutes == 45

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            worker_jwt_secret_key=(
                "separate-worker-jwt-secret-at-least-32-bytes"
            ),
            worker_access_token_expire_minutes=0,
        )


@pytest.mark.parametrize(
    "values",
    [
        {
            "app_env": "production",
            "worker_otp_delivery_mode": "development_console",
            "worker_otp_digest_secret": _DIGEST_SECRET,
        },
        {
            "app_env": "development",
            "worker_otp_delivery_mode": "development_console",
        },
        {
            "app_env": "development",
            "worker_otp_digest_secret": "short",
        },
        {
            "worker_otp_expiry_seconds": 60,
            "worker_otp_resend_cooldown_seconds": 60,
        },
    ],
)
def test_worker_otp_configuration_rejects_unsafe_values(values):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **values)


def test_development_console_provider_requires_explicit_development_mode():
    settings = Settings(
        _env_file=None,
        app_env="development",
        worker_otp_delivery_mode="development_console",
        worker_otp_digest_secret=_DIGEST_SECRET,
    )

    assert isinstance(
        create_worker_otp_delivery_provider(settings),
        DevelopmentConsoleWorkerOtpDeliveryProvider,
    )

    disabled = Settings(_env_file=None)
    with pytest.raises(WorkerOtpDeliveryError, match="delivery is disabled"):
        create_worker_otp_delivery_provider(disabled)

    with pytest.raises(WorkerOtpDeliveryError, match="only in development"):
        DevelopmentConsoleWorkerOtpDeliveryProvider(app_env="production")
