import base64

import pytest
from pydantic import ValidationError

from app.core.config import Settings

_DIGEST_SECRET = "worker-otp-test-secret-value-at-least-32-bytes"
_ENCRYPTION_KEY = base64.b64encode(b"k" * 32).decode()


def _whatsapp_settings(**overrides):
    values = {
        "app_env": "test",
        "worker_otp_delivery_mode": "whatsapp_template",
        "worker_otp_digest_secret": _DIGEST_SECRET,
        "worker_otp_encryption_key": _ENCRYPTION_KEY,
        "worker_otp_auth_template_name": "worker_login_otp",
        "worker_otp_auth_template_language_code": "en_US",
        "whatsapp_access_token": "test-token",
        "whatsapp_phone_number_id": "test-phone-id",
        "whatsapp_api_version": "v99.0",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_worker_otp_defaults_are_disabled_and_bounded(monkeypatch):
    monkeypatch.delenv("WORKER_OTP_DELIVERY_MODE", raising=False)
    monkeypatch.delenv("WORKER_OTP_ENCRYPTION_KEY", raising=False)

    settings = Settings(_env_file=None)

    assert settings.worker_otp_expiry_seconds == 300
    assert settings.worker_otp_max_attempts == 5
    assert settings.worker_otp_resend_cooldown_seconds == 60
    assert settings.worker_otp_delivery_mode == "disabled"
    assert settings.worker_otp_encryption_key is None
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


def test_development_console_delivery_mode_is_rejected():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_env="development",
            worker_otp_delivery_mode="development_console",
            worker_otp_digest_secret=_DIGEST_SECRET,
        )


@pytest.mark.parametrize(
    "key",
    [
        "not-base64",
        base64.b64encode(b"short").decode(),
    ],
)
def test_worker_otp_encryption_key_requires_valid_base64_32_byte_key(key):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, worker_otp_encryption_key=key)


@pytest.mark.parametrize(
    "secret_name",
    [
        "jwt_secret_key",
        "worker_jwt_secret_key",
        "worker_otp_digest_secret",
    ],
)
def test_worker_otp_encryption_key_must_be_separate_from_other_secrets(
    secret_name,
):
    same_bytes = b"x" * 32
    same_key = base64.b64encode(same_bytes).decode()
    with pytest.raises(ValidationError, match="must differ"):
        Settings(
            _env_file=None,
            worker_otp_encryption_key=same_key,
            **{secret_name: same_bytes.decode()},
        )


def test_worker_otp_encryption_key_rejects_reuse_of_its_encoded_value():
    with pytest.raises(ValidationError, match="must differ"):
        Settings(
            _env_file=None,
            worker_otp_encryption_key=_ENCRYPTION_KEY,
            worker_otp_digest_secret=_ENCRYPTION_KEY,
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"worker_otp_auth_template_name": "Worker Login"},
        {"worker_otp_auth_template_language_code": "en-us"},
    ],
)
def test_worker_otp_template_configuration_rejects_invalid_values(overrides):
    with pytest.raises(ValidationError):
        _whatsapp_settings(**overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"worker_otp_encryption_key": None},
        {"worker_otp_auth_template_name": None},
        {"worker_otp_auth_template_language_code": None},
        {"whatsapp_access_token": None},
    ],
)
def test_enabled_worker_otp_requires_encryption_template_and_meta_config(
    overrides,
):
    with pytest.raises(ValidationError):
        _whatsapp_settings(**overrides)
