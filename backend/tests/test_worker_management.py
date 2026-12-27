from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.core import jwt as jwt_module
from app.core.jwt import create_access_token
from app.db.session import get_db
from app.main import app
from app.models.admin import Admin, AdminRole
from app.models.department import Department
from app.models.department_membership import DepartmentMembership
from app.models.outbound_whatsapp_message import OutboundWhatsAppMessage
from app.models.worker import Worker
from app.models.worker_invitation import WorkerInvitation
from app.schemas.worker_management import WorkerCreateRequest
from app.services import worker_management_service


@pytest.fixture
def worker_management_client(db_session, monkeypatch):
    settings = SimpleNamespace(
        jwt_secret_key="test-worker-management-secret-value-32-bytes",
        jwt_algorithm="HS256",
        access_token_expire_minutes=30,
    )
    monkeypatch.setattr(jwt_module, "get_settings", lambda: settings)

    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)


def _create_admin(db_session, *, role=AdminRole.ADMIN):
    admin = Admin(
        name=f"Worker Test Admin {uuid4()}",
        email=f"{uuid4()}@example.com",
        password_hash="worker-test-password-hash",
        role=role,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _auth_headers(admin):
    token = create_access_token(str(admin.id), admin.token_version)
    return {"Authorization": f"Bearer {token}"}


def _create_department(db_session, *, is_active=True):
    department = Department(
        name=f"Worker Department {uuid4()}",
        is_active=is_active,
    )
    db_session.add(department)
    db_session.flush()
    return department


def _add_membership(
    db_session,
    admin,
    department,
    *,
    is_active=True,
):
    membership = DepartmentMembership(
        admin_id=admin.id,
        department_id=department.id,
        is_active=is_active,
    )
    db_session.add(membership)
    db_session.flush()
    return membership


def _create_worker(
    db_session,
    department,
    *,
    name=None,
    phone_number=None,
    is_active=True,
):
    worker = Worker(
        name=name or f"Worker {uuid4()}",
        phone_number=phone_number or f"+1202555{uuid4().int % 10**4:04d}",
        department_id=department.id,
        is_active=is_active,
    )
    db_session.add(worker)
    db_session.flush()
    return worker


def _worker_payload(department, *, name="Example Worker", phone_number=None):
    return {
        "name": name,
        "phone_number": phone_number or f"+1202555{uuid4().int % 10**4:04d}",
        "department_id": str(department.id),
    }


def _invitation_settings():
    return SimpleNamespace(
        worker_invitation_template_name="worker_invitation",
        worker_invitation_template_language_code="en_US",
        worker_portal_entry_url="https://portal.example.test/worker/login",
    )


def test_worker_endpoints_require_authentication(worker_management_client):
    workers_response = worker_management_client.get("/api/admin/workers")
    departments_response = worker_management_client.get(
        "/api/admin/workers/departments"
    )

    assert workers_response.status_code == 401
    assert departments_response.status_code == 401


def test_superadmin_cannot_manage_workers(
    worker_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    worker = _create_worker(db_session, department)
    headers = _auth_headers(superadmin)

    listed = worker_management_client.get("/api/admin/workers", headers=headers)
    departments = worker_management_client.get(
        "/api/admin/workers/departments",
        headers=headers,
    )
    created = worker_management_client.post(
        "/api/admin/workers",
        json=_worker_payload(department),
        headers=headers,
    )
    updated = worker_management_client.patch(
        f"/api/admin/workers/{worker.id}",
        json={"name": "Unauthorized"},
        headers=headers,
    )
    status_update = worker_management_client.patch(
        f"/api/admin/workers/{worker.id}/status",
        json={"is_active": False},
        headers=headers,
    )

    assert listed.status_code == 403
    assert departments.status_code == 403
    assert created.status_code == 403
    assert updated.status_code == 403
    assert status_update.status_code == 403


def test_worker_department_options_are_limited_to_active_admin_memberships(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session)
    authorized_department = _create_department(db_session)
    inactive_department = _create_department(db_session, is_active=False)
    inactive_membership_department = _create_department(db_session)
    other_department = _create_department(db_session)
    _add_membership(db_session, admin, authorized_department)
    _add_membership(db_session, admin, inactive_department)
    _add_membership(
        db_session,
        admin,
        inactive_membership_department,
        is_active=False,
    )

    response = worker_management_client.get(
        "/api/admin/workers/departments",
        headers=_auth_headers(admin),
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert [item["id"] for item in response.json()["items"]] == [
        str(authorized_department.id)
    ]
    assert str(inactive_department.id) not in response.text
    assert str(inactive_membership_department.id) not in response.text
    assert str(other_department.id) not in response.text


def test_worker_department_options_include_multiple_active_memberships_only(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session)
    first_department = _create_department(db_session)
    second_department = _create_department(db_session)
    inactive_membership_department = _create_department(db_session)
    inactive_department = _create_department(db_session, is_active=False)
    other_department = _create_department(db_session)
    _add_membership(db_session, admin, first_department)
    _add_membership(db_session, admin, second_department)
    _add_membership(
        db_session,
        admin,
        inactive_membership_department,
        is_active=False,
    )
    _add_membership(db_session, admin, inactive_department)

    response = worker_management_client.get(
        "/api/admin/workers/departments",
        headers=_auth_headers(admin),
    )

    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert {item["id"] for item in response.json()["items"]} == {
        str(first_department.id),
        str(second_department.id),
    }
    assert str(inactive_membership_department.id) not in response.text
    assert str(inactive_department.id) not in response.text
    assert str(other_department.id) not in response.text


def test_superadmin_worker_department_options_include_all_active_departments(
    worker_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    _create_department(db_session)
    _create_department(db_session)
    _create_department(db_session, is_active=False)

    response = worker_management_client.get(
        "/api/admin/workers/departments?page=1&page_size=100",
        headers=_auth_headers(superadmin),
    )

    assert response.status_code == 403


def test_department_admin_worker_lifecycle(worker_management_client, db_session):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _add_membership(db_session, admin, department)
    headers = _auth_headers(admin)

    created = worker_management_client.post(
        "/api/admin/workers",
        json=_worker_payload(
            department,
            name="  Alex Worker  ",
            phone_number="+1 (202) 555-0100",
        ),
        headers=headers,
    )

    assert created.status_code == 201
    worker = created.json()
    assert worker["name"] == "Alex Worker"
    assert worker["phone_number"] == "+12025550100"
    assert worker["department_id"] == str(department.id)
    assert worker["is_active"] is True
    worker_id = worker["id"]

    listed = worker_management_client.get(
        "/api/admin/workers",
        headers=headers,
    )
    detail = worker_management_client.get(
        f"/api/admin/workers/{worker_id}",
        headers=headers,
    )
    assert listed.status_code == detail.status_code == 200
    assert listed.json()["total"] == 1
    assert detail.json()["id"] == worker_id

    updated = worker_management_client.patch(
        f"/api/admin/workers/{worker_id}",
        json={
            "name": "Alex Updated",
            "phone_number": "12025550101",
        },
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Alex Updated"
    assert updated.json()["phone_number"] == "+12025550101"

    deactivated = worker_management_client.patch(
        f"/api/admin/workers/{worker_id}/status",
        json={"is_active": False},
        headers=headers,
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    assert db_session.get(Worker, worker_id) is not None

    activated = worker_management_client.patch(
        f"/api/admin/workers/{worker_id}/status",
        json={"is_active": True},
        headers=headers,
    )
    assert activated.status_code == 200
    assert activated.json()["is_active"] is True


def test_worker_email_create_update_clear_and_response(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _add_membership(db_session, admin, department)
    headers = _auth_headers(admin)

    created = worker_management_client.post(
        "/api/admin/workers",
        json={
            **_worker_payload(department),
            "email": "  Alex.Worker@Example.COM  ",
        },
        headers=headers,
    )

    assert created.status_code == 201
    assert created.json()["email"] == "alex.worker@example.com"
    worker_id = created.json()["id"]

    listed = worker_management_client.get(
        "/api/admin/workers",
        headers=headers,
    )
    detail = worker_management_client.get(
        f"/api/admin/workers/{worker_id}",
        headers=headers,
    )
    assert listed.status_code == detail.status_code == 200
    assert listed.json()["items"][0]["email"] == "alex.worker@example.com"
    assert detail.json()["email"] == "alex.worker@example.com"

    updated = worker_management_client.patch(
        f"/api/admin/workers/{worker_id}",
        json={"email": "  NEW.Address@Example.COM "},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["email"] == "new.address@example.com"

    cleared_null = worker_management_client.patch(
        f"/api/admin/workers/{worker_id}",
        json={"email": None},
        headers=headers,
    )
    assert cleared_null.status_code == 200
    assert cleared_null.json()["email"] is None

    restored = worker_management_client.patch(
        f"/api/admin/workers/{worker_id}",
        json={"email": "restore@example.com"},
        headers=headers,
    )
    assert restored.status_code == 200
    assert restored.json()["email"] == "restore@example.com"

    cleared_empty = worker_management_client.patch(
        f"/api/admin/workers/{worker_id}",
        json={"email": "   "},
        headers=headers,
    )
    assert cleared_empty.status_code == 200
    assert cleared_empty.json()["email"] is None

    worker = db_session.get(Worker, UUID(worker_id))
    assert worker.email is None

    invalid_update = worker_management_client.patch(
        f"/api/admin/workers/{worker_id}",
        json={"email": "invalid-update-email"},
        headers=headers,
    )
    assert invalid_update.status_code == 422


def test_worker_create_without_email_and_reject_invalid_email(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _add_membership(db_session, admin, department)
    headers = _auth_headers(admin)

    created = worker_management_client.post(
        "/api/admin/workers",
        json=_worker_payload(department),
        headers=headers,
    )
    assert created.status_code == 201
    assert created.json()["email"] is None

    invalid = worker_management_client.post(
        "/api/admin/workers",
        json={
            **_worker_payload(department),
            "email": "not-an-email",
        },
        headers=headers,
    )
    assert invalid.status_code == 422


def test_worker_creation_without_consent_does_not_enqueue_invitation(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _add_membership(db_session, admin, department)

    response = worker_management_client.post(
        "/api/admin/workers",
        json=_worker_payload(department),
        headers=_auth_headers(admin),
    )

    assert response.status_code == 201
    assert response.json()["whatsapp_notification_consent"] is False
    assert response.json()["whatsapp_notification_consent_at"] is None
    assert db_session.query(WorkerInvitation).count() == 0
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter(OutboundWhatsAppMessage.worker_invitation_id.is_not(None))
        .count()
        == 0
    )


def test_worker_creation_with_consent_enqueues_one_invitation(
    worker_management_client,
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_management_service,
        "get_settings",
        _invitation_settings,
    )
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _add_membership(db_session, admin, department)
    payload = _worker_payload(
        department,
        phone_number="+12025550129",
    )
    payload["whatsapp_notification_consent"] = True
    payload["whatsapp_notification_consent_source"] = "IN_PERSON"

    created = worker_management_client.post(
        "/api/admin/workers",
        json=payload,
        headers=_auth_headers(admin),
    )
    duplicate = worker_management_client.post(
        "/api/admin/workers",
        json=payload,
        headers=_auth_headers(admin),
    )

    assert created.status_code == 201
    assert duplicate.status_code == 409
    worker_data = created.json()
    assert worker_data["whatsapp_notification_consent"] is True
    assert worker_data["whatsapp_notification_consent_at"] is not None
    assert worker_data["whatsapp_notification_consent_source"] == "IN_PERSON"
    assert worker_data["whatsapp_notification_consent_revoked_at"] is None
    assert db_session.query(WorkerInvitation).count() == 1
    invitation = db_session.query(WorkerInvitation).one()
    outbound = db_session.query(OutboundWhatsAppMessage).one()
    assert str(invitation.worker_id) == worker_data["id"]
    assert invitation.consent_source == "IN_PERSON"
    assert outbound.worker_invitation_id == invitation.id
    assert outbound.recipient == "+12025550129"
    assert outbound.body is None


def test_department_admin_can_record_consent_for_own_worker(
    worker_management_client,
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_management_service,
        "get_settings",
        _invitation_settings,
    )
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _add_membership(db_session, admin, department)

    response = worker_management_client.post(
        "/api/admin/workers",
        json={
            **_worker_payload(department),
            "whatsapp_notification_consent": True,
            "whatsapp_notification_consent_source": "VERBAL",
        },
        headers=_auth_headers(admin),
    )

    assert response.status_code == 201
    assert response.json()["whatsapp_notification_consent"] is True
    assert response.json()["whatsapp_notification_consent_source"] == "VERBAL"
    assert db_session.query(WorkerInvitation).count() == 1


def test_worker_and_invitation_enqueue_roll_back_atomically(
    db_session,
    monkeypatch,
):
    original_enqueue = worker_management_service.enqueue_worker_invitation_notification

    def fail_enqueue(*_args, **_kwargs):
        original_enqueue(*_args, **_kwargs)
        raise RuntimeError("enqueue failure")

    monkeypatch.setattr(
        worker_management_service,
        "get_settings",
        _invitation_settings,
    )
    monkeypatch.setattr(
        worker_management_service,
        "enqueue_worker_invitation_notification",
        fail_enqueue,
    )
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _add_membership(db_session, admin, department)
    payload = WorkerCreateRequest(
        **_worker_payload(
            department,
            phone_number="+12025550130",
        ),
        whatsapp_notification_consent=True,
    )

    with pytest.raises(RuntimeError, match="enqueue failure"):
        worker_management_service.create_worker(
            db_session,
            admin=admin,
            payload=payload,
        )

    assert (
        db_session.query(Worker).filter_by(phone_number="+12025550130").one_or_none()
        is None
    )
    assert db_session.query(WorkerInvitation).count() == 0
    assert db_session.query(OutboundWhatsAppMessage).count() == 0


def test_department_admin_can_grant_and_revoke_consent_without_changing_worker_tokens(
    worker_management_client,
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_management_service,
        "get_settings",
        _invitation_settings,
    )
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _add_membership(db_session, admin, department)
    worker = _create_worker(db_session, department)
    worker.token_version = 7
    headers = _auth_headers(admin)

    granted = worker_management_client.patch(
        f"/api/admin/workers/{worker.id}",
        json={
            "whatsapp_notification_consent": True,
            "whatsapp_notification_consent_source": "WRITTEN",
        },
        headers=headers,
    )
    grant_timestamp = granted.json()["whatsapp_notification_consent_at"]
    revoked = worker_management_client.patch(
        f"/api/admin/workers/{worker.id}",
        json={"whatsapp_notification_consent": False},
        headers=headers,
    )
    granted_again = worker_management_client.patch(
        f"/api/admin/workers/{worker.id}",
        json={
            "whatsapp_notification_consent": True,
            "whatsapp_notification_consent_source": "VERBAL",
        },
        headers=headers,
    )

    assert (
        granted.status_code == revoked.status_code == granted_again.status_code == 200
    )
    assert granted.json()["whatsapp_notification_consent"] is True
    assert revoked.json()["whatsapp_notification_consent"] is False
    assert revoked.json()["whatsapp_notification_consent_at"] == grant_timestamp
    assert revoked.json()["whatsapp_notification_consent_source"] == "WRITTEN"
    assert revoked.json()["whatsapp_notification_consent_revoked_at"] is not None
    assert granted_again.json()["whatsapp_notification_consent"] is True
    assert granted_again.json()["whatsapp_notification_consent_at"] != grant_timestamp
    assert granted_again.json()["whatsapp_notification_consent_source"] == "VERBAL"
    assert granted_again.json()["whatsapp_notification_consent_revoked_at"] is not None
    db_session.refresh(worker)
    assert worker.token_version == 7
    assert db_session.query(WorkerInvitation).count() == 2
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter(OutboundWhatsAppMessage.worker_invitation_id.is_not(None))
        .count()
        == 2
    )


def test_worker_phone_change_revokes_notification_consent(
    worker_management_client,
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_management_service,
        "get_settings",
        _invitation_settings,
    )
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _add_membership(db_session, admin, department)
    payload = _worker_payload(
        department,
        phone_number="+12025550131",
    )
    payload["whatsapp_notification_consent"] = True
    created = worker_management_client.post(
        "/api/admin/workers",
        json=payload,
        headers=_auth_headers(admin),
    )
    worker_id = created.json()["id"]

    updated = worker_management_client.patch(
        f"/api/admin/workers/{worker_id}",
        json={"phone_number": "+12025550132"},
        headers=_auth_headers(admin),
    )

    assert updated.status_code == 200
    assert updated.json()["phone_number"] == "+12025550132"
    assert updated.json()["whatsapp_notification_consent"] is False
    assert updated.json()["whatsapp_notification_consent_at"] is not None
    assert updated.json()["whatsapp_notification_consent_revoked_at"] is not None

    regranted = worker_management_client.patch(
        f"/api/admin/workers/{worker_id}",
        json={
            "phone_number": "+12025550133",
            "whatsapp_notification_consent": True,
            "whatsapp_notification_consent_source": "WRITTEN",
        },
        headers=_auth_headers(admin),
    )

    assert regranted.status_code == 200
    assert regranted.json()["phone_number"] == "+12025550133"
    assert regranted.json()["whatsapp_notification_consent"] is True
    assert db_session.query(WorkerInvitation).count() == 2
    recipients = {
        message.recipient
        for message in db_session.query(OutboundWhatsAppMessage)
        .filter(OutboundWhatsAppMessage.worker_invitation_id.is_not(None))
        .all()
    }
    assert recipients == {"+12025550131", "+12025550133"}


def test_department_admin_can_manage_workers_in_own_department(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _add_membership(db_session, admin, department)
    headers = _auth_headers(admin)

    created = worker_management_client.post(
        "/api/admin/workers",
        json=_worker_payload(department),
        headers=headers,
    )
    assert created.status_code == 201
    worker_id = created.json()["id"]

    updated = worker_management_client.patch(
        f"/api/admin/workers/{worker_id}",
        json={"name": "Updated by Department Admin"},
        headers=headers,
    )
    deactivated = worker_management_client.patch(
        f"/api/admin/workers/{worker_id}/status",
        json={"is_active": False},
        headers=headers,
    )
    listed = worker_management_client.get(
        "/api/admin/workers",
        headers=headers,
    )

    assert updated.status_code == 200
    assert updated.json()["name"] == "Updated by Department Admin"
    assert deactivated.status_code == 200
    assert listed.status_code == 200
    assert listed.json()["total"] == 1


def test_department_admin_cannot_access_another_departments_workers(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session)
    own_department = _create_department(db_session)
    other_department = _create_department(db_session)
    _add_membership(db_session, admin, own_department)
    own_worker = _create_worker(db_session, own_department)
    other_worker = _create_worker(db_session, other_department)
    headers = _auth_headers(admin)

    listed = worker_management_client.get(
        "/api/admin/workers",
        headers=headers,
    )
    filtered = worker_management_client.get(
        "/api/admin/workers",
        params={"department_id": str(other_department.id)},
        headers=headers,
    )
    own_detail = worker_management_client.get(
        f"/api/admin/workers/{own_worker.id}",
        headers=headers,
    )
    other_detail = worker_management_client.get(
        f"/api/admin/workers/{other_worker.id}",
        headers=headers,
    )
    other_update = worker_management_client.patch(
        f"/api/admin/workers/{other_worker.id}",
        json={
            "name": "Unauthorized",
            "whatsapp_notification_consent": True,
        },
        headers=headers,
    )
    other_status = worker_management_client.patch(
        f"/api/admin/workers/{other_worker.id}/status",
        json={"is_active": False},
        headers=headers,
    )
    other_create = worker_management_client.post(
        "/api/admin/workers",
        json=_worker_payload(other_department),
        headers=headers,
    )

    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == str(own_worker.id)
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 0
    assert own_detail.status_code == 200
    assert other_detail.status_code == 404
    assert other_update.status_code == 404
    assert other_worker.whatsapp_notification_consent is False
    assert other_status.status_code == 404
    assert other_create.status_code == 404


def test_admin_with_multiple_active_memberships_sees_both_departments(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session)
    first_department = _create_department(db_session)
    second_department = _create_department(db_session)
    _add_membership(db_session, admin, first_department)
    _add_membership(db_session, admin, second_department)
    first_worker = _create_worker(db_session, first_department)
    second_worker = _create_worker(db_session, second_department)

    response = worker_management_client.get(
        "/api/admin/workers",
        headers=_auth_headers(admin),
    )

    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert {item["id"] for item in response.json()["items"]} == {
        str(first_worker.id),
        str(second_worker.id),
    }


def test_inactive_membership_and_department_hide_workers(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session)
    inactive_membership_department = _create_department(db_session)
    inactive_department = _create_department(db_session, is_active=False)
    _add_membership(
        db_session,
        admin,
        inactive_membership_department,
        is_active=False,
    )
    _add_membership(db_session, admin, inactive_department)
    membership_worker = _create_worker(
        db_session,
        inactive_membership_department,
    )
    department_worker = _create_worker(db_session, inactive_department)
    headers = _auth_headers(admin)

    listed = worker_management_client.get(
        "/api/admin/workers",
        headers=headers,
    )
    membership_detail = worker_management_client.get(
        f"/api/admin/workers/{membership_worker.id}",
        headers=headers,
    )
    department_detail = worker_management_client.get(
        f"/api/admin/workers/{department_worker.id}",
        headers=headers,
    )
    inactive_membership_create = worker_management_client.post(
        "/api/admin/workers",
        json=_worker_payload(inactive_membership_department),
        headers=headers,
    )
    inactive_department_create = worker_management_client.post(
        "/api/admin/workers",
        json=_worker_payload(inactive_department),
        headers=headers,
    )

    assert listed.status_code == 200
    assert listed.json()["total"] == 0
    assert membership_detail.status_code == 404
    assert department_detail.status_code == 404
    assert inactive_membership_create.status_code == 404
    assert inactive_department_create.status_code == 404


def test_worker_creation_requires_an_existing_active_department(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    inactive_department = _create_department(db_session, is_active=False)
    active_department = _create_department(db_session)
    _add_membership(db_session, admin, active_department)
    _add_membership(db_session, admin, inactive_department)
    headers = _auth_headers(admin)

    missing = worker_management_client.post(
        "/api/admin/workers",
        json={
            "name": "Missing department",
            "phone_number": "+12025550102",
            "department_id": str(uuid4()),
        },
        headers=headers,
    )
    inactive = worker_management_client.post(
        "/api/admin/workers",
        json=_worker_payload(inactive_department),
        headers=headers,
    )

    assert missing.status_code == 404
    assert inactive.status_code == 404


def test_department_admin_cannot_reassign_worker_to_missing_or_inactive_department(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    inactive_department = _create_department(db_session, is_active=False)
    _add_membership(db_session, admin, department)
    _add_membership(db_session, admin, inactive_department)
    worker = _create_worker(db_session, department)
    headers = _auth_headers(admin)

    missing = worker_management_client.patch(
        f"/api/admin/workers/{worker.id}",
        json={"department_id": str(uuid4())},
        headers=headers,
    )
    inactive = worker_management_client.patch(
        f"/api/admin/workers/{worker.id}",
        json={"department_id": str(inactive_department.id)},
        headers=headers,
    )

    assert missing.status_code == 403
    assert inactive.status_code == 403
    assert db_session.get(Worker, worker.id).department_id == department.id


def test_duplicate_normalized_phone_number_returns_conflict(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _add_membership(db_session, admin, department)
    headers = _auth_headers(admin)

    first = worker_management_client.post(
        "/api/admin/workers",
        json=_worker_payload(
            department,
            phone_number="+1 (202) 555-0100",
        ),
        headers=headers,
    )
    duplicate = worker_management_client.post(
        "/api/admin/workers",
        json=_worker_payload(
            department,
            phone_number="12025550100",
        ),
        headers=headers,
    )

    assert first.status_code == 201
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == (
        "A worker with this phone number already exists"
    )


def test_worker_update_rejects_duplicate_normalized_phone_number(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _add_membership(db_session, admin, department)
    _create_worker(
        db_session,
        department,
        phone_number="+12025550100",
    )
    worker_to_update = _create_worker(
        db_session,
        department,
        phone_number="+12025550101",
    )

    response = worker_management_client.patch(
        f"/api/admin/workers/{worker_to_update.id}",
        json={"phone_number": "+1 (202) 555-0100"},
        headers=_auth_headers(admin),
    )

    assert response.status_code == 409
    assert db_session.get(Worker, worker_to_update.id).phone_number == ("+12025550101")


def test_invalid_worker_id_and_missing_worker_responses(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _add_membership(db_session, admin, department)
    headers = _auth_headers(admin)

    invalid_id = worker_management_client.get(
        "/api/admin/workers/not-a-uuid",
        headers=headers,
    )
    missing_id = uuid4()
    missing_detail = worker_management_client.get(
        f"/api/admin/workers/{missing_id}",
        headers=headers,
    )
    missing_update = worker_management_client.patch(
        f"/api/admin/workers/{missing_id}",
        json={"name": "Missing"},
        headers=headers,
    )
    missing_status = worker_management_client.patch(
        f"/api/admin/workers/{missing_id}/status",
        json={"is_active": False},
        headers=headers,
    )

    assert invalid_id.status_code == 422
    assert missing_detail.status_code == 404
    assert missing_update.status_code == 404
    assert missing_status.status_code == 404


def test_department_admin_cannot_reassign_worker(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session)
    first_department = _create_department(db_session)
    second_department = _create_department(db_session)
    _add_membership(db_session, admin, first_department)
    _add_membership(db_session, admin, second_department)
    worker = _create_worker(db_session, first_department)

    response = worker_management_client.patch(
        f"/api/admin/workers/{worker.id}",
        json={"department_id": str(second_department.id)},
        headers=_auth_headers(admin),
    )

    assert response.status_code == 403
    assert db_session.get(Worker, worker.id).department_id == first_department.id


def test_worker_list_pagination_filters_and_search(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    first_department = _create_department(db_session)
    second_department = _create_department(db_session)
    _add_membership(db_session, admin, first_department)
    _add_membership(db_session, admin, second_department)
    alpha = _create_worker(
        db_session,
        first_department,
        name="Alpha Field Worker",
        phone_number="+12025550100",
    )
    beta = _create_worker(
        db_session,
        first_department,
        name="Beta Field Worker",
        phone_number="+12025550101",
        is_active=False,
    )
    _create_worker(
        db_session,
        first_department,
        name="Gamma Field Worker",
        phone_number="+12025550102",
    )
    other = _create_worker(
        db_session,
        second_department,
        name="Other Department Worker",
        phone_number="+12025550103",
    )
    headers = _auth_headers(admin)

    first_page = worker_management_client.get(
        "/api/admin/workers",
        params={"page_size": 2},
        headers=headers,
    )
    second_page = worker_management_client.get(
        "/api/admin/workers",
        params={"page": 2, "page_size": 2},
        headers=headers,
    )
    by_department = worker_management_client.get(
        "/api/admin/workers",
        params={"department_id": str(first_department.id)},
        headers=headers,
    )
    inactive = worker_management_client.get(
        "/api/admin/workers",
        params={"is_active": "false"},
        headers=headers,
    )
    by_name = worker_management_client.get(
        "/api/admin/workers",
        params={"search": "Alpha Field"},
        headers=headers,
    )
    by_phone = worker_management_client.get(
        "/api/admin/workers",
        params={"search": "+1 (202) 555-0100"},
        headers=headers,
    )

    assert first_page.status_code == second_page.status_code == 200
    assert first_page.json()["total"] == 4
    assert first_page.json()["page"] == 1
    assert first_page.json()["page_size"] == 2
    assert len(first_page.json()["items"]) == 2
    assert second_page.json()["page"] == 2
    assert len(second_page.json()["items"]) == 2
    assert by_department.json()["total"] == 3
    assert inactive.json()["total"] == 1
    assert inactive.json()["items"][0]["id"] == str(beta.id)
    assert by_name.json()["total"] == 1
    assert by_name.json()["items"][0]["id"] == str(alpha.id)
    assert by_phone.json()["total"] == 1
    assert by_phone.json()["items"][0]["id"] == str(alpha.id)
    assert other.department_id == second_department.id


@pytest.mark.parametrize(
    "payload",
    [
        {"phone_number": "+12025550100", "department_id": str(uuid4())},
        {"name": "Worker", "department_id": str(uuid4())},
        {"name": "Worker", "phone_number": "+12025550100"},
        {
            "name": "   ",
            "phone_number": "+12025550100",
            "department_id": str(uuid4()),
        },
        {
            "name": "Worker",
            "phone_number": "123",
            "department_id": str(uuid4()),
        },
        {
            "name": "W" * 256,
            "phone_number": "+12025550100",
            "department_id": str(uuid4()),
        },
        {
            "name": "Worker",
            "phone_number": "+12025550100",
            "department_id": str(uuid4()),
            "email": "not-an-email",
        },
    ],
)
def test_invalid_worker_create_payload_returns_validation_error(
    worker_management_client,
    db_session,
    payload,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _add_membership(db_session, admin, department)

    response = worker_management_client.post(
        "/api/admin/workers",
        json=payload,
        headers=_auth_headers(admin),
    )

    assert response.status_code == 422


def test_invalid_worker_update_payload_returns_validation_error(
    worker_management_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _add_membership(db_session, admin, department)
    worker = _create_worker(db_session, department)

    empty_update = worker_management_client.patch(
        f"/api/admin/workers/{worker.id}",
        json={},
        headers=_auth_headers(admin),
    )
    null_name = worker_management_client.patch(
        f"/api/admin/workers/{worker.id}",
        json={"name": None},
        headers=_auth_headers(admin),
    )

    assert empty_update.status_code == 422
    assert null_name.status_code == 422
