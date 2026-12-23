import base64
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_complaint_draft_expiry_hours_can_be_configured(monkeypatch):
    monkeypatch.setenv("COMPLAINT_DRAFT_EXPIRY_HOURS", "36")

    settings = Settings(_env_file=None)

    assert settings.complaint_draft_expiry_hours == 36


_ADMIN_JWT_SECRET = "admin-jwt-production-secret-unique-32-bytes"
_WORKER_JWT_SECRET = "worker-jwt-production-secret-unique-32-bytes"
_ADMIN_RATE_SECRET = "admin-rate-production-secret-unique-32-bytes"
_OTP_DIGEST_SECRET = "otp-digest-production-secret-unique-32-bytes"
_OTP_ENCRYPTION_KEY = base64.b64encode(b"e" * 32).decode()
_OTP_TEMPLATE_NAME = "worker_login"
_OTP_TEMPLATE_LANGUAGE = "en"
_META_APP_SECRET = "meta-app-production-secret-unique-32-bytes"
_WHATSAPP_VERIFY_TOKEN = "webhook-verification-production-token-32"


def _production_settings(**overrides):
    values = {
        "app_env": "production",
        "cors_allowed_origins": "https://complaints-staging.vercel.app",
        "jwt_secret_key": _ADMIN_JWT_SECRET,
        "worker_jwt_secret_key": _WORKER_JWT_SECRET,
        "admin_login_rate_limit_secret": _ADMIN_RATE_SECRET,
        "database_url": (
            "postgresql+psycopg://application:password@database/complaints"
        ),
        "whatsapp_access_token": "meta-cloud-access-token",
        "whatsapp_phone_number_id": "1234567890",
        "whatsapp_api_version": "v23.0",
        "meta_app_secret": _META_APP_SECRET,
        "whatsapp_verify_token": _WHATSAPP_VERIFY_TOKEN,
        "worker_otp_delivery_mode": "whatsapp_template",
        "worker_otp_digest_secret": _OTP_DIGEST_SECRET,
        "worker_otp_encryption_key": _OTP_ENCRYPTION_KEY,
        "worker_otp_auth_template_name": _OTP_TEMPLATE_NAME,
        "worker_otp_auth_template_language_code": _OTP_TEMPLATE_LANGUAGE,
        "media_storage_dir": Path.cwd() / "persistent-media",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.mark.parametrize(
    ("override", "setting"),
    [
        ({"jwt_secret_key": None}, "JWT_SECRET_KEY"),
        ({"jwt_secret_key": "weak"}, "JWT_SECRET_KEY"),
        ({"worker_jwt_secret_key": None}, "WORKER_JWT_SECRET_KEY"),
        ({"worker_jwt_secret_key": "weak"}, "WORKER_JWT_SECRET_KEY"),
        (
            {
                "admin_login_rate_limit_secret": (
                    "development-only-admin-login-rate-limit-key"
                )
            },
            "ADMIN_LOGIN_RATE_LIMIT_SECRET",
        ),
        (
            {"admin_login_rate_limit_secret": "short"},
            "ADMIN_LOGIN_RATE_LIMIT_SECRET",
        ),
    ],
)
def test_production_requires_strong_authentication_secrets(override, setting):
    values = dict(override)
    with pytest.raises(ValidationError, match=setting):
        _production_settings(**values)


@pytest.mark.parametrize(
    ("override", "setting"),
    [
        ({"worker_otp_digest_secret": None}, "WORKER_OTP_DIGEST_SECRET"),
        ({"worker_otp_digest_secret": "weak"}, "WORKER_OTP_DIGEST_SECRET"),
        ({"worker_otp_encryption_key": None}, "WORKER_OTP_ENCRYPTION_KEY"),
        ({"worker_otp_encryption_key": "not-base64"}, "WORKER_OTP_ENCRYPTION_KEY"),
        (
            {"worker_otp_encryption_key": base64.b64encode(b"short").decode()},
            "WORKER_OTP_ENCRYPTION_KEY",
        ),
    ],
)
def test_production_requires_valid_otp_secrets_when_otp_is_enabled(
    override,
    setting,
):
    values = {
        "worker_otp_delivery_mode": "whatsapp_template",
        "worker_otp_digest_secret": _OTP_DIGEST_SECRET,
        "worker_otp_encryption_key": _OTP_ENCRYPTION_KEY,
        "worker_otp_auth_template_name": "worker_login",
        "worker_otp_auth_template_language_code": "en",
    }
    values.update(override)
    with pytest.raises(ValidationError, match=setting):
        _production_settings(**values)


def test_production_requires_worker_otp_templates_when_enabled():
    with pytest.raises(
        ValidationError,
        match="WORKER_OTP_AUTH_TEMPLATE_NAME",
    ):
        _production_settings(
            worker_otp_delivery_mode="whatsapp_template",
            worker_otp_digest_secret=_OTP_DIGEST_SECRET,
            worker_otp_encryption_key=_OTP_ENCRYPTION_KEY,
            worker_otp_auth_template_name=None,
            worker_otp_auth_template_language_code=None,
        )


@pytest.mark.parametrize(
    "setting",
    [
        "whatsapp_access_token",
        "whatsapp_phone_number_id",
        "whatsapp_api_version",
        "meta_app_secret",
        "whatsapp_verify_token",
    ],
)
def test_production_requires_whatsapp_and_webhook_settings_without_leaking_values(
    setting,
):
    secret_value = "do-not-leak-this-secret-value"
    with pytest.raises(ValidationError) as error:
        _production_settings(**{setting: None})

    error_text = str(error.value)
    setting_name = setting.upper()
    assert setting_name in error_text
    assert secret_value not in error_text


def test_production_whatsapp_configuration_validates_api_version_and_webhook_secrets():
    with pytest.raises(ValidationError, match="WHATSAPP_API_VERSION"):
        _production_settings(whatsapp_api_version="latest")
    with pytest.raises(ValidationError, match="META_APP_SECRET"):
        _production_settings(meta_app_secret="short")
    with pytest.raises(ValidationError, match="WHATSAPP_VERIFY_TOKEN"):
        _production_settings(whatsapp_verify_token="short")


def test_production_configuration_errors_do_not_render_secret_values():
    sensitive_value = "unique-secret-value"
    with pytest.raises(ValidationError) as error:
        _production_settings(meta_app_secret=sensitive_value)

    assert sensitive_value not in str(error.value)


@pytest.mark.parametrize(
    "database_url",
    [
        None,
        "not-a-database-url",
        "sqlite:///production.db",
        "postgresql://application:password@database/complaints",
    ],
)
def test_production_database_url_must_be_persistent_postgresql_psycopg(
    database_url,
):
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        _production_settings(database_url=database_url)


def test_production_requires_absolute_media_storage_path():
    with pytest.raises(ValidationError, match="MEDIA_STORAGE_DIR"):
        _production_settings(media_storage_dir=Path("relative-media"))


def test_production_rejects_reused_authentication_secrets():
    with pytest.raises(ValidationError, match="must differ"):
        _production_settings(worker_jwt_secret_key=_ADMIN_JWT_SECRET)
    with pytest.raises(ValidationError, match="must differ"):
        _production_settings(admin_login_rate_limit_secret=_ADMIN_JWT_SECRET)


def test_production_allows_only_hmac_jwt_algorithms():
    with pytest.raises(ValidationError, match="JWT_ALGORITHM"):
        _production_settings(jwt_algorithm="none")


def test_production_requires_worker_otp_delivery():
    with pytest.raises(
        ValidationError,
        match="WORKER_OTP_DELIVERY_MODE must be whatsapp_template",
    ):
        _production_settings(worker_otp_delivery_mode="disabled")


def test_production_accepts_enabled_worker_otp_with_independent_secrets():
    settings = _production_settings(
        worker_otp_delivery_mode="whatsapp_template",
        worker_otp_digest_secret=_OTP_DIGEST_SECRET,
        worker_otp_encryption_key=_OTP_ENCRYPTION_KEY,
        worker_otp_auth_template_name="worker_login",
        worker_otp_auth_template_language_code="en",
    )

    assert settings.worker_otp_delivery_mode == "whatsapp_template"


def test_production_rejects_development_only_otp_delivery_mode():
    with pytest.raises(ValidationError, match="worker_otp_delivery_mode"):
        _production_settings(worker_otp_delivery_mode="development_console")


def test_development_and_test_settings_remain_partial_and_practical():
    assert Settings(_env_file=None).app_env == "development"
    development_settings = Settings(
        _env_file=None,
        app_env="development",
        worker_otp_delivery_mode="disabled",
    )
    assert development_settings.worker_otp_delivery_mode == "disabled"
    test_settings = Settings(_env_file=None, app_env="test")
    assert test_settings.worker_otp_delivery_mode == "disabled"
    assert test_settings.app_env == "test"


def test_prod_environment_alias_uses_production_validation():
    settings = _production_settings(app_env=" PROD ")

    assert settings.app_env == "prod"


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("pending_whatsapp_status_retention_days", 0),
        ("pending_whatsapp_status_retention_days", 3651),
        ("pending_whatsapp_status_cleanup_interval_seconds", 0),
        ("pending_whatsapp_status_cleanup_interval_seconds", 86401),
        ("pending_whatsapp_status_cleanup_batch_size", 0),
        ("pending_whatsapp_status_cleanup_batch_size", 5001),
    ],
)
def test_pending_status_retention_configuration_ranges(setting, value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{setting: value})


