import base64
import binascii
import ipaddress
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import (
    AnyHttpUrl,
    EmailStr,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

_DEVELOPMENT_ADMIN_LOGIN_RATE_LIMIT_SECRET = (
    "development-only-admin-login-rate-limit-key"
)


class Settings(BaseSettings):
    # Application settings
    app_name: str = "WhatsApp Complaint Registration System"
    app_env: str = "development"
    trusted_proxy_ips: str = ""
    cors_allowed_origins: str = ""
    admin_refresh_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    worker_refresh_cookie_samesite: Literal["lax", "strict", "none"] = "lax"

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
        "whatsapp_text",
    ] = "disabled"
    worker_login_request_expiry_seconds: int = Field(
        default=600,
        gt=0,
        le=86400,
    )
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
    admin_portal_entry_url: str | None = None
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

    # SMTP email configuration
    smtp_host: str | None = None
    smtp_port: int | None = Field(default=None, gt=0, le=65535)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from_email: EmailStr | None = None
    smtp_use_tls: bool | None = None

    # Email outbox configuration
    email_outbox_batch_size: int = Field(
        default=20,
        gt=0,
        le=500,
    )
    email_outbox_poll_interval_seconds: int = Field(
        default=5,
        gt=0,
        le=3600,
    )
    email_outbox_max_attempts: int = Field(
        default=5,
        gt=0,
        le=100,
    )
    email_outbox_retry_base_seconds: int = Field(
        default=30,
        gt=0,
        le=86400,
    )
    email_outbox_retry_max_seconds: int = Field(
        default=3600,
        gt=0,
        le=86400,
    )
    email_outbox_lease_seconds: int = Field(
        default=120,
        gt=0,
        le=86400,
    )

    # WhatsApp Cloud API configuration
    whatsapp_access_token: str | None = None
    whatsapp_phone_number_id: str | None = None
    whatsapp_business_account_id: str | None = None
    whatsapp_business_display_number: str | None = None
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
    supabase_url: AnyHttpUrl | None = None
    supabase_secret_key: SecretStr | None = None
    supabase_storage_bucket: str | None = None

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
    whatsapp_inbox_completed_payload_retention_days: int | None = Field(
        default=None,
        gt=0,
    )
    whatsapp_inbox_cleanup_batch_size: int = Field(
        default=100,
        gt=0,
        le=5000,
    )
    whatsapp_inbox_cleanup_interval_seconds: int = Field(
        default=3600,
        gt=0,
        le=86400,
    )
    pending_whatsapp_status_retention_days: int = Field(
        default=30,
        gt=0,
        le=3650,
    )
    pending_whatsapp_status_cleanup_interval_seconds: int = Field(
        default=3600,
        gt=0,
        le=86400,
    )
    pending_whatsapp_status_cleanup_batch_size: int = Field(
        default=100,
        gt=0,
        le=5000,
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        hide_input_in_errors=True,
    )

    @field_validator("app_env")
    @classmethod
    def normalize_app_environment(cls, value: str) -> str:
        return value.strip().casefold()

    @field_validator("trusted_proxy_ips")
    @classmethod
    def validate_trusted_proxy_ips(cls, value: str) -> str:
        if not value.strip():
            return ""

        entries = [entry.strip() for entry in value.split(",")]
        if any(not entry for entry in entries):
            raise ValueError(
                "TRUSTED_PROXY_IPS must be a comma-separated list of IP addresses or CIDR networks"
            )

        try:
            networks = [ipaddress.ip_network(entry, strict=True) for entry in entries]
        except ValueError:
            raise ValueError(
                "TRUSTED_PROXY_IPS must contain only valid IP addresses or CIDR networks"
            ) from None

        return ",".join(str(network) for network in networks)

    @field_validator("cors_allowed_origins")
    @classmethod
    def validate_cors_allowed_origins(cls, value: str) -> str:
        if not value.strip():
            return ""

        origins = []
        for entry in value.split(","):
            origin = entry.strip()
            if not origin:
                raise ValueError(
                    "CORS_ALLOWED_ORIGINS must be a comma-separated list "
                    "of exact HTTP or HTTPS origins"
                )
            if "*" in origin:
                raise ValueError("CORS_ALLOWED_ORIGINS does not allow wildcard origins")

            try:
                parsed = urlsplit(origin)
            except ValueError:
                raise ValueError(
                    "CORS_ALLOWED_ORIGINS contains an invalid origin"
                ) from None

            if (
                parsed.scheme.lower() not in {"http", "https"}
                or not parsed.netloc
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError(
                    "CORS_ALLOWED_ORIGINS must contain exact origins "
                    "without credentials, paths, query strings, or fragments"
                )

            authority = parsed.netloc.rsplit("@", maxsplit=1)[-1]
            if authority.endswith(":"):
                raise ValueError("CORS_ALLOWED_ORIGINS contains an invalid origin")

            hostname = parsed.hostname
            try:
                host_address = ipaddress.ip_address(hostname)
            except ValueError:
                if ":" in hostname:
                    raise ValueError(
                        "CORS_ALLOWED_ORIGINS contains an invalid host"
                    ) from None
                try:
                    ascii_hostname = hostname.encode("idna").decode("ascii")
                except UnicodeError:
                    raise ValueError(
                        "CORS_ALLOWED_ORIGINS contains an invalid host"
                    ) from None
                if (
                    len(ascii_hostname) > 253
                    or re.fullmatch(
                        r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                        r"\.)*[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                        r"\.?",
                        ascii_hostname,
                    )
                    is None
                ):
                    raise ValueError(
                        "CORS_ALLOWED_ORIGINS contains an invalid host"
                    ) from None
                if re.fullmatch(r"[0-9.]+", ascii_hostname):
                    try:
                        ipaddress.IPv4Address(ascii_hostname.rstrip("."))
                    except ValueError:
                        raise ValueError(
                            "CORS_ALLOWED_ORIGINS contains an invalid host"
                        ) from None
            else:
                if host_address.version == 6 and not authority.startswith("["):
                    raise ValueError("CORS_ALLOWED_ORIGINS contains an invalid host")

            try:
                port = parsed.port
            except ValueError:
                raise ValueError(
                    "CORS_ALLOWED_ORIGINS contains an invalid origin"
                ) from None
            if port is not None and not 0 < port <= 65535:
                raise ValueError("CORS_ALLOWED_ORIGINS contains an invalid origin")

            normalized = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
            origins.append(normalized.rstrip("/"))

        return ",".join(dict.fromkeys(origins))

    def get_cors_allowed_origins(self) -> tuple[str, ...]:
        if not self.cors_allowed_origins:
            return ()
        return tuple(
            origin.strip()
            for origin in self.cors_allowed_origins.split(",")
            if origin.strip()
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

    @field_validator("supabase_url")
    @classmethod
    def validate_supabase_url(cls, value: AnyHttpUrl | None):
        if value is None:
            return None
        if value.username is not None or value.password is not None:
            raise ValueError(
                "SUPABASE_URL cannot contain credentials"
            )
        if value.path not in ("", "/"):
            raise ValueError(
                "SUPABASE_URL cannot contain a path"
            )
        if value.query or value.fragment:
            raise ValueError(
                "SUPABASE_URL cannot contain a query or fragment"
            )
        return value

    @field_validator("supabase_storage_bucket")
    @classmethod
    def validate_supabase_storage_bucket(cls, value: str | None):
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("SUPABASE_STORAGE_BUCKET must not be empty")
        if (
            re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}",
                normalized,
            )
            is None
        ):
            raise ValueError("SUPABASE_STORAGE_BUCKET has an invalid name")
        return normalized

    @model_validator(mode="after")
    def validate_worker_otp_settings(self):
        supabase_values = (
            ("SUPABASE_URL", self.supabase_url),
            ("SUPABASE_SECRET_KEY", self.supabase_secret_key),
            ("SUPABASE_STORAGE_BUCKET", self.supabase_storage_bucket),
        )
        configured_supabase_values = [
            name
            for name, value in supabase_values
            if value is not None
            and (
                not isinstance(value, SecretStr)
                or bool(value.get_secret_value().strip())
            )
        ]
        if configured_supabase_values:
            missing_supabase_values = [
                name
                for name, value in supabase_values
                if value is None
                or (
                    isinstance(value, SecretStr)
                    and not value.get_secret_value().strip()
                )
            ]
            if missing_supabase_values:
                raise ValueError(
                    "Supabase Storage configuration is incomplete; configure: "
                    + ", ".join(missing_supabase_values)
                )

        if self.email_outbox_retry_base_seconds > self.email_outbox_retry_max_seconds:
            raise ValueError(
                "EMAIL_OUTBOX_RETRY_BASE_SECONDS must be no greater than "
                "EMAIL_OUTBOX_RETRY_MAX_SECONDS"
            )

        smtp_password = self.smtp_password
        smtp_values = (
            self.smtp_host,
            self.smtp_port,
            self.smtp_username,
            smtp_password,
            self.smtp_from_email,
            self.smtp_use_tls,
        )
        if any(value is not None for value in smtp_values):
            missing_smtp_settings = [
                name
                for name, value in (
                    ("SMTP_HOST", self.smtp_host),
                    ("SMTP_PORT", self.smtp_port),
                    ("SMTP_USERNAME", self.smtp_username),
                    ("SMTP_PASSWORD", smtp_password),
                    ("SMTP_FROM_EMAIL", self.smtp_from_email),
                    ("SMTP_USE_TLS", self.smtp_use_tls),
                )
                if value is None
                or (
                    isinstance(value, str)
                    and not value.strip()
                )
                or (
                    isinstance(value, SecretStr)
                    and not value.get_secret_value().strip()
                )
            ]
            if missing_smtp_settings:
                raise ValueError(
                    "SMTP configuration is incomplete; configure: "
                    + ", ".join(missing_smtp_settings)
                )
            if (
                self.smtp_host.casefold() == "smtp.gmail.com"
                and (self.smtp_port != 587 or self.smtp_use_tls is not True)
            ):
                raise ValueError(
                    "Gmail SMTP requires SMTP_PORT=587 and SMTP_USE_TLS=true"
                )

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
        worker_jwt_secret = self.worker_jwt_secret_key
        if worker_jwt_secret is not None:
            worker_jwt_value = worker_jwt_secret.get_secret_value()
            if len(worker_jwt_value.encode("utf-8")) < 32:
                raise ValueError("WORKER_JWT_SECRET_KEY must contain at least 32 bytes")
            if worker_jwt_value == self.jwt_secret_key:
                raise ValueError(
                    "WORKER_JWT_SECRET_KEY must differ from JWT_SECRET_KEY"
                )

        digest_secret = self.worker_otp_digest_secret
        if (
            digest_secret is not None
            and len(digest_secret.get_secret_value().encode("utf-8")) < 32
        ):
            raise ValueError("WORKER_OTP_DIGEST_SECRET must contain at least 32 bytes")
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
                or encryption_secret.get_secret_value() in configured_secret_values
            ):
                raise ValueError(
                    "WORKER_OTP_ENCRYPTION_KEY must differ from all "
                    "authentication and digest secrets"
                )
        if (
            worker_jwt_secret is not None
            and digest_secret is not None
            and worker_jwt_secret.get_secret_value() == digest_secret.get_secret_value()
        ):
            raise ValueError(
                "WORKER_JWT_SECRET_KEY must differ from WORKER_OTP_DIGEST_SECRET"
            )
        if encryption_key is not None:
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
                    admin_rate_limit_secret,
                )
                if value is not None
            ]
            if (
                encryption_key
                in [value.encode("utf-8") for value in configured_secret_values]
                or self.worker_otp_encryption_key.get_secret_value()
                in configured_secret_values
            ):
                raise ValueError(
                    "WORKER_OTP_ENCRYPTION_KEY must differ from all "
                    "authentication and digest secrets"
                )

        if self.worker_otp_delivery_mode in {
            "whatsapp_template",
            "whatsapp_text",
        }:
            if digest_secret is None:
                raise ValueError(
                    "WORKER_OTP_DIGEST_SECRET is required when "
                    "Worker OTP delivery is enabled"
                )
            if encryption_secret is None:
                raise ValueError(
                    "WORKER_OTP_ENCRYPTION_KEY is required when "
                    "Worker OTP delivery is enabled"
                )
            if self.worker_otp_delivery_mode == "whatsapp_template" and (
                self.worker_otp_auth_template_name is None
                or self.worker_otp_auth_template_language_code is None
            ):
                raise ValueError(
                    "WORKER_OTP_AUTH_TEMPLATE_NAME and "
                    "WORKER_OTP_AUTH_TEMPLATE_LANGUAGE_CODE are required"
                )
            missing_whatsapp_settings = [
                name
                for name, value in (
                    ("WHATSAPP_ACCESS_TOKEN", self.whatsapp_access_token),
                    ("WHATSAPP_PHONE_NUMBER_ID", self.whatsapp_phone_number_id),
                    ("WHATSAPP_API_VERSION", self.whatsapp_api_version),
                )
                if value is None or not value.strip()
            ]
            if missing_whatsapp_settings:
                raise ValueError(
                    "Worker OTP delivery requires: "
                    + ", ".join(missing_whatsapp_settings)
                )

        if self.worker_otp_resend_cooldown_seconds >= self.worker_otp_expiry_seconds:
            raise ValueError(
                "Worker OTP resend cooldown must be shorter than its expiry"
            )

        self.validate_production_settings()
        return self

    def validate_production_settings(self) -> None:
        """Validate configuration required by enabled production features."""
        if self.app_env not in {"production", "prod"}:
            return

        missing = []
        if not self.cors_allowed_origins.strip():
            missing.append("CORS_ALLOWED_ORIGINS")
        if self.jwt_secret_key is None or not self.jwt_secret_key.strip():
            missing.append("JWT_SECRET_KEY")
        if (
            self.worker_jwt_secret_key is None
            or not self.worker_jwt_secret_key.get_secret_value().strip()
        ):
            missing.append("WORKER_JWT_SECRET_KEY")
        if self.database_url is None or not self.database_url.strip():
            missing.append("DATABASE_URL")
        if self.whatsapp_access_token is None or not self.whatsapp_access_token.strip():
            missing.append("WHATSAPP_ACCESS_TOKEN")
        if (
            self.whatsapp_phone_number_id is None
            or not self.whatsapp_phone_number_id.strip()
        ):
            missing.append("WHATSAPP_PHONE_NUMBER_ID")
        if self.whatsapp_api_version is None or not self.whatsapp_api_version.strip():
            missing.append("WHATSAPP_API_VERSION")
        if self.meta_app_secret is None or not self.meta_app_secret.strip():
            missing.append("META_APP_SECRET")
        if self.whatsapp_verify_token is None or not self.whatsapp_verify_token.strip():
            missing.append("WHATSAPP_VERIFY_TOKEN")
        if (
            self.whatsapp_business_display_number is None
            or not self.whatsapp_business_display_number.strip()
        ):
            missing.append("WHATSAPP_BUSINESS_DISPLAY_NUMBER")
        admin_rate_limit_secret = self.admin_login_rate_limit_secret.get_secret_value()
        if (
            not admin_rate_limit_secret.strip()
            or admin_rate_limit_secret == _DEVELOPMENT_ADMIN_LOGIN_RATE_LIMIT_SECRET
        ):
            missing.append("ADMIN_LOGIN_RATE_LIMIT_SECRET")
        if missing:
            raise ValueError(
                "Production configuration is missing required settings: "
                + ", ".join(missing)
            )

        if self.supabase_url is not None and self.supabase_url.scheme != "https":
            raise ValueError("SUPABASE_URL must use HTTPS in production")

        if self.worker_otp_delivery_mode != "whatsapp_text":
            raise ValueError(
                "WORKER_OTP_DELIVERY_MODE must be whatsapp_text in production"
            )

        admin_jwt_secret = self.jwt_secret_key
        worker_jwt_secret = self.worker_jwt_secret_key.get_secret_value()
        if len(admin_jwt_secret.encode("utf-8")) < 32:
            raise ValueError("JWT_SECRET_KEY must contain at least 32 bytes")
        if len(worker_jwt_secret.encode("utf-8")) < 32:
            raise ValueError("WORKER_JWT_SECRET_KEY must contain at least 32 bytes")
        if self.jwt_algorithm not in {"HS256", "HS384", "HS512"}:
            raise ValueError(
                "JWT_ALGORITHM must be one of HS256, HS384, or HS512 in production"
            )

        independent_secrets = {
            "JWT_SECRET_KEY": admin_jwt_secret,
            "WORKER_JWT_SECRET_KEY": worker_jwt_secret,
            "ADMIN_LOGIN_RATE_LIMIT_SECRET": admin_rate_limit_secret,
        }
        if self.worker_otp_delivery_mode in {
            "whatsapp_template",
            "whatsapp_text",
        }:
            if self.worker_otp_digest_secret is None:
                raise ValueError(
                    "WORKER_OTP_DIGEST_SECRET is required when "
                    "Worker OTP delivery is enabled"
                )
            if self.worker_otp_encryption_key is None:
                raise ValueError(
                    "WORKER_OTP_ENCRYPTION_KEY is required when "
                    "Worker OTP delivery is enabled"
                )
            independent_secrets["WORKER_OTP_DIGEST_SECRET"] = (
                self.worker_otp_digest_secret.get_secret_value()
            )


        secret_items = list(independent_secrets.items())
        for index, (name, value) in enumerate(secret_items):
            for other_name, other_value in secret_items[index + 1 :]:
                if value == other_value:
                    raise ValueError(f"{name} must differ from {other_name}")

        if self.worker_otp_delivery_mode == "whatsapp_template":
            digest = self.worker_otp_digest_secret.get_secret_value()
            if len(digest.encode("utf-8")) < 32:
                raise ValueError(
                    "WORKER_OTP_DIGEST_SECRET must contain at least 32 bytes"
                )
            encryption_secret = self.worker_otp_encryption_key.get_secret_value()
            encryption_key = base64.b64decode(encryption_secret, validate=True)
            if len(encryption_key) != 32:
                raise ValueError(
                    "WORKER_OTP_ENCRYPTION_KEY must decode to exactly 32 bytes"
                )
            if (
                encryption_key
                in [value.encode("utf-8") for value in independent_secrets.values()]
                or encryption_secret in independent_secrets.values()
            ):
                raise ValueError(
                    "WORKER_OTP_ENCRYPTION_KEY must differ from all "
                    "authentication and digest secrets"
                )

        if len(self.meta_app_secret) < 32:
            raise ValueError("META_APP_SECRET must contain at least 32 characters")
        if len(self.whatsapp_verify_token) < 32:
            raise ValueError(
                "WHATSAPP_VERIFY_TOKEN must contain at least 32 characters"
            )
        if re.fullmatch(r"v[0-9]+\.[0-9]+", self.whatsapp_api_version) is None:
            raise ValueError(
                "WHATSAPP_API_VERSION must use the Meta Graph API format vX.Y"
            )
        if re.fullmatch(r"[A-Za-z0-9_-]+", self.whatsapp_phone_number_id) is None:
            raise ValueError("WHATSAPP_PHONE_NUMBER_ID has an invalid format")

        try:
            database_url = make_url(self.database_url)
        except (ArgumentError, TypeError, ValueError):
            raise ValueError("DATABASE_URL is invalid") from None
        if database_url.drivername != "postgresql+psycopg":
            raise ValueError(
                "DATABASE_URL must use the PostgreSQL psycopg driver "
                "(postgresql+psycopg)"
            )
        if not database_url.database or database_url.database == ":memory:":
            raise ValueError("DATABASE_URL must name a persistent PostgreSQL database")

        if not self.media_storage_dir.is_absolute():
            raise ValueError(
                "MEDIA_STORAGE_DIR must be an absolute persistent path in production"
            )

        invitation_values = (
            self.worker_invitation_template_name,
            self.worker_invitation_template_language_code,
            self.worker_portal_entry_url,
        )
        if any(value is not None for value in invitation_values):
            if not all(value is not None for value in invitation_values):
                raise ValueError(
                    "WORKER_INVITATION_TEMPLATE_NAME, "
                    "WORKER_INVITATION_TEMPLATE_LANGUAGE_CODE, and "
                    "WORKER_PORTAL_ENTRY_URL must be configured together"
                )
            if self.worker_portal_entry_url.scheme != "https":
                raise ValueError("WORKER_PORTAL_ENTRY_URL must use HTTPS in production")


@lru_cache
def get_settings() -> Settings:
    return Settings()
