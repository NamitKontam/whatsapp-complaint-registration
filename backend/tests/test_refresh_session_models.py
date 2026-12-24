from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.admin import Admin
from app.models.department import Department
from app.models.refresh_session import RefreshSession
from app.models.worker import Worker


def _create_admin(db_session):
    admin = Admin(
        name="Refresh Session Admin",
        email=f"refresh-session-{uuid4()}@example.com",
        password_hash="unused-test-password-hash",
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _create_worker(db_session):
    department = Department(name=f"Refresh Session Department {uuid4()}")
    db_session.add(department)
    db_session.flush()
    worker = Worker(
        name="Refresh Session Worker",
        phone_number=f"+1555{uuid4().int % 10**7:07d}",
        department_id=department.id,
    )
    db_session.add(worker)
    db_session.flush()
    return worker


def _session_values(*, admin_id=None, worker_id=None, token_hash=None):
    now = datetime.now(UTC)
    return {
        "admin_id": admin_id,
        "worker_id": worker_id,
        "token_hash": token_hash or uuid4().hex,
        "family_id": uuid4(),
        "token_version": 0,
        "idle_expires_at": now + timedelta(days=1),
        "absolute_expires_at": now + timedelta(days=30),
    }


def test_refresh_session_has_required_fields_and_account_indexes(db_session):
    admin = _create_admin(db_session)
    session = RefreshSession(
        **_session_values(admin_id=admin.id),
    )
    db_session.add(session)
    db_session.flush()
    db_session.refresh(session)

    assert session.id is not None
    assert session.admin_id == admin.id
    assert session.worker_id is None
    assert session.family_id is not None
    assert session.token_version == admin.token_version
    assert session.created_at is not None
    assert session.last_used_at is not None
    assert session.idle_expires_at is not None
    assert session.absolute_expires_at is not None
    assert session.revoked_at is None
    assert session.replaced_by_id is None

    indexes = {index.name for index in RefreshSession.__table__.indexes}
    assert indexes == {
        "ix_refresh_sessions_admin_id",
        "ix_refresh_sessions_worker_id",
        "ix_refresh_sessions_family_id",
    }


@pytest.mark.parametrize(
    "both_accounts",
    [False, True],
)
def test_refresh_session_requires_exactly_one_account(
    db_session,
    both_accounts,
):
    values = _session_values()
    if both_accounts:
        values["admin_id"] = _create_admin(db_session).id
        values["worker_id"] = _create_worker(db_session).id

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(RefreshSession(**values))
        db_session.flush()


def test_refresh_session_token_hash_is_unique(db_session):
    admin = _create_admin(db_session)
    token_hash = uuid4().hex
    db_session.add(
        RefreshSession(
            **_session_values(admin_id=admin.id, token_hash=token_hash),
        )
    )
    db_session.flush()

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            RefreshSession(
                **_session_values(admin_id=admin.id, token_hash=token_hash),
            )
        )
        db_session.flush()


def test_refresh_session_account_deletion_cascades_and_replacement_sets_null(
    db_session,
):
    admin = _create_admin(db_session)
    old_session = RefreshSession(**_session_values(admin_id=admin.id))
    replacement = RefreshSession(**_session_values(admin_id=admin.id))
    db_session.add_all([old_session, replacement])
    db_session.flush()
    old_session.replaced_by_id = replacement.id
    db_session.commit()
    old_session_id = old_session.id
    replacement_id = replacement.id
    admin_id = admin.id

    db_session.delete(replacement)
    db_session.flush()
    assert db_session.scalar(
        select(RefreshSession.replaced_by_id).where(
            RefreshSession.id == old_session_id
        )
    ) is None

    db_session.delete(admin)
    db_session.flush()
    assert db_session.scalar(
        select(RefreshSession.id).where(
            RefreshSession.admin_id == admin_id,
        )
    ) is None
    assert db_session.scalar(
        select(RefreshSession.id).where(
            RefreshSession.id == replacement_id,
        )
    ) is None


def test_worker_deletion_cascades_refresh_sessions(db_session):
    worker = _create_worker(db_session)
    session = RefreshSession(**_session_values(worker_id=worker.id))
    db_session.add(session)
    db_session.commit()
    session_id = session.id

    db_session.delete(worker)
    db_session.flush()

    assert db_session.scalar(
        select(RefreshSession.id).where(RefreshSession.id == session_id)
    ) is None
