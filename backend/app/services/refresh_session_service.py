import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.admin import Admin
from app.models.refresh_session import RefreshSession
from app.models.worker import Worker

_REFRESH_TOKEN_BYTES = 48
_IDLE_LIFETIME = timedelta(days=7)
_ABSOLUTE_LIFETIME = timedelta(days=30)


@dataclass(frozen=True)
class RefreshSessionResult:
    refresh_token: str
    session_id: uuid.UUID
    family_id: uuid.UUID
    idle_expires_at: datetime
    absolute_expires_at: datetime


class RefreshSessionError(RuntimeError):
    """Base error for refresh-session operations."""


class RefreshSessionAccountError(RefreshSessionError):
    """Raised when an account cannot own a refresh session."""


class InvalidRefreshSessionError(RefreshSessionError):
    """Raised when a refresh token is invalid or its session is unusable."""


class RefreshTokenReuseError(InvalidRefreshSessionError):
    """Raised after reuse revokes the token's entire session family."""


class RefreshSessionPersistenceError(RefreshSessionError):
    """Raised when a refresh-session database operation cannot be persisted."""


def _session_matches_account_type(
    session: RefreshSession,
    expected_account_type: Literal["admin", "worker"] | None,
) -> bool:
    if expected_account_type is None:
        return True
    if expected_account_type == "admin":
        return session.admin_id is not None and session.worker_id is None
    return session.worker_id is not None and session.admin_id is None


def _validate_account_ids(
    *,
    admin_id: uuid.UUID | None,
    worker_id: uuid.UUID | None,
) -> None:
    if (admin_id is None) == (worker_id is None):
        raise RefreshSessionAccountError(
            "Exactly one Admin or Worker account is required."
        )
    if admin_id is not None and not isinstance(admin_id, uuid.UUID):
        raise RefreshSessionAccountError("Admin account ID must be a UUID.")
    if worker_id is not None and not isinstance(worker_id, uuid.UUID):
        raise RefreshSessionAccountError("Worker account ID must be a UUID.")


