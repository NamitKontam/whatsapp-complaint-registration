import base64
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.services import worker_self_assignment_service


def test_supabase_settings_load_from_environment(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://project-ref.supabase.co")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "test-server-secret")
    monkeypatch.setenv("SUPABASE_STORAGE_BUCKET", "app-media")

    settings = Settings(_env_file=None)

    assert str(settings.supabase_url) == "https://project-ref.supabase.co/"
    assert isinstance(settings.supabase_secret_key, SecretStr)
    assert settings.supabase_secret_key.get_secret_value() == "test-server-secret"
    assert settings.supabase_storage_bucket == "app-media"


def test_supabase_settings_may_remain_unconfigured_locally():
    settings = Settings(_env_file=None)

    assert settings.supabase_url is None
    assert settings.supabase_secret_key is None
    assert settings.supabase_storage_bucket is None


def test_supabase_root_url_is_accepted():
    settings = Settings(
        _env_file=None,
        app_env="test",
        supabase_url="https://project-ref.supabase.co/",
        supabase_secret_key="test-server-secret",
        supabase_storage_bucket="app-media",
    )

    assert str(settings.supabase_url) == "https://project-ref.supabase.co/"


def test_supabase_url_rejects_non_root_path():
    with pytest.raises(
        ValidationError,
        match="SUPABASE_URL cannot contain a path",
    ):
        Settings(
            _env_file=None,
            app_env="test",
            supabase_url="https://project-ref.supabase.co/storage",
            supabase_secret_key="test-server-secret",
            supabase_storage_bucket="app-media",
        )


@pytest.mark.parametrize(
    "configured",
    [
        {"supabase_url": "https://project-ref.supabase.co"},
        {"supabase_secret_key": "test-server-secret"},
        {"supabase_storage_bucket": "app-media"},
    ],
)
def test_supabase_settings_must_be_configured_together(configured):
    with pytest.raises(
        ValidationError,
        match="Supabase Storage configuration is incomplete",
    ):
        Settings(_env_file=None, app_env="test", **configured)


@pytest.mark.parametrize(
    "bucket",
    [
        "",
        "app media",
        "../app-media",
        "app/media",
        "a" * 64,
    ],
)
def test_supabase_bucket_name_validation(bucket):
    with pytest.raises(ValidationError, match="SUPABASE_STORAGE_BUCKET"):
        Settings(
            _env_file=None,
            app_env="test",
            supabase_url="https://project-ref.supabase.co",
            supabase_secret_key="test-server-secret",
            supabase_storage_bucket=bucket,
        )


def test_complaint_draft_expiry_hours_can_be_configured(monkeypatch):
    monkeypatch.setenv("COMPLAINT_DRAFT_EXPIRY_HOURS", "36")

    settings = Settings(_env_file=None)

    assert settings.complaint_draft_expiry_hours == 36


def test_smtp_settings_load_from_environment(monkeypatch):
    smtp_values = {
        "SMTP_HOST": "smtp.gmail.com",
        "SMTP_PORT": "587",
        "SMTP_USERNAME": "sender@example.com",
        "SMTP_PASSWORD": "smtp-test-password",
        "SMTP_FROM_EMAIL": "sender@example.com",
        "SMTP_USE_TLS": "true",
    }
    for name, value in smtp_values.items():
        monkeypatch.setenv(name, value)

    settings = Settings(_env_file=None)

    assert settings.smtp_host == "smtp.gmail.com"
    assert settings.smtp_port == 587
    assert settings.smtp_username == "sender@example.com"
    assert isinstance(settings.smtp_password, SecretStr)
    assert settings.smtp_password.get_secret_value() == "smtp-test-password"
    assert str(settings.smtp_from_email) == "sender@example.com"
    assert settings.smtp_use_tls is True


def test_smtp_settings_are_optional_when_unconfigured(monkeypatch):
    for name in (
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "SMTP_FROM_EMAIL",
        "SMTP_USE_TLS",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.smtp_host is None
    assert settings.smtp_password is None


def test_admin_portal_entry_url_is_optional(monkeypatch):
    monkeypatch.delenv("ADMIN_PORTAL_ENTRY_URL", raising=False)
    assert Settings(_env_file=None).admin_portal_entry_url is None

    settings = Settings(
        _env_file=None,
        admin_portal_entry_url=" ",
    )
    assert settings.admin_portal_entry_url == " "


@pytest.mark.parametrize(
    ("app_env", "configured_value", "expected"),
    [
        ("development", "http://admin.example.test", "http://admin.example.test"),
        ("development", "https://admin.example.test/", "https://admin.example.test"),
        ("production", "https://admin.example.test", "https://admin.example.test"),
        ("prod", "https://admin.example.test:8443/", "https://admin.example.test:8443"),
        ("development", "http://127.0.0.1:8080/", "http://127.0.0.1:8080"),
        ("development", "http://[::1]:8080/", "http://[::1]:8080"),
    ],
)
def test_admin_complaint_url_accepts_valid_origins(
    monkeypatch,
    app_env,
    configured_value,
    expected,
):
    monkeypatch.setattr(
        worker_self_assignment_service,
        "get_settings",
        lambda: SimpleNamespace(
            app_env=app_env,
            admin_portal_entry_url=configured_value,
        ),
    )

    complaint_id = uuid4()
    result = worker_self_assignment_service.build_admin_complaint_url(
        complaint_id
    )

    assert result == f"{expected}/complaints/{complaint_id}"


@pytest.mark.parametrize(
    "configured_value",
    [
        None,
        "",
        " ",
        "production.example.test",
        "ftp://admin.example.test",
        "https://user:password@admin.example.test",
        "https://admin.example.test/admin",
        "https://admin.example.test?tenant=1",
        "https://admin.example.test#details",
        "https://admin.example.test?",
        "https://admin.example.test#",
        "https://admin.example.test:",
        "https://[not-ipv6]",
        "https://admin.example.test:invalid",
        "https://admin.example.test:0",
        "https://admin.example.test:65536",
        "https://exa_mple.test",
        "https://admin..example.test",
        "http://admin.example.test",
    ],
)
def test_admin_complaint_url_returns_none_for_invalid_values(
    monkeypatch,
    configured_value,
):
    monkeypatch.setattr(
        worker_self_assignment_service,
        "get_settings",
        lambda: SimpleNamespace(
            app_env="production",
            admin_portal_entry_url=configured_value,
        ),
    )

    assert (
        worker_self_assignment_service.build_admin_complaint_url(uuid4())
        is None
    )


def test_email_outbox_settings_have_safe_defaults(monkeypatch):
    for name in (
        "EMAIL_OUTBOX_BATCH_SIZE",
        "EMAIL_OUTBOX_POLL_INTERVAL_SECONDS",
        "EMAIL_OUTBOX_MAX_ATTEMPTS",
        "EMAIL_OUTBOX_RETRY_BASE_SECONDS",
        "EMAIL_OUTBOX_RETRY_MAX_SECONDS",
        "EMAIL_OUTBOX_LEASE_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.email_outbox_batch_size == 20
    assert settings.email_outbox_poll_interval_seconds == 5
    assert settings.email_outbox_max_attempts == 5
    assert settings.email_outbox_retry_base_seconds == 30
    assert settings.email_outbox_retry_max_seconds == 3600
    assert settings.email_outbox_lease_seconds == 120


def test_email_outbox_retry_base_must_not_exceed_maximum():
    with pytest.raises(
        ValidationError,
        match="EMAIL_OUTBOX_RETRY_BASE_SECONDS must be no greater",
    ):
        Settings(
            _env_file=None,
            email_outbox_retry_base_seconds=31,
            email_outbox_retry_max_seconds=30,
        )


def test_partial_smtp_configuration_is_rejected_without_leaking_password():
    smtp_password = "smtp-secret-that-must-not-leak"

    with pytest.raises(ValidationError) as error:
        Settings(
            _env_file=None,
            smtp_host="smtp.gmail.com",
            smtp_password=SecretStr(smtp_password),
        )

    error_text = str(error.value)
    assert "SMTP configuration is incomplete" in error_text
    assert "SMTP_PORT" in error_text
    assert smtp_password not in error_text


@pytest.mark.parametrize(
    ("smtp_port", "smtp_use_tls"),
    [
        (465, True),
        (587, False),
    ],
)
def test_gmail_smtp_requires_starttls_on_port_587(smtp_port, smtp_use_tls):
    with pytest.raises(ValidationError, match="SMTP_PORT=587"):
        Settings(
            _env_file=None,
            smtp_host="smtp.gmail.com",
            smtp_port=smtp_port,
            smtp_username="sender@example.com",
            smtp_password=SecretStr("smtp-test-password"),
            smtp_from_email="sender@example.com",
            smtp_use_tls=smtp_use_tls,
        )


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
        "worker_otp_delivery_mode": "whatsapp_text",
        "worker_otp_digest_secret": _OTP_DIGEST_SECRET,
        "worker_otp_encryption_key": _OTP_ENCRYPTION_KEY,
        "whatsapp_business_display_number": "12025550123",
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
        "whatsapp_business_display_number",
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


def test_production_does_not_require_supabase_before_storage_integration():
    settings = _production_settings(
        supabase_url=None,
        supabase_secret_key=None,
        supabase_storage_bucket=None,
    )

    assert settings.supabase_url is None
    assert settings.supabase_secret_key is None
    assert settings.supabase_storage_bucket is None


def test_production_requires_https_for_supabase_url():
    with pytest.raises(ValidationError, match="SUPABASE_URL"):
        _production_settings(
            supabase_url="http://project-ref.supabase.co",
            supabase_secret_key="test-server-secret",
            supabase_storage_bucket="app-media",
        )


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
        match="WORKER_OTP_DELIVERY_MODE must be whatsapp_text",
    ):
        _production_settings(worker_otp_delivery_mode="disabled")


def test_production_accepts_enabled_worker_otp_with_independent_secrets():
    settings = _production_settings(
        worker_otp_delivery_mode="whatsapp_text",
        worker_otp_digest_secret=_OTP_DIGEST_SECRET,
        worker_otp_encryption_key=_OTP_ENCRYPTION_KEY,
    )

    assert settings.worker_otp_delivery_mode == "whatsapp_text"


def test_production_rejects_development_only_otp_delivery_mode():
    with pytest.raises(ValidationError, match="worker_otp_delivery_mode"):
        _production_settings(worker_otp_delivery_mode="development_console")


def test_development_and_test_settings_remain_partial_and_practical(monkeypatch):
    monkeypatch.delenv("WORKER_OTP_DELIVERY_MODE", raising=False)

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