def test_inbox_payload_cleanup_defaults_to_disabled():
    settings = Settings(_env_file=None)

    assert settings.whatsapp_inbox_completed_payload_retention_days is None
    assert settings.whatsapp_inbox_cleanup_batch_size == 100
    assert settings.whatsapp_inbox_cleanup_interval_seconds == 3600


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("whatsapp_inbox_completed_payload_retention_days", 0),
        ("whatsapp_inbox_completed_payload_retention_days", -1),
        ("whatsapp_inbox_cleanup_batch_size", 0),
        ("whatsapp_inbox_cleanup_batch_size", 5001),
        ("whatsapp_inbox_cleanup_interval_seconds", 0),
        ("whatsapp_inbox_cleanup_interval_seconds", 86401),
    ],
)
def test_inbox_payload_cleanup_configuration_ranges(setting, value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{setting: value})


def test_invitation_configuration_is_optional_but_must_be_complete():
    assert _production_settings().worker_invitation_template_name is None

    with pytest.raises(ValidationError, match="must be configured together"):
        _production_settings(
            worker_invitation_template_name="worker_invitation",
        )

    with pytest.raises(ValidationError, match="must use HTTPS"):
        _production_settings(
            worker_invitation_template_name="worker_invitation",
            worker_invitation_template_language_code="en_US",
            worker_portal_entry_url="http://portal.example/worker/login",
        )

    configured = _production_settings(
        worker_invitation_template_name="worker_invitation",
        worker_invitation_template_language_code="en_US",
        worker_portal_entry_url="https://portal.example/worker/login",
    )
    assert configured.worker_portal_entry_url.scheme == "https"


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "https://*.vercel.app",
        "vercel.app",
        "https://:8000",
        "https://example.com:",
        "https://example.com:invalid",
        "https://example.com:65536",
        "https://exa mple.com",
        "https://example..com",
        "https://[not-ipv6]",
        "https://example.com/api",
        "https://user@example.com",
        "https://example.com?tenant=1",
    ],
)
def test_cors_allowed_origins_rejects_invalid_or_wildcard_origins(origin):
    with pytest.raises(ValidationError, match="CORS_ALLOWED_ORIGINS"):
        Settings(_env_file=None, app_env="development", cors_allowed_origins=origin)


def test_cors_allowed_origins_supports_multiple_exact_origins():
    settings = Settings(
        _env_file=None,
        app_env="development",
        cors_allowed_origins=(
            "https://complaints-staging.vercel.app,http://localhost:5173/"
        ),
    )

    assert settings.get_cors_allowed_origins() == (
        "https://complaints-staging.vercel.app",
        "http://localhost:5173",
    )


def test_production_requires_explicit_cors_allowed_origins():
    with pytest.raises(ValidationError, match="CORS_ALLOWED_ORIGINS"):
        _production_settings(cors_allowed_origins="")