def _lock_account(
    db: Session,
    *,
    admin_id: uuid.UUID | None,
    worker_id: uuid.UUID | None,
) -> Admin | Worker | None:
    if admin_id is not None:
        return db.scalar(
            select(Admin)
            .where(Admin.id == admin_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    if worker_id is not None:
        return db.scalar(
            select(Worker)
            .where(Worker.id == worker_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    raise RefreshSessionAccountError(
        "Exactly one Admin or Worker account is required."
    )


def _database_now(db: Session, value: datetime | None) -> datetime:
    current_time = value if value is not None else db.scalar(select(func.now()))
    if not isinstance(current_time, datetime):
        raise TypeError("Database clock did not return a datetime")
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime")
    return current_time.astimezone(UTC)


def _token_hash(refresh_token: str) -> str:
    if not isinstance(refresh_token, str) or not refresh_token:
        raise InvalidRefreshSessionError("Refresh token is invalid.")
    return hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()


def _new_refresh_token() -> str:
    return secrets.token_urlsafe(_REFRESH_TOKEN_BYTES)


def _new_session(
    *,
    admin_id: uuid.UUID | None,
    worker_id: uuid.UUID | None,
    token_version: int,
    family_id: uuid.UUID,
    refresh_token: str,
    created_at: datetime,
    absolute_expires_at: datetime,
) -> RefreshSession:
    return RefreshSession(
        admin_id=admin_id,
        worker_id=worker_id,
        token_hash=_token_hash(refresh_token),
        family_id=family_id,
        token_version=token_version,
        created_at=created_at,
        last_used_at=created_at,
        idle_expires_at=min(
            created_at + _IDLE_LIFETIME,
            absolute_expires_at,
        ),
        absolute_expires_at=absolute_expires_at,
    )


def _result(session: RefreshSession, refresh_token: str) -> RefreshSessionResult:
    return RefreshSessionResult(
        refresh_token=refresh_token,
        session_id=session.id,
        family_id=session.family_id,
        idle_expires_at=session.idle_expires_at,
        absolute_expires_at=session.absolute_expires_at,
    )


def _invalid_session(db: Session, message: str) -> None:
    db.rollback()
    raise InvalidRefreshSessionError(message)


def _revoke_family(
    db: Session,
    *,
    family_id: uuid.UUID,
    revoked_at: datetime,
) -> None:
    family_sessions = db.scalars(
        select(RefreshSession)
        .where(RefreshSession.family_id == family_id)
        .order_by(RefreshSession.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    for session in family_sessions:
        if session.revoked_at is None:
            session.revoked_at = revoked_at


def create_refresh_session(
    db: Session,
    *,
    admin_id: uuid.UUID | None = None,
    worker_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> RefreshSessionResult:
    """Create an active account session and return its opaque token once."""
    _validate_account_ids(admin_id=admin_id, worker_id=worker_id)
    try:
        account = _lock_account(
            db,
            admin_id=admin_id,
            worker_id=worker_id,
        )
        if account is None or not account.is_active:
            db.rollback()
            raise RefreshSessionAccountError(
                "Active Admin or Worker account was not found."
            )

        created_at = _database_now(db, now)
        refresh_token = _new_refresh_token()
        session = _new_session(
            admin_id=admin_id,
            worker_id=worker_id,
            token_version=account.token_version,
            family_id=uuid.uuid4(),
            refresh_token=refresh_token,
            created_at=created_at,
            absolute_expires_at=created_at + _ABSOLUTE_LIFETIME,
        )
        db.add(session)
        db.flush()
        result = _result(session, refresh_token)
        db.commit()
        return result
    except RefreshSessionError:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise RefreshSessionPersistenceError(
            "Refresh session could not be persisted."
        ) from None
    except Exception:
        db.rollback()
        raise


def rotate_refresh_session(
    db: Session,
    *,
    refresh_token: str,
    now: datetime | None = None,
    expected_account_type: Literal["admin", "worker"] | None = None,
) -> RefreshSessionResult:
    """Rotate a valid refresh token, revoking the old session atomically."""
    token_hash = _token_hash(refresh_token)
    try:
        candidate = db.scalar(
            select(RefreshSession).where(
                RefreshSession.token_hash == token_hash,
            )
        )
        if candidate is None:
            _invalid_session(db, "Refresh session is invalid.")

        admin_id = candidate.admin_id
        worker_id = candidate.worker_id
        account = _lock_account(
            db,
            admin_id=admin_id,
            worker_id=worker_id,
        )
        if account is None:
            _invalid_session(db, "Refresh session is invalid.")

        session = db.scalar(
            select(RefreshSession)
            .where(
                RefreshSession.id == candidate.id,
                RefreshSession.token_hash == token_hash,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if session is None:
            _invalid_session(db, "Refresh session is invalid.")
        if not _session_matches_account_type(session, expected_account_type):
            _invalid_session(db, "Refresh session is invalid.")

        current_time = _database_now(db, now)
        if session.replaced_by_id is not None:
            _revoke_family(
                db,
                family_id=session.family_id,
                revoked_at=current_time,
            )
            db.commit()
            raise RefreshTokenReuseError(
                "Refresh token reuse detected; its session family was revoked."
            )

        if session.revoked_at is not None:
            _invalid_session(db, "Refresh session is revoked.")
        if (
            session.idle_expires_at <= current_time
            or session.absolute_expires_at <= current_time
        ):
            session.revoked_at = current_time
            db.commit()
            raise InvalidRefreshSessionError("Refresh session has expired.")
        if not account.is_active or account.token_version != session.token_version:
            session.revoked_at = current_time
            db.commit()
            raise InvalidRefreshSessionError(
                "Refresh session is no longer valid for this account."
            )

        next_token = _new_refresh_token()
        next_session = _new_session(
            admin_id=session.admin_id,
            worker_id=session.worker_id,
            token_version=account.token_version,
            family_id=session.family_id,
            refresh_token=next_token,
            created_at=current_time,
            absolute_expires_at=session.absolute_expires_at,
        )
        db.add(next_session)
        db.flush()
        session.revoked_at = current_time
        session.last_used_at = current_time
        session.replaced_by_id = next_session.id
        result = _result(next_session, next_token)
        db.commit()
        return result
    except RefreshSessionError:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise RefreshSessionPersistenceError(
            "Refresh session rotation could not be persisted."
        ) from None
    except Exception:
        db.rollback()
        raise


def revoke_refresh_session(
    db: Session,
    *,
    refresh_token: str,
    now: datetime | None = None,
    expected_account_type: Literal["admin", "worker"] | None = None,
) -> bool:
    """Revoke one session; return whether an active session was changed."""
    token_hash = _token_hash(refresh_token)
    try:
        candidate = db.scalar(
            select(RefreshSession).where(
                RefreshSession.token_hash == token_hash,
            )
        )
        if candidate is None:
            db.rollback()
            return False

        account = _lock_account(
            db,
            admin_id=candidate.admin_id,
            worker_id=candidate.worker_id,
        )
        if account is None:
            db.rollback()
            return False

        session = db.scalar(
            select(RefreshSession)
            .where(
                RefreshSession.id == candidate.id,
                RefreshSession.token_hash == token_hash,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if session is None or session.revoked_at is not None:
            db.rollback()
            return False
        if not _session_matches_account_type(session, expected_account_type):
            db.rollback()
            return False

        session.revoked_at = _database_now(db, now)
        db.commit()
        return True
    except RefreshSessionError:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise RefreshSessionPersistenceError(
            "Refresh session could not be revoked."
        ) from None
    except Exception:
        db.rollback()
        raise


def revoke_all_refresh_sessions(
    db: Session,
    *,
    admin_id: uuid.UUID | None = None,
    worker_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> int:
    """Revoke all active refresh sessions for exactly one account."""
    _validate_account_ids(admin_id=admin_id, worker_id=worker_id)
    try:
        account = _lock_account(
            db,
            admin_id=admin_id,
            worker_id=worker_id,
        )
        if account is None:
            db.rollback()
            return 0

        current_time = _database_now(db, now)
        query = select(RefreshSession).where(
            RefreshSession.revoked_at.is_(None),
        )
        if admin_id is not None:
            query = query.where(RefreshSession.admin_id == admin_id)
        else:
            query = query.where(RefreshSession.worker_id == worker_id)

        sessions = db.scalars(
            query.order_by(RefreshSession.id).with_for_update()
        ).all()
        for session in sessions:
            session.revoked_at = current_time
        db.commit()
        return len(sessions)
    except RefreshSessionError:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise RefreshSessionPersistenceError(
            "Refresh sessions could not be revoked."
        ) from None
    except Exception:
        db.rollback()
        raise
