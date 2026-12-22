from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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
    worker_otp_delivery_mode: Literal[
        "disabled",
        "development_console",
    ] = "disabled"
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

    @model_validator(mode="after")
    def validate_worker_otp_settings(self):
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

        if (
            self.worker_otp_resend_cooldown_seconds
            >= self.worker_otp_expiry_seconds
        ):
            raise ValueError(
                "Worker OTP resend cooldown must be shorter than its expiry"
            )

        if self.worker_otp_delivery_mode == "development_console":
            if self.app_env.casefold() != "development":
                raise ValueError(
                    "Development console OTP delivery requires APP_ENV=development"
                )
            if digest_secret is None:
                raise ValueError(
                    "WORKER_OTP_DIGEST_SECRET is required for Worker OTP"
                )

        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
