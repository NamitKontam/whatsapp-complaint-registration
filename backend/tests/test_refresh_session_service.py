import hashlib
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.admin import Admin
from app.models.department import Department
from app.models.refresh_session import RefreshSession
from app.models.worker import Worker
from app.services import refresh_session_service
from app.services.refresh_session_service import (
    InvalidRefreshSessionError,
    RefreshSessionAccountError,
    RefreshSessionPersistenceError,
    RefreshSessionResult,
    RefreshTokenReuseError,
    create_refresh_session,
    revoke_all_refresh_sessions,
    revoke_refresh_session,
    rotate_refresh_session,
)

_NOW = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


def _create_admin(db_session, *, is_active=True):
    admin = Admin(
        name="Refresh Service Admin",
        email=f"refresh-service-{uuid4()}@example.com",
        password_hash="unused-test-password-hash",
        is_active=is_active,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _create_worker(db_session, *, is_active=True):
    department = Department(name=f"Refresh Service Department {uuid4()}")
    db_session.add(department)
    db_session.flush()
    worker = Worker(
        name="Refresh Service Worker",
        phone_number=f"+1555{uuid4().int % 10**7:07d}",
        department_id=department.id,
        is_active=is_active,
    )
    db_session.add(worker)
    db_session.flush()
    return worker


def _stored_session(db_session, result):
    return db_session.scalar(
        select(RefreshSession).where(RefreshSession.id == result.session_id)
    )


def test_create_admin_session_returns_raw_token_once_and_stores_only_hash(
    db_session,
    monkeypatch,
):
    admin = _create_admin(db_session)
    raw_token = "one-time-opaque-refresh-token"
    generated_sizes = []

    def generate_token(size):
        generated_sizes.append(size)
        return raw_token

    monkeypatch.setattr(
        refresh_session_service.secrets,
        "token_urlsafe",
        generate_token,
    )

    result = create_refresh_session(db_session, admin_id=admin.id, now=_NOW)
    stored = _stored_session(db_session, result)

    assert isinstance(result, RefreshSessionResult)
    assert result.refresh_token == raw_token
    assert generated_sizes == [48]
    assert stored.token_hash == hashlib.sha256(raw_token.encode()).hexdigest()
    assert raw_token not in stored.token_hash
    assert stored.admin_id == admin.id
    assert stored.worker_id is None
    assert stored.token_version == admin.token_version
    assert stored.created_at == _NOW
    assert stored.last_used_at == _NOW
    assert stored.idle_expires_at == _NOW + timedelta(days=7)
    assert stored.absolute_expires_at == _NOW + timedelta(days=30)


def test_create_worker_session_belongs_to_worker(db_session):
    worker = _create_worker(db_session)

    result = create_refresh_session(db_session, worker_id=worker.id, now=_NOW)
    stored = _stored_session(db_session, result)

    assert stored.admin_id is None
    assert stored.worker_id == worker.id
    assert stored.token_version == worker.token_version
    assert result.family_id == stored.family_id


def test_session_creation_rejects_missing_inactive_or_multiple_accounts(
    db_session,
):
    inactive_admin = _create_admin(db_session, is_active=False)
    worker = _create_worker(db_session)

    with pytest.raises(RefreshSessionAccountError):
        create_refresh_session(db_session, now=_NOW)
    with pytest.raises(RefreshSessionAccountError):
        create_refresh_session(db_session, admin_id=inactive_admin.id, now=_NOW)
    with pytest.raises(RefreshSessionAccountError):
        create_refresh_session(
            db_session,
            admin_id=inactive_admin.id,
            worker_id=worker.id,
            now=_NOW,
        )

    assert db_session.scalar(select(RefreshSession.id)) is None


def test_rotation_preserves_family_absolute_expiry_and_links_sessions(db_session):
    admin = _create_admin(db_session)
    initial = create_refresh_session(db_session, admin_id=admin.id, now=_NOW)
    rotated_at = _NOW + timedelta(days=1)

    rotated = rotate_refresh_session(
        db_session,
        refresh_token=initial.refresh_token,
        now=rotated_at,
    )
    old_session = _stored_session(db_session, initial)
    new_session = _stored_session(db_session, rotated)

    assert rotated.refresh_token != initial.refresh_token
    assert new_session.token_hash == hashlib.sha256(
        rotated.refresh_token.encode()
    ).hexdigest()
    assert new_session.family_id == old_session.family_id
    assert new_session.absolute_expires_at == old_session.absolute_expires_at
    assert new_session.idle_expires_at == rotated_at + timedelta(days=7)
    assert old_session.revoked_at == rotated_at
    assert old_session.last_used_at == rotated_at
    assert old_session.replaced_by_id == new_session.id


def test_rotation_caps_idle_expiry_at_absolute_expiry(db_session):
    admin = _create_admin(db_session)
    initial = create_refresh_session(db_session, admin_id=admin.id, now=_NOW)
    old_session = _stored_session(db_session, initial)
    absolute_expiry = _NOW + timedelta(days=3)
    old_session.absolute_expires_at = absolute_expiry
    old_session.idle_expires_at = _NOW + timedelta(days=7)
    db_session.commit()

    rotated = rotate_refresh_session(
        db_session,
        refresh_token=initial.refresh_token,
        now=_NOW + timedelta(days=1),
    )
    new_session = _stored_session(db_session, rotated)

    assert new_session.idle_expires_at == absolute_expiry
    assert new_session.absolute_expires_at == absolute_expiry


@pytest.mark.parametrize(
    ("expiry_kind", "rotation_delta"),
    [
        ("idle", timedelta(days=8)),
        ("absolute", timedelta(days=31)),
    ],
)
def test_expired_session_is_rejected_and_revoked(
    db_session,
    expiry_kind,
    rotation_delta,
):
    admin = _create_admin(db_session)
    initial = create_refresh_session(db_session, admin_id=admin.id, now=_NOW)
    if expiry_kind == "absolute":
        stored = _stored_session(db_session, initial)
        stored.idle_expires_at = _NOW + timedelta(days=35)
        db_session.commit()

    failure_time = _NOW + rotation_delta
    with pytest.raises(InvalidRefreshSessionError, match="expired"):
        rotate_refresh_session(
            db_session,
            refresh_token=initial.refresh_token,
            now=failure_time,
        )

    assert _stored_session(db_session, initial).revoked_at == failure_time


def test_revoked_token_cannot_be_rotated(db_session):
    admin = _create_admin(db_session)
    initial = create_refresh_session(db_session, admin_id=admin.id, now=_NOW)

    assert revoke_refresh_session(
        db_session,
        refresh_token=initial.refresh_token,
        now=_NOW + timedelta(minutes=1),
    )
    with pytest.raises(InvalidRefreshSessionError, match="revoked"):
        rotate_refresh_session(
            db_session,
            refresh_token=initial.refresh_token,
            now=_NOW + timedelta(minutes=2),
        )


def test_token_version_mismatch_revokes_and_rejects_session(db_session):
    admin = _create_admin(db_session)
    initial = create_refresh_session(db_session, admin_id=admin.id, now=_NOW)
    admin.token_version += 1
    db_session.commit()
    failure_time = _NOW + timedelta(minutes=1)

    with pytest.raises(InvalidRefreshSessionError, match="account"):
        rotate_refresh_session(
            db_session,
            refresh_token=initial.refresh_token,
            now=failure_time,
        )

    assert _stored_session(db_session, initial).revoked_at == failure_time


@pytest.mark.parametrize("account_state", ["inactive", "deleted"])
def test_inactive_or_deleted_account_cannot_rotate_session(
    db_session,
    account_state,
):
    admin = _create_admin(db_session)
    initial = create_refresh_session(db_session, admin_id=admin.id, now=_NOW)
    if account_state == "inactive":
        admin.is_active = False
        db_session.commit()
    else:
        db_session.delete(admin)
        db_session.commit()

    with pytest.raises(InvalidRefreshSessionError):
        rotate_refresh_session(
            db_session,
            refresh_token=initial.refresh_token,
            now=_NOW + timedelta(minutes=1),
        )


def test_reused_rotated_token_revokes_family_before_raising(db_session):
    admin = _create_admin(db_session)
    initial = create_refresh_session(db_session, admin_id=admin.id, now=_NOW)
    rotated = rotate_refresh_session(
        db_session,
        refresh_token=initial.refresh_token,
        now=_NOW + timedelta(minutes=1),
    )
    reuse_time = _NOW + timedelta(minutes=2)

    with pytest.raises(RefreshTokenReuseError):
        rotate_refresh_session(
            db_session,
            refresh_token=initial.refresh_token,
            now=reuse_time,
        )

    family_sessions = db_session.scalars(
        select(RefreshSession).where(
            RefreshSession.family_id == initial.family_id,
        )
    ).all()
    assert len(family_sessions) == 2
    old_session = _stored_session(db_session, initial)
    new_session = _stored_session(db_session, rotated)
    assert old_session.revoked_at == _NOW + timedelta(minutes=1)
    assert new_session.revoked_at == reuse_time
    with pytest.raises(InvalidRefreshSessionError):
        rotate_refresh_session(
            db_session,
            refresh_token=rotated.refresh_token,
            now=reuse_time + timedelta(minutes=1),
        )


def test_can_revoke_one_session_and_all_sessions_for_account(db_session):
    admin = _create_admin(db_session)
    first = create_refresh_session(db_session, admin_id=admin.id, now=_NOW)
    second = create_refresh_session(
        db_session,
        admin_id=admin.id,
        now=_NOW + timedelta(seconds=1),
    )
    third = create_refresh_session(
        db_session,
        admin_id=admin.id,
        now=_NOW + timedelta(seconds=2),
    )

    assert revoke_refresh_session(
        db_session,
        refresh_token=first.refresh_token,
        now=_NOW + timedelta(minutes=1),
    )
    assert not revoke_refresh_session(
        db_session,
        refresh_token=first.refresh_token,
        now=_NOW + timedelta(minutes=2),
    )
    assert (
        revoke_all_refresh_sessions(
            db_session,
            admin_id=admin.id,
            now=_NOW + timedelta(minutes=3),
        )
        == 2
    )

    for result in (first, second, third):
        with pytest.raises(InvalidRefreshSessionError):
            rotate_refresh_session(
                db_session,
                refresh_token=result.refresh_token,
                now=_NOW + timedelta(minutes=4),
            )


def test_can_revoke_all_worker_sessions(db_session):
    worker = _create_worker(db_session)
    sessions = [
        create_refresh_session(
            db_session,
            worker_id=worker.id,
            now=_NOW + timedelta(seconds=index),
        )
        for index in range(2)
    ]

    assert (
        revoke_all_refresh_sessions(
            db_session,
            worker_id=worker.id,
            now=_NOW + timedelta(minutes=1),
        )
        == 2
    )
    assert all(
        _stored_session(db_session, result).revoked_at
        == _NOW + timedelta(minutes=1)
        for result in sessions
    )


def test_concurrent_rotation_detects_reuse_and_revokes_family(test_engine):
    admin_id = uuid4()
    with Session(test_engine) as setup_session:
        admin = Admin(
            id=admin_id,
            name="Concurrent Refresh Admin",
            email=f"refresh-concurrent-{uuid4()}@example.com",
            password_hash="unused-test-password-hash",
        )
        setup_session.add(admin)
        setup_session.commit()
        initial = create_refresh_session(
            setup_session,
            admin_id=admin_id,
            now=_NOW,
        )

    barrier = threading.Barrier(2)

    def attempt_rotation():
        with Session(test_engine) as session:
            barrier.wait(timeout=10)
            try:
                rotate_refresh_session(
                    session,
                    refresh_token=initial.refresh_token,
                    now=_NOW + timedelta(minutes=1),
                )
                return "rotated"
            except RefreshTokenReuseError:
                return "reused"

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(lambda _: attempt_rotation(), range(2)))

        assert sorted(outcomes) == ["reused", "rotated"]
        with Session(test_engine) as verify_session:
            family_sessions = verify_session.scalars(
                select(RefreshSession).where(
                    RefreshSession.family_id == initial.family_id,
                )
            ).all()
            assert len(family_sessions) == 2
            assert all(session.revoked_at is not None for session in family_sessions)
    finally:
        with Session(test_engine) as cleanup_session:
            cleanup_session.execute(
                delete(RefreshSession).where(
                    RefreshSession.admin_id == admin_id,
                )
            )
            cleanup_session.execute(delete(Admin).where(Admin.id == admin_id))
            cleanup_session.commit()


def test_revoke_all_requires_exactly_one_account(db_session):
    with pytest.raises(RefreshSessionAccountError):
        revoke_all_refresh_sessions(db_session, now=_NOW)


def test_database_failure_is_reported(monkeypatch, db_session):
    admin = _create_admin(db_session)

    def fail_commit():
        raise SQLAlchemyError("simulated commit failure")

    monkeypatch.setattr(db_session, "commit", fail_commit)
    with pytest.raises(RefreshSessionPersistenceError, match="could not be persisted"):
        create_refresh_session(db_session, admin_id=admin.id, now=_NOW)
