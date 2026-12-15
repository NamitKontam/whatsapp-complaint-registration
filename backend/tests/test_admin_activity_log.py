from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.admin import Admin, AdminRole
from app.models.admin_activity_log import (
    AdminActivityAction,
    AdminActivityLog,
    AdminActivitySource,
)


def _create_admin(db_session, email):
    admin = Admin(
        name="Activity Log Admin",
        email=email,
        password_hash="test-password-hash",
        role=AdminRole.ADMIN,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def test_create_api_activity_record_with_actor_and_target(db_session):
    actor = _create_admin(db_session, f"actor-{uuid4()}@example.com")
    target = _create_admin(db_session, f"target-{uuid4()}@example.com")
    activity = AdminActivityLog(
        actor_admin_id=actor.id,
        target_admin_id=target.id,
        action=AdminActivityAction.PROFILE_UPDATED,
        source=AdminActivitySource.API,
        before_values={"name": "Old Name"},
        after_values={"name": "New Name"},
    )

    db_session.add(activity)
    db_session.flush()
    db_session.refresh(activity)

    assert activity.id is not None
    assert activity.actor_admin_id == actor.id
    assert activity.target_admin_id == target.id
    assert activity.created_at is not None


def test_create_bootstrap_activity_record_without_actor(db_session):
    target = _create_admin(db_session, f"bootstrap-{uuid4()}@example.com")
    activity = AdminActivityLog(
        actor_admin_id=None,
        target_admin_id=target.id,
        action=AdminActivityAction.ADMIN_CREATED,
        source=AdminActivitySource.BOOTSTRAP,
    )

    db_session.add(activity)
    db_session.flush()

    assert activity.actor_admin_id is None
    assert activity.target_admin_id == target.id


@pytest.mark.parametrize("action", list(AdminActivityAction))
def test_all_admin_activity_actions_can_be_persisted(db_session, action):
    target = _create_admin(db_session, f"action-{uuid4()}@example.com")
    activity = AdminActivityLog(
        actor_admin_id=None,
        target_admin_id=target.id,
        action=action,
        source=AdminActivitySource.BOOTSTRAP,
    )

    db_session.add(activity)
    db_session.flush()

    assert activity.action is action


@pytest.mark.parametrize("bad_reference", ["actor", "target"])
def test_activity_log_rejects_unknown_admin_foreign_keys(db_session, bad_reference):
    actor = _create_admin(db_session, f"actor-{uuid4()}@example.com")
    target = _create_admin(db_session, f"target-{uuid4()}@example.com")
    activity = AdminActivityLog(
        actor_admin_id=uuid4() if bad_reference == "actor" else actor.id,
        target_admin_id=uuid4() if bad_reference == "target" else target.id,
        action=AdminActivityAction.PROFILE_UPDATED,
        source=AdminActivitySource.API,
    )

    db_session.add(activity)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_api_activity_requires_actor(db_session):
    target = _create_admin(db_session, f"api-actor-{uuid4()}@example.com")
    activity = AdminActivityLog(
        actor_admin_id=None,
        target_admin_id=target.id,
        action=AdminActivityAction.PROFILE_UPDATED,
        source=AdminActivitySource.API,
    )

    db_session.add(activity)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_activity_log_requires_target_admin(db_session):
    actor = _create_admin(db_session, f"required-target-{uuid4()}@example.com")
    activity = AdminActivityLog(
        actor_admin_id=actor.id,
        action=AdminActivityAction.PROFILE_UPDATED,
        source=AdminActivitySource.API,
    )

    db_session.add(activity)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


@pytest.mark.parametrize("admin_reference", ["actor", "target"])
def test_admin_deletion_is_restricted_when_activity_references_admin(
    db_session,
    admin_reference,
):
    actor = _create_admin(db_session, f"actor-{uuid4()}@example.com")
    target = _create_admin(db_session, f"target-{uuid4()}@example.com")
    activity = AdminActivityLog(
        actor_admin_id=actor.id,
        target_admin_id=target.id,
        action=AdminActivityAction.PROFILE_UPDATED,
        source=AdminActivitySource.API,
    )
    db_session.add(activity)
    db_session.commit()

    admin_to_delete = actor if admin_reference == "actor" else target
    db_session.delete(admin_to_delete)
    with pytest.raises(IntegrityError):
        db_session.flush()

    db_session.rollback()
    assert db_session.get(AdminActivityLog, activity.id) is not None
