import hashlib
import hmac
import ipaddress
import secrets
import uuid
from datetime import datetime, timedelta
from functools import lru_cache

from fastapi import HTTPException, status
from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.admin_validation import normalize_admin_email
from app.core.config import get_settings
from app.core.security import hash_password, verify_password
from app.models.admin import Admin
from app.models.admin_login_rate_limit import AdminLoginRateLimitBucket


@lru_cache(maxsize=1)
def _dummy_admin_password_hash() -> str:
    return hash_password(secrets.token_urlsafe(32))


def _admin_login_key_digest(
    secret: bytes,
    *,
    scope: str,
    value: str,
) -> str:
    message = f"admin-login-rate-v1\0{scope}\0{value}".encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def _advisory_lock_id(key_digest: str) -> int:
    return int.from_bytes(bytes.fromhex(key_digest[:16]), "big", signed=True)


def _active_failure_count(
    db: Session,
    *,
    scope: str,
    key_digest: str,
    now: datetime,
) -> int:
    bucket = db.scalar(
        select(AdminLoginRateLimitBucket).where(
            AdminLoginRateLimitBucket.scope == scope,
            AdminLoginRateLimitBucket.key_digest == key_digest,
        )
    )
    if bucket is None or bucket.window_expires_at <= now:
        return 0
    return bucket.failure_count


def _record_admin_login_failure(
    db: Session,
    *,
    scope: str,
    key_digest: str,
    now: datetime,
    window_seconds: int,
) -> None:
    window_expired = AdminLoginRateLimitBucket.window_expires_at <= now
    statement = (
        insert(AdminLoginRateLimitBucket)
        .values(
            id=uuid.uuid4(),
            scope=scope,
            key_digest=key_digest,
            failure_count=1,
            window_started_at=now,
            window_expires_at=now + timedelta(seconds=window_seconds),
        )
        .on_conflict_do_update(
            constraint="uq_admin_login_rate_limit_scope_key",
            set_={
                "failure_count": case(
                    (window_expired, 1),
                    else_=AdminLoginRateLimitBucket.failure_count + 1,
                ),
                "window_started_at": case(
                    (window_expired, now),
                    else_=AdminLoginRateLimitBucket.window_started_at,
                ),
                "window_expires_at": case(
                    (
                        window_expired,
                        now + timedelta(seconds=window_seconds),
                    ),
                    else_=AdminLoginRateLimitBucket.window_expires_at,
                ),
                "updated_at": now,
            },
        )
    )
    db.execute(statement)


def authenticate_admin(
    db: Session,
    *,
    email: str,
    password: str,
    client_ip: str,
) -> Admin | None:
    """Authenticate an Admin while serializing failure limits per IP and pair."""
    settings = get_settings()
    secret = settings.admin_login_rate_limit_secret.get_secret_value().encode("utf-8")
    normalized_email = normalize_admin_email(email)
    try:
        normalized_ip = ipaddress.ip_address(client_ip).compressed
    except ValueError:
        raise ValueError("Invalid Admin login client IP address") from None

    account_ip_digest = _admin_login_key_digest(
        secret,
        scope="ACCOUNT_IP",
        value=f"{normalized_email}\0{normalized_ip}",
    )
    ip_digest = _admin_login_key_digest(
        secret,
        scope="IP",
        value=normalized_ip,
    )
    lock_ids = sorted(
        {
            _advisory_lock_id(account_ip_digest),
            _advisory_lock_id(ip_digest),
        }
    )

    try:
        for lock_id in lock_ids:
            db.execute(select(func.pg_advisory_xact_lock(lock_id)))

        now = db.scalar(select(func.now()))
        if not isinstance(now, datetime):
            raise TypeError("Database clock did not return a datetime")
        if now.tzinfo is None or now.utcoffset() is None:
            raise RuntimeError("Database clock did not return a timezone")

        if (
            _active_failure_count(
                db,
                scope="ACCOUNT_IP",
                key_digest=account_ip_digest,
                now=now,
            )
            >= settings.admin_login_account_ip_failure_limit
            or _active_failure_count(
                db,
                scope="IP",
                key_digest=ip_digest,
                now=now,
            )
            >= settings.admin_login_ip_failure_limit
        ):
            db.commit()
            return None

        admin = db.scalar(select(Admin).where(Admin.email == normalized_email))
        password_hash = (
            admin.password_hash
            if admin is not None and admin.is_active
            else _dummy_admin_password_hash()
        )
        password_matches = verify_password(password, password_hash)
        if admin is not None and admin.is_active and password_matches:
            db.execute(
                AdminLoginRateLimitBucket.__table__.delete().where(
                    AdminLoginRateLimitBucket.scope == "ACCOUNT_IP",
                    AdminLoginRateLimitBucket.key_digest == account_ip_digest,
                )
            )
            db.commit()
            return admin

        _record_admin_login_failure(
            db,
            scope="ACCOUNT_IP",
            key_digest=account_ip_digest,
            now=now,
            window_seconds=settings.admin_login_rate_limit_window_seconds,
        )
        _record_admin_login_failure(
            db,
            scope="IP",
            key_digest=ip_digest,
            now=now,
            window_seconds=settings.admin_login_rate_limit_window_seconds,
        )
        db.commit()
        return None
    except Exception:
        db.rollback()
        raise


def change_admin_password(
    db: Session,
    *,
    admin_id: uuid.UUID,
    expected_token_version: int,
    current_password: str,
    new_password: str,
) -> None:
    """Change an active admin's password and invalidate existing tokens."""
    try:
        admin = db.scalar(
            select(Admin)
            .where(Admin.id == admin_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if admin is None or not admin.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired authentication credentials",
                headers={"WWW-Authenticate": "Bearer"},
            )

        if not verify_password(current_password, admin.password_hash):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password is incorrect",
            )

        if admin.token_version != expected_token_version:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired authentication credentials",
                headers={"WWW-Authenticate": "Bearer"},
            )

        if new_password == current_password:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="New password must differ from current password",
            )

        admin.password_hash = hash_password(new_password)
        admin.token_version += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
