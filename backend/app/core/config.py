import base64
import binascii
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEVELOPMENT_ADMIN_LOGIN_RATE_LIMIT_SECRET = (
    "development-only-admin-login-rate-limit-key"
)


class Settings(BaseSettings):
    # Application settings
    app_name: str = "WhatsApp Complaint Registration System"
    app_env: str = "development"

    # Admin authentication / JWT configuration
    jwt_secret_key: str | None = None

    jwt_algorithm: str = "HS256"

    access_token_expire_minutes: int = Field(
        default=30,
        gt=0,
        le=1440,
    )
    admin_login_rate_limit_secret: SecretStr = SecretStr(
        _DEVELOPMENT_ADMIN_LOGIN_RATE_LIMIT_SECRET
    )
    admin_login_rate_limit_window_seconds: int = Field(
        default=900,
        gt=0,
        le=86400,
    )
    admin_login_account_ip_failure_limit: int = Field(
        default=5,
        gt=0,
        le=1000,
    )
    admin_login_ip_failure_limit: int = Field(
        default=30,
        gt=0,
        le=10000,
    )

    # Worker authentication / JWT configuration
    worker_jwt_secret_key: SecretStr | None = None
    worker_access_token_expire_minutes: int = Field(
        default=30,
        gt=0,
        le=1440,
    )

    # Worker OTP authentication
    worker_otp_expiry_seconds: int = Field(
        default=300,
        gt=0,
        le=3600,
    )
    worker_otp_max_attempts: int = Field(
        default=5,
        gt=0,
        le=20,
    )
    worker_otp_resend_cooldown_seconds: int = Field(
        default=60,
        gt=0,
        le=86400,
    )
    worker_otp_digest_secret: SecretStr | None = None
    worker_otp_encryption_key: SecretStr | None = None
    worker_otp_delivery_mode: Literal[
        "disabled",
        "whatsapp_template",
    ] = "disabled"
    worker_otp_auth_template_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=512,
        pattern=r"^[a-z0-9_]+$",
    )
    worker_otp_auth_template_language_code: str | None = Field(
        default=None,
        pattern=r"^[a-z]{2,3}(_[A-Z0-9]{2,4})?$",
    )
    worker_invitation_template_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=512,
        pattern=r"^[a-z0-9_]+$",
    )
    worker_invitation_template_language_code: str | None = Field(
        default=None,
        pattern=r"^[a-z]{2,3}(_[A-Z0-9]{2,4})?$",
    )
    worker_portal_entry_url: AnyHttpUrl | None = None
    worker_otp_rate_limit_window_seconds: int = Field(
        default=900,
        gt=0,
        le=86400,
    )
    worker_otp_request_phone_limit: int = Field(
        default=5,
        gt=0,
        le=1000,
    )
    worker_otp_request_ip_limit: int = Field(
        default=30,
        gt=0,
        le=10000,
    )
    worker_otp_verify_phone_limit: int = Field(
        default=10,
        gt=0,
        le=1000,
    )
    worker_otp_verify_ip_limit: int = Field(
        default=60,
        gt=0,
        le=10000,
    )

    # Database configuration
    database_url: str | None = None
    migration_database_url: str | None = None

    test_database_url: str | None = None
    test_migration_database_url: str | None = None

    # WhatsApp Cloud API configuration
    whatsapp_access_token: str | None = None
    whatsapp_phone_number_id: str | None = None
    whatsapp_business_account_id: str | None = None
    whatsapp_api_version: str | None = None

    # Meta webhook configuration
    meta_app_secret: str | None = None
    whatsapp_verify_token: str | None = None

    # Media storage
    media_storage_dir: Path = Path("storage/media")
    whatsapp_media_max_size_bytes: int = Field(
        default=5_000_000,
        gt=0,
    )

    complaint_draft_expiry_hours: int = Field(
        default=24,
        gt=0,
    )

    whatsapp_greeting_cooldown_seconds: int = Field(
        default=60,
        gt=0,
        le=86400,
    )

    whatsapp_outbox_max_attempts: int = Field(
        default=5,
        gt=0,
        le=100,
    )
    whatsapp_outbox_retry_base_seconds: int = Field(
        default=30,
        gt=0,
        le=86400,
    )
    whatsapp_outbox_retry_max_seconds: int = Field(
        default=3600,
        gt=0,
        le=86400,
    )
    whatsapp_outbox_poll_interval_seconds: int = Field(
        default=5,
        gt=0,
        le=3600,
    )

    whatsapp_inbox_max_attempts: int = Field(
        default=5,
        gt=0,
        le=100,
    )
    whatsapp_inbox_retry_base_seconds: int = Field(
        default=30,
        gt=0,
        le=86400,
    )
    whatsapp_inbox_retry_max_seconds: int = Field(
        default=3600,
        gt=0,
        le=86400,
    )
    whatsapp_inbox_poll_interval_seconds: int = Field(
        default=5,
        gt=0,
        le=3600,
    )
    whatsapp_inbox_lease_seconds: int = Field(
        default=300,
        gt=0,
        le=86400,
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("worker_portal_entry_url")
    @classmethod
    def reject_portal_url_credentials(cls, value: AnyHttpUrl | None):
        if value is not None and any(
            (value.username, value.password, value.query, value.fragment)
        ):
            raise ValueError(
                "WORKER_PORTAL_ENTRY_URL cannot contain credentials, "
                "query parameters, or a fragment"
            )
        return value

    @model_validator(mode="after")
    def validate_worker_otp_settings(self):
        admin_rate_limit_secret = self.admin_login_rate_limit_secret.get_secret_value()
        if len(admin_rate_limit_secret.encode("utf-8")) < 32:
            raise ValueError(
                "ADMIN_LOGIN_RATE_LIMIT_SECRET must contain at least 32 bytes"
            )
        if admin_rate_limit_secret in {
            self.jwt_secret_key,
            self.worker_jwt_secret_key.get_secret_value()
            if self.worker_jwt_secret_key is not None
            else None,
            self.worker_otp_digest_secret.get_secret_value()
            if self.worker_otp_digest_secret is not None
            else None,
            self.worker_otp_encryption_key.get_secret_value()
            if self.worker_otp_encryption_key is not None
            else None,
        }:
            raise ValueError(
                "ADMIN_LOGIN_RATE_LIMIT_SECRET must differ from "
                "authentication and Worker OTP digest secrets"
            )
        if self.app_env.strip().casefold() in {"production", "prod"} and (
            admin_rate_limit_secret == _DEVELOPMENT_ADMIN_LOGIN_RATE_LIMIT_SECRET
        ):
            raise ValueError(
                "ADMIN_LOGIN_RATE_LIMIT_SECRET must be explicitly configured "
                "in production"
            )

        worker_jwt_secret = self.worker_jwt_secret_key
        if worker_jwt_secret is not None:
            worker_jwt_value = worker_jwt_secret.get_secret_value()
            if len(worker_jwt_value.encode("utf-8")) < 32:
                raise ValueError(
                    "WORKER_JWT_SECRET_KEY must contain at least 32 bytes"
                )
            if worker_jwt_value == self.jwt_secret_key:
                raise ValueError(
                    "WORKER_JWT_SECRET_KEY must differ from JWT_SECRET_KEY"
                )

        digest_secret = self.worker_otp_digest_secret
        if digest_secret is not None and len(
            digest_secret.get_secret_value().encode("utf-8")
        ) < 32:
            raise ValueError(
                "WORKER_OTP_DIGEST_SECRET must contain at least 32 bytes"
            )
        encryption_secret = self.worker_otp_encryption_key
        encryption_key = None
        if encryption_secret is not None:
            try:
                encryption_key = base64.b64decode(
                    encryption_secret.get_secret_value(),
                    validate=True,
                )
            except (binascii.Error, ValueError):
                raise ValueError(
                    "WORKER_OTP_ENCRYPTION_KEY must be valid Base64"
                ) from None
            if len(encryption_key) != 32:
                raise ValueError(
                    "WORKER_OTP_ENCRYPTION_KEY must decode to exactly 32 bytes"
                )
            configured_secret_values = [
                value
                for value in (
                    self.jwt_secret_key,
                    worker_jwt_secret.get_secret_value()
                    if worker_jwt_secret is not None
                    else None,
                    digest_secret.get_secret_value()
                    if digest_secret is not None
                    else None,
                )
                if value is not None
            ]
            if (
                encryption_key
                in [value.encode("utf-8") for value in configured_secret_values]
                or encryption_secret.get_secret_value()
                in configured_secret_values
            ):
                raise ValueError(
                    "WORKER_OTP_ENCRYPTION_KEY must differ from all "
                    "authentication and digest secrets"
                )
        if (
            worker_jwt_secret is not None
            and digest_secret is not None
            and worker_jwt_secret.get_secret_value()
            == digest_secret.get_secret_value()
        ):
            raise ValueError(
                "WORKER_JWT_SECRET_KEY must differ from "
                "WORKER_OTP_DIGEST_SECRET"
            )

        if self.worker_otp_delivery_mode == "whatsapp_template":
            if digest_secret is None:
                raise ValueError(
                    "WORKER_OTP_DIGEST_SECRET is required for Worker OTP"
                )
            if encryption_secret is None:
                raise ValueError(
                    "WORKER_OTP_ENCRYPTION_KEY is required for Worker OTP"
                )
            if (
                self.worker_otp_auth_template_name is None
                or self.worker_otp_auth_template_language_code is None
            ):
                raise ValueError(
                    "Worker OTP Authentication template name and language "
                    "are required"
                )
            if not all(
                (
                    self.whatsapp_access_token,
                    self.whatsapp_phone_number_id,
                    self.whatsapp_api_version,
                )
            ):
                raise ValueError(
                    "WhatsApp Cloud API configuration is required for "
                    "Worker OTP delivery"
                )

        if (
            self.worker_otp_resend_cooldown_seconds
            >= self.worker_otp_expiry_seconds
        ):
            raise ValueError(
                "Worker OTP resend cooldown must be shorter than its expiry"
            )

        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
