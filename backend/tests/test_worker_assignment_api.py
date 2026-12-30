from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import jwt as jwt_module
from app.core.jwt import create_access_token
from app.db.session import get_db
from app.main import app
from app.models.admin import Admin, AdminRole
from app.models.complaint import (
    Complaint,
    ComplaintStatus,
    ConversationState,
)
from app.models.complaint_category import ComplaintCategory
from app.models.department import Department
from app.models.department_category import DepartmentCategory
from app.models.department_membership import DepartmentMembership
from app.models.email_outbox_message import EmailOutboxMessage
from app.models.user import User
from app.models.worker import Worker
from app.models.worker_assignment import (
    WorkerAssignment,
    WorkerAssignmentStatus,
)
from app.models.worker_assignment_attachment import WorkerAssignmentAttachment
from app.models.worker_assignment_action_event import (
    WorkerAssignmentActionEvent,
)
from app.services import worker_assignment_service
from app.services.supabase_storage_service import (
    SupabaseDownloadResult,
    SupabaseStorageHTTPError,
)
from app.services.worker_assignment_service import assign_worker_to_complaint


@pytest.fixture
def worker_assignment_client(db_session, monkeypatch):
    settings = SimpleNamespace(
        jwt_secret_key="test-worker-assignment-secret-value-32-bytes",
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


def _create_admin(
    db_session,
    *,
    role=AdminRole.ADMIN,
):
    admin = Admin(
        name=f"Worker Assignment Admin {uuid4()}",
        email=f"{uuid4()}@example.com",
        password_hash="worker-assignment-test-password-hash",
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
        name=f"Worker Assignment Department {uuid4()}",
        is_active=is_active,
    )
    db_session.add(department)
    db_session.flush()
    return department


def _create_category(db_session):
    category = ComplaintCategory(
        name=f"Worker Assignment Category {uuid4()}",
        slug=f"worker-assignment-{uuid4()}",
    )
    db_session.add(category)
    db_session.flush()
    return category


def _create_classified_complaint(
    db_session,
    department,
    *,
    category=None,
    complaint_status=ComplaintStatus.SUBMITTED,
):
    category = category or _create_category(db_session)
    mapping = DepartmentCategory(
        department_id=department.id,
        category_id=category.id,
    )
    db_session.add(mapping)
    user = User(whatsapp_number=f"91{uuid4().int % 10**12:012d}")
    db_session.add(user)
    db_session.flush()
    complaint = Complaint(
        user_id=user.id,
        complaint_number=f"CMP-WORKER-{uuid4().hex[:12]}",
        department_id=department.id,
        category_id=category.id,
        status=complaint_status,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()
    return complaint


def _create_unclassified_complaint(db_session):
    user = User(whatsapp_number=f"91{uuid4().int % 10**12:012d}")
    db_session.add(user)
    db_session.flush()
    complaint = Complaint(
        user_id=user.id,
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()
    return complaint


def _create_worker(db_session, department, *, is_active=True, email=None):
    worker = Worker(
        name=f"Assignment Worker {uuid4()}",
        phone_number=f"+1{uuid4().int % 10**14:014d}",
        email=email,
        department_id=department.id,
        is_active=is_active,
    )
    db_session.add(worker)
    db_session.flush()
    return worker


def _create_membership(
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


def _assignment_path(complaint_id):
    return f"/api/admin/complaints/{complaint_id}/worker-assignments"


def _rework_path(complaint_id, assignment_id):
    return f"{_assignment_path(complaint_id)}/{assignment_id}/request-rework"


def _attachment_collection_path(complaint_id, assignment_id):
    return (
        f"{_assignment_path(complaint_id)}/{assignment_id}/attachments"
    )


def _attachment_download_path(complaint_id, assignment_id, attachment_id):
    return (
        f"{_attachment_collection_path(complaint_id, assignment_id)}/"
        f"{attachment_id}/download"
    )


def _create_assignment_attachment(
    db_session,
    admin,
    department,
    *,
    filename="worker-report.pdf",
    mime_type="application/pdf",
):
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(db_session, department)
    assignment = WorkerAssignment(
        complaint_id=complaint.id,
        worker_id=worker.id,
        department_id=department.id,
        assigned_by_admin_id=admin.id,
        status=WorkerAssignmentStatus.ACCEPTED,
    )
    db_session.add(assignment)
    db_session.flush()
    attachment = WorkerAssignmentAttachment(
        assignment_id=assignment.id,
        storage_key=f"worker/{assignment.id}/{uuid4().hex}.pdf",
        original_filename=filename,
        mime_type=mime_type,
        file_size_bytes=128,
        uploader_worker_id=worker.id,
    )
    db_session.add(attachment)
    db_session.flush()
    return complaint, assignment, attachment


def _assign(client, admin, complaint_id, worker_id):
    return client.post(
        _assignment_path(complaint_id),
        json={"worker_id": str(worker_id)},
        headers=_auth_headers(admin),
    )


def _classify(client, admin, complaint, department_id, category_id):
    return client.patch(
        f"/api/admin/complaints/{complaint.id}/classification",
        json={
            "department_id": str(department_id),
            "category_id": str(category_id),
        },
        headers=_auth_headers(admin),
    )


def test_worker_assignment_endpoints_require_authentication(
    worker_assignment_client,
):
    complaint_history = worker_assignment_client.get(
        _assignment_path(uuid4())
    )
    department_list = worker_assignment_client.get(
        "/api/admin/worker-assignments"
    )
    attachment_list = worker_assignment_client.get(
        _attachment_collection_path(uuid4(), uuid4())
    )
    attachment_download = worker_assignment_client.get(
        _attachment_download_path(uuid4(), uuid4(), uuid4())
    )

    assert complaint_history.status_code == 401
    assert department_list.status_code == 401
    assert attachment_list.status_code == 401
    assert attachment_download.status_code == 401


def test_department_admin_can_list_and_download_worker_attachments(
    worker_assignment_client,
    db_session,
    monkeypatch,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint, assignment, attachment = _create_assignment_attachment(
        db_session,
        admin,
        department,
        filename="résumé final.pdf",
    )
    downloaded_keys = []
    content = b"%PDF-1.7 test payload"

    async def download(storage_key):
        downloaded_keys.append(storage_key)
        return SupabaseDownloadResult(
            content=content,
            size_bytes=len(content),
        )

    monkeypatch.setattr(
        worker_assignment_service,
        "get_supabase_storage_service",
        lambda: SimpleNamespace(download=download),
    )
    headers = _auth_headers(admin)

    listed = worker_assignment_client.get(
        _attachment_collection_path(complaint.id, assignment.id),
        headers=headers,
    )
    downloaded = worker_assignment_client.get(
        _attachment_download_path(
            complaint.id,
            assignment.id,
            attachment.id,
        ),
        headers=headers,
    )

    assert listed.status_code == 200
    assert listed.json() == [
        {
            "id": str(attachment.id),
            "assignment_id": str(assignment.id),
            "original_filename": "résumé final.pdf",
            "mime_type": "application/pdf",
            "file_size_bytes": 128,
            "uploader_worker_id": str(attachment.uploader_worker_id),
            "action_event_id": None,
            "created_at": attachment.created_at.isoformat(),
        }
    ]
    assert "storage_key" not in listed.text
    assert downloaded.status_code == 200
    assert downloaded.content == content
    assert downloaded.headers["content-type"] == "application/pdf"
    disposition = downloaded.headers["content-disposition"]
    assert "\r" not in disposition and "\n" not in disposition
    assert 'filename="r_sum__final.pdf"' in disposition
    assert "filename*=UTF-8''r%C3%A9sum%C3%A9%20final.pdf" in disposition
    assert downloaded_keys == [attachment.storage_key]


def test_assignment_history_groups_attachment_by_action_event(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint, assignment, legacy_attachment = _create_assignment_attachment(
        db_session,
        admin,
        department,
    )
    completion_event = WorkerAssignmentActionEvent(
        assignment_id=assignment.id,
        worker_id=assignment.worker_id,
        action_type=WorkerAssignmentStatus.WORK_COMPLETED,
        comments="Repaired the streetlight.",
    )
    issue_event = WorkerAssignmentActionEvent(
        assignment_id=assignment.id,
        worker_id=assignment.worker_id,
        action_type=WorkerAssignmentStatus.ISSUE_REPORTED,
        comments="Replacement part is required.",
    )
    db_session.add_all([completion_event, issue_event])
    db_session.flush()

    completion_attachment = WorkerAssignmentAttachment(
        assignment_id=assignment.id,
        action_event_id=completion_event.id,
        storage_key=f"worker/{assignment.id}/{completion_event.id}/completion.jpg",
        original_filename="completion.jpg",
        mime_type="image/jpeg",
        file_size_bytes=128,
        uploader_worker_id=assignment.worker_id,
    )
    issue_attachment = WorkerAssignmentAttachment(
        assignment_id=assignment.id,
        action_event_id=issue_event.id,
        storage_key=f"worker/{assignment.id}/{issue_event.id}/issue.pdf",
        original_filename="issue.pdf",
        mime_type="application/pdf",
        file_size_bytes=256,
        uploader_worker_id=assignment.worker_id,
    )
    db_session.add_all([completion_attachment, issue_attachment])
    db_session.commit()

    response = worker_assignment_client.get(
        _assignment_path(complaint.id),
        headers=_auth_headers(admin),
    )

    assert response.status_code == 200
    item = next(
        assignment_item
        for assignment_item in response.json()["items"]
        if assignment_item["id"] == str(assignment.id)
    )
    events = {
        event["action_type"]: event
        for event in item["action_events"]
    }
    assert events["WORK_COMPLETED"]["comments"] == "Repaired the streetlight."
    assert [
        attachment["original_filename"]
        for attachment in events["WORK_COMPLETED"]["attachments"]
    ] == ["completion.jpg"]
    assert events["ISSUE_REPORTED"]["comments"] == (
        "Replacement part is required."
    )
    assert [
        attachment["original_filename"]
        for attachment in events["ISSUE_REPORTED"]["attachments"]
    ] == ["issue.pdf"]
    assert legacy_attachment.action_event_id is None


def test_department_admin_cannot_access_another_departments_attachments(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session)
    own_department = _create_department(db_session)
    _create_membership(db_session, admin, own_department)
    other_department = _create_department(db_session)
    assignment_owner = _create_admin(db_session)
    own_complaint, own_assignment, _ = _create_assignment_attachment(
        db_session,
        admin,
        own_department,
    )
    complaint, assignment, attachment = _create_assignment_attachment(
        db_session,
        assignment_owner,
        other_department,
    )
    headers = _auth_headers(admin)

    inaccessible_list = worker_assignment_client.get(
        _attachment_collection_path(complaint.id, assignment.id),
        headers=headers,
    )
    inaccessible_download = worker_assignment_client.get(
        _attachment_download_path(
            complaint.id,
            assignment.id,
            attachment.id,
        ),
        headers=headers,
    )
    missing_assignment = worker_assignment_client.get(
        _attachment_collection_path(own_complaint.id, uuid4()),
        headers=headers,
    )
    missing_attachment = worker_assignment_client.get(
        _attachment_download_path(
            own_complaint.id,
            own_assignment.id,
            uuid4(),
        ),
        headers=headers,
    )

    assert inaccessible_list.status_code == 404
    assert inaccessible_list.json() == missing_assignment.json()
    assert inaccessible_download.status_code == 404
    assert inaccessible_download.json() == missing_attachment.json()


def test_superadmin_can_access_worker_attachments_across_departments(
    worker_assignment_client,
    db_session,
    monkeypatch,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    complaint, assignment, attachment = _create_assignment_attachment(
        db_session,
        superadmin,
        department,
    )
    content = b"worker attachment bytes"

    async def download(storage_key):
        assert storage_key == attachment.storage_key
        return SupabaseDownloadResult(
            content=content,
            size_bytes=len(content),
        )

    monkeypatch.setattr(
        worker_assignment_service,
        "get_supabase_storage_service",
        lambda: SimpleNamespace(download=download),
    )
    headers = _auth_headers(superadmin)

    listed = worker_assignment_client.get(
        _attachment_collection_path(complaint.id, assignment.id),
        headers=headers,
    )
    downloaded = worker_assignment_client.get(
        _attachment_download_path(
            complaint.id,
            assignment.id,
            attachment.id,
        ),
        headers=headers,
    )

    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [str(attachment.id)]
    assert downloaded.status_code == 200
    assert downloaded.content == content


def test_worker_attachment_download_storage_failure_returns_bad_gateway(
    worker_assignment_client,
    db_session,
    monkeypatch,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint, assignment, attachment = _create_assignment_attachment(
        db_session,
        admin,
        department,
    )

    async def fail_download(storage_key):
        assert storage_key == attachment.storage_key
        raise SupabaseStorageHTTPError(503)

    monkeypatch.setattr(
        worker_assignment_service,
        "get_supabase_storage_service",
        lambda: SimpleNamespace(download=fail_download),
    )
    response = worker_assignment_client.get(
        _attachment_download_path(
            complaint.id,
            assignment.id,
            attachment.id,
        ),
        headers=_auth_headers(admin),
    )

    assert response.status_code == 502
    assert response.json()["detail"] == "Attachment storage is unavailable"


def test_superadmin_can_read_assignment_history_but_not_assignment_list(
    worker_assignment_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    complaint = _create_classified_complaint(db_session, department)
    headers = _auth_headers(superadmin)

    complaint_history = worker_assignment_client.get(
        _assignment_path(complaint.id),
        headers=headers,
    )
    assignment_list = worker_assignment_client.get(
        "/api/admin/worker-assignments",
        headers=headers,
    )

    assert complaint_history.status_code == 200
    assert complaint_history.json() == {"items": [], "total": 0}
    assert assignment_list.status_code == 403


def test_new_assignment_email_notification_and_duplicate_request(
    worker_assignment_client,
    db_session,
    monkeypatch,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(
        db_session,
        department,
        email="  Worker.Email@Example.COM  ",
    )
    worker.email = "worker.email@example.com"

    monkeypatch.setattr(
        worker_assignment_service,
        "get_settings",
        lambda: SimpleNamespace(
            worker_portal_entry_url="https://portal.example.test/worker/login"
        ),
    )
    calls = []
    real_enqueue_email = worker_assignment_service.enqueue_email

    def tracking_enqueue(db, **kwargs):
        calls.append(kwargs)
        return real_enqueue_email(db, **kwargs)

    monkeypatch.setattr(
        worker_assignment_service,
        "enqueue_email",
        tracking_enqueue,
    )

    initial = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )
    repeated = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )

    assert initial.status_code == 201
    assert repeated.status_code == 200
    assert len(calls) == 1
    assignment_id = initial.json()["id"]
    assert calls[0]["recipient"] == "worker.email@example.com"
    assert calls[0]["subject"] == (
        f"Complaint assigned: {complaint.complaint_number}"
    )
    assert calls[0]["idempotency_key"] == (
        f"worker_assignment_created:{assignment_id}"
    )
    assert complaint.complaint_number in calls[0]["body"]
    assert (
        f"https://portal.example.test/worker/assignments/{assignment_id}"
        in calls[0]["body"]
    )

    db_session.expire_all()
    outbox_rows = db_session.scalars(
        select(EmailOutboxMessage).where(
            EmailOutboxMessage.idempotency_key == calls[0]["idempotency_key"]
        )
    ).all()
    assert len(outbox_rows) == 1
    assert outbox_rows[0].recipient == "worker.email@example.com"


def test_assignment_without_email_succeeds_without_enqueue(
    worker_assignment_client,
    db_session,
    monkeypatch,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(db_session, department)

    def unexpected_enqueue(*args, **kwargs):
        raise AssertionError("Email enqueue must be skipped without Worker email")

    monkeypatch.setattr(
        worker_assignment_service,
        "enqueue_email",
        unexpected_enqueue,
    )

    response = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )

    assert response.status_code == 201
    assert db_session.scalar(
        select(func.count(WorkerAssignment.id)).where(
            WorkerAssignment.complaint_id == complaint.id
        )
    ) == 1
    assert db_session.scalar(
        select(func.count(EmailOutboxMessage.id))
    ) == 0


def test_assignment_email_enqueue_failure_rolls_back_assignment(
    db_session,
    monkeypatch,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(
        db_session,
        department,
        email="worker@example.com",
    )
    monkeypatch.setattr(
        worker_assignment_service,
        "get_settings",
        lambda: SimpleNamespace(
            worker_portal_entry_url="https://portal.example.test/worker/login"
        ),
    )

    def failing_enqueue(*args, **kwargs):
        raise RuntimeError("Email outbox unavailable")

    monkeypatch.setattr(
        worker_assignment_service,
        "enqueue_email",
        failing_enqueue,
    )

    with pytest.raises(RuntimeError, match="Email outbox unavailable"):
        assign_worker_to_complaint(
            db_session,
            complaint_id=complaint.id,
            worker_id=worker.id,
            admin=admin,
        )

    assert db_session.scalar(
        select(func.count(WorkerAssignment.id)).where(
            WorkerAssignment.complaint_id == complaint.id
        )
    ) == 0
    assert db_session.scalar(
        select(func.count(EmailOutboxMessage.id))
    ) == 0


def test_initial_assignment_reassignment_idempotency_and_history(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(db_session, department)
    first_worker = _create_worker(db_session, department)
    second_worker = _create_worker(db_session, department)

    initial = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        first_worker.id,
    )
    assert initial.status_code == 201
    first_assignment = initial.json()
    assert first_assignment["worker_id"] == str(first_worker.id)
    assert first_assignment["worker_name"] == first_worker.name
    assert first_assignment["worker_phone_number"] == first_worker.phone_number
    assert first_assignment["department_id"] == str(department.id)
    assert first_assignment["department_name"] == department.name
    assert first_assignment["assigned_by_admin_id"] == str(admin.id)
    assert first_assignment["assigned_by_admin_name"] == admin.name
    assert first_assignment["status"] == WorkerAssignmentStatus.ASSIGNED.value
    assert first_assignment["is_current"] is True
    assert first_assignment["assigned_at"] is not None
    assert first_assignment["created_at"] is not None
    assert first_assignment["updated_at"] is not None

    repeated = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        first_worker.id,
    )
    assert repeated.status_code == 200
    assert repeated.json()["id"] == first_assignment["id"]
    assert db_session.scalar(
        select(func.count(WorkerAssignment.id)).where(
            WorkerAssignment.complaint_id == complaint.id
        )
    ) == 1

    first_record = db_session.get(
        WorkerAssignment,
        first_assignment["id"],
    )
    original_assigned_at = datetime(2026, 12, 20, 12, tzinfo=UTC)
    original_accepted_at = datetime(2026, 12, 21, 12, tzinfo=UTC)
    original_started_at = datetime(2026, 12, 21, 13, tzinfo=UTC)
    first_record.status = WorkerAssignmentStatus.IN_PROGRESS
    first_record.assigned_at = original_assigned_at
    first_record.accepted_at = original_accepted_at
    first_record.started_at = original_started_at
    db_session.commit()

    reassigned = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        second_worker.id,
    )
    assert reassigned.status_code == 201
    assert reassigned.json()["worker_id"] == str(second_worker.id)
    assert reassigned.json()["is_current"] is True

    history = worker_assignment_client.get(
        _assignment_path(complaint.id),
        headers=_auth_headers(admin),
    )
    assert history.status_code == 200
    assert history.json()["total"] == 2
    current, old = history.json()["items"]
    assert old["id"] == first_assignment["id"]
    assert old["worker_id"] == str(first_worker.id)
    assert old["status"] == WorkerAssignmentStatus.IN_PROGRESS.value
    assert old["is_current"] is False
    assert datetime.fromisoformat(old["assigned_at"]) == original_assigned_at
    assert datetime.fromisoformat(old["accepted_at"]) == original_accepted_at
    assert datetime.fromisoformat(old["started_at"]) == original_started_at
    assert current["worker_id"] == str(second_worker.id)
    assert current["is_current"] is True


def test_reclassification_deactivates_assignment_and_preserves_department_snapshot(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    old_department = _create_department(db_session)
    new_department = _create_department(db_session)
    _create_membership(db_session, admin, old_department)
    _create_membership(db_session, admin, new_department)
    complaint = _create_classified_complaint(db_session, old_department)
    worker = _create_worker(db_session, old_department)
    response = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )
    assert response.status_code == 201

    assignment = db_session.get(WorkerAssignment, response.json()["id"])
    assigned_at = datetime(2026, 12, 20, 12, tzinfo=UTC)
    accepted_at = datetime(2026, 12, 21, 12, tzinfo=UTC)
    started_at = datetime(2026, 12, 21, 13, tzinfo=UTC)
    assignment.status = WorkerAssignmentStatus.IN_PROGRESS
    assignment.assigned_at = assigned_at
    assignment.accepted_at = accepted_at
    assignment.started_at = started_at
    db_session.commit()

    new_category = _create_category(db_session)
    db_session.add(
        DepartmentCategory(
            department_id=new_department.id,
            category_id=new_category.id,
        )
    )
    db_session.flush()
    reclassified = _classify(
        worker_assignment_client,
        superadmin,
        complaint,
        new_department.id,
        new_category.id,
    )

    assert reclassified.status_code == 200
    db_session.refresh(assignment)
    assert assignment.is_current is False
    assert assignment.status is WorkerAssignmentStatus.IN_PROGRESS
    assert assignment.assigned_at == assigned_at
    assert assignment.accepted_at == accepted_at
    assert assignment.started_at == started_at
    assert assignment.department_id == old_department.id

    history = worker_assignment_client.get(
        _assignment_path(complaint.id),
        headers=_auth_headers(admin),
    )
    old_department_list = worker_assignment_client.get(
        "/api/admin/worker-assignments",
        params={"department_id": str(old_department.id)},
        headers=_auth_headers(admin),
    )
    assert history.status_code == old_department_list.status_code == 200
    assert history.json()["items"][0]["department_id"] == str(
        old_department.id
    )
    assert history.json()["items"][0]["department_name"] == old_department.name
    assert old_department_list.json()["total"] == 1


def test_reclassification_with_same_department_keeps_assignment_current(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(db_session, department)
    assignment_response = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )
    new_category = _create_category(db_session)
    db_session.add(
        DepartmentCategory(
            department_id=department.id,
            category_id=new_category.id,
        )
    )
    db_session.flush()

    reclassified = _classify(
        worker_assignment_client,
        superadmin,
        complaint,
        department.id,
        new_category.id,
    )

    assert assignment_response.status_code == 201
    assert reclassified.status_code == 200
    assignment = db_session.get(
        WorkerAssignment,
        assignment_response.json()["id"],
    )
    assert assignment.is_current is True


def test_worker_with_current_assignment_cannot_move_or_deactivate(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    target_department = _create_department(db_session)
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(db_session, department)
    assigned = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )
    headers = _auth_headers(admin)

    moved = worker_assignment_client.patch(
        f"/api/admin/workers/{worker.id}",
        json={"department_id": str(target_department.id)},
        headers=headers,
    )
    deactivated = worker_assignment_client.patch(
        f"/api/admin/workers/{worker.id}/status",
        json={"is_active": False},
        headers=headers,
    )

    assert assigned.status_code == 201
    assert moved.status_code == 403
    assert deactivated.status_code == 409
    assert "current assignments" in deactivated.json()["detail"]
    db_session.refresh(worker)
    assert worker.department_id == department.id
    assert worker.is_active is True


def test_worker_with_only_historical_assignments_can_move_and_deactivate(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    target_department = _create_department(db_session)
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(db_session, department)
    assignment = WorkerAssignment(
        complaint_id=complaint.id,
        worker_id=worker.id,
        department_id=department.id,
        assigned_by_admin_id=admin.id,
        status=WorkerAssignmentStatus.WORK_COMPLETED,
        is_current=False,
    )
    db_session.add(assignment)
    db_session.flush()
    headers = _auth_headers(admin)

    moved = worker_assignment_client.patch(
        f"/api/admin/workers/{worker.id}",
        json={"department_id": str(target_department.id)},
        headers=headers,
    )
    deactivated = worker_assignment_client.patch(
        f"/api/admin/workers/{worker.id}/status",
        json={"is_active": False},
        headers=headers,
    )

    assert moved.status_code == 403
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    db_session.refresh(assignment)
    assert assignment.is_current is False
    assert assignment.status is WorkerAssignmentStatus.WORK_COMPLETED
    assert assignment.department_id == department.id


def test_department_admin_can_assign_in_an_active_member_department(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(db_session, department)

    response = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )

    assert response.status_code == 201
    assert response.json()["worker_id"] == str(worker.id)


def test_under_review_complaint_can_be_assigned(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(
        db_session,
        department,
        complaint_status=ComplaintStatus.UNDER_REVIEW,
    )
    worker = _create_worker(db_session, department)

    response = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )

    assert response.status_code == 201
    assert response.json()["status"] == WorkerAssignmentStatus.ASSIGNED.value


def test_superadmin_cannot_assign_worker(
    worker_assignment_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(db_session, department)

    response = _assign(
        worker_assignment_client,
        superadmin,
        complaint.id,
        worker.id,
    )

    assert response.status_code == 403


def test_department_admin_cannot_assign_or_read_another_department(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session)
    own_department = _create_department(db_session)
    other_department = _create_department(db_session)
    _create_membership(db_session, admin, own_department)
    other_complaint = _create_classified_complaint(db_session, other_department)
    other_worker = _create_worker(db_session, other_department)
    headers = _auth_headers(admin)

    assignment = _assign(
        worker_assignment_client,
        admin,
        other_complaint.id,
        other_worker.id,
    )
    history = worker_assignment_client.get(
        _assignment_path(other_complaint.id),
        headers=headers,
    )
    explicit_department_filter = worker_assignment_client.get(
        "/api/admin/worker-assignments",
        params={"department_id": str(other_department.id)},
        headers=headers,
    )

    assert assignment.status_code == 404
    assert history.status_code == 404
    assert explicit_department_filter.status_code == 404


@pytest.mark.parametrize(
    "restriction",
    ["inactive_membership", "inactive_department"],
)
def test_inactive_department_access_is_denied(
    worker_assignment_client,
    db_session,
    restriction,
):
    admin = _create_admin(db_session)
    department = _create_department(
        db_session,
        is_active=restriction != "inactive_department",
    )
    _create_membership(
        db_session,
        admin,
        department,
        is_active=restriction != "inactive_membership",
    )
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(db_session, department)

    assignment = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )
    history = worker_assignment_client.get(
        _assignment_path(complaint.id),
        headers=_auth_headers(admin),
    )

    assert assignment.status_code == 404
    assert history.status_code == 404


def test_assignment_rejects_inactive_worker_and_wrong_department_worker(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    other_department = _create_department(db_session)
    complaint = _create_classified_complaint(db_session, department)
    inactive_worker = _create_worker(
        db_session,
        department,
        is_active=False,
    )
    other_worker = _create_worker(db_session, other_department)

    inactive = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        inactive_worker.id,
    )
    wrong_department = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        other_worker.id,
    )

    assert inactive.status_code == 409
    assert wrong_department.status_code == 422


def test_assignment_rejects_unclassified_complaint(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    worker = _create_worker(db_session, department)
    complaint = _create_unclassified_complaint(db_session)

    response = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )

    # Unclassified complaints have no department, so they are outside Department Admin scope.
    assert response.status_code == 404


@pytest.mark.parametrize(
    "complaint_status",
    [ComplaintStatus.RESOLVED, ComplaintStatus.REJECTED],
)
def test_assignment_rejects_resolved_and_rejected_complaints(
    worker_assignment_client,
    db_session,
    complaint_status,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(
        db_session,
        department,
        complaint_status=complaint_status,
    )
    worker = _create_worker(db_session, department)

    response = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )

    assert response.status_code == 409


def test_worker_assignment_history_returns_404_for_missing_complaint(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)

    response = worker_assignment_client.get(
        _assignment_path(uuid4()),
        headers=_auth_headers(admin),
    )

    assert response.status_code == 404


def test_admin_can_review_worker_issue_and_request_rework(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(
        db_session,
        department,
        email="issue-worker@example.com",
    )
    assigned = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )
    assignment = db_session.get(WorkerAssignment, assigned.json()["id"])
    reported_at = datetime(2026, 12, 22, 12, tzinfo=UTC)
    assignment.status = WorkerAssignmentStatus.ISSUE_REPORTED
    assignment.issue_reported_at = reported_at
    assignment.issue_description = "A replacement part is needed."
    db_session.commit()

    history = worker_assignment_client.get(
        _assignment_path(complaint.id),
        headers=_auth_headers(admin),
    )
    rework = worker_assignment_client.patch(
        _rework_path(complaint.id, assignment.id),
        json={"rework_reason": "Replace the damaged replacement part."},
        headers=_auth_headers(admin),
    )

    assert history.status_code == 200
    history_item = history.json()["items"][0]
    assert history_item["issue_description"] == "A replacement part is needed."
    assert datetime.fromisoformat(history_item["issue_reported_at"]) == reported_at
    assert rework.status_code == 200
    assert rework.json()["status"] == WorkerAssignmentStatus.NEEDS_REWORK.value
    assert rework.json()["issue_description"] == "A replacement part is needed."
    assert rework.json()["rework_reason"] == "Replace the damaged replacement part."
    assert rework.json()["rework_requested_at"] is not None
    repeated_rework = worker_assignment_client.patch(
        _rework_path(complaint.id, assignment.id),
        json={"rework_reason": "Repeat the rework"},
        headers=_auth_headers(admin),
    )
    db_session.refresh(complaint)
    assert complaint.status is ComplaintStatus.SUBMITTED
    assert repeated_rework.status_code == 409


def test_superadmin_cannot_request_worker_rework(
    worker_assignment_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(db_session, department)

    assigned = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )
    assert assigned.status_code == 201
    assignment = db_session.get(
        WorkerAssignment,
        assigned.json()["id"],
    )
    assignment.status = WorkerAssignmentStatus.ISSUE_REPORTED
    assignment.issue_description = "Needs rework"
    db_session.commit()

    rework = worker_assignment_client.patch(
        _rework_path(complaint.id, assignment.id),
        json={"rework_reason": "Needs rework"},
        headers=_auth_headers(superadmin),
    )

    assert rework.status_code == 403


def test_department_admin_cannot_request_rework_outside_department(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session)
    visible_department = _create_department(db_session)
    target_department = _create_department(db_session)
    _create_membership(db_session, admin, visible_department)
    complaint = _create_classified_complaint(db_session, target_department)
    worker = _create_worker(db_session, target_department)
    assignment = WorkerAssignment(
        complaint_id=complaint.id,
        worker_id=worker.id,
        department_id=target_department.id,
        assigned_by_admin_id=admin.id,
        status=WorkerAssignmentStatus.ISSUE_REPORTED,
        is_current=True,
        issue_description="A replacement part is needed.",
    )
    db_session.add(assignment)
    db_session.commit()

    response = worker_assignment_client.patch(
        _rework_path(complaint.id, assignment.id),
        json={"rework_reason": "Needs rework"},
        headers=_auth_headers(admin),
    )

    assert response.status_code == 404
    db_session.refresh(assignment)
    assert assignment.status is WorkerAssignmentStatus.ISSUE_REPORTED


def test_department_admin_can_rework_completed_assignment_for_same_worker(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(
        db_session,
        department,
        complaint_status=ComplaintStatus.UNDER_REVIEW,
    )
    worker = _create_worker(
        db_session,
        department,
        email="selected-worker@example.com",
    )
    assigned = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )
    assignment = db_session.get(
        WorkerAssignment,
        assigned.json()["id"],
    )
    assignment.status = WorkerAssignmentStatus.WORK_COMPLETED
    assignment.completed_at = datetime(2026, 12, 29, 12, tzinfo=UTC)
    db_session.commit()

    original_id = assignment.id
    response = worker_assignment_client.patch(
        _rework_path(complaint.id, assignment.id),
        json={
            "rework_reason": "  Recheck the installation  ",
            "worker_id": str(worker.id),
        },
        headers=_auth_headers(admin),
    )

    assert response.status_code == 200
    assert response.json()["id"] == str(original_id)
    assert response.json()["worker_id"] == str(worker.id)
    assert response.json()["status"] == WorkerAssignmentStatus.NEEDS_REWORK.value
    assert response.json()["rework_reason"] == "Recheck the installation"
    assert response.json()["rework_requested_at"] is not None
    db_session.refresh(assignment)
    assert assignment.id == original_id
    assert assignment.status is WorkerAssignmentStatus.NEEDS_REWORK
    assert assignment.is_current is True
    assert assignment.completed_at == datetime(2026, 12, 29, 12, tzinfo=UTC)
    db_session.refresh(complaint)
    assert complaint.status is ComplaintStatus.UNDER_REVIEW


def test_department_admin_can_rework_completed_assignment_for_different_worker(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(db_session, department)
    original_worker = _create_worker(
        db_session,
        department,
        email="original-worker@example.com",
    )
    selected_worker = _create_worker(
        db_session,
        department,
        email="selected-worker@example.com",
    )
    assigned = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        original_worker.id,
    )
    previous = db_session.get(
        WorkerAssignment,
        assigned.json()["id"],
    )
    previous.status = WorkerAssignmentStatus.WORK_COMPLETED
    previous.completed_at = datetime(2026, 12, 29, 13, tzinfo=UTC)
    db_session.commit()
    previous_id = previous.id

    response = worker_assignment_client.patch(
        _rework_path(complaint.id, previous.id),
        json={
            "rework_reason": "A specialist should verify the work.",
            "worker_id": str(selected_worker.id),
        },
        headers=_auth_headers(admin),
    )

    assert response.status_code == 200
    assert response.json()["id"] != str(previous_id)
    assert response.json()["worker_id"] == str(selected_worker.id)
    assert response.json()["status"] == WorkerAssignmentStatus.NEEDS_REWORK.value
    assert response.json()["is_current"] is True
    assert response.json()["rework_reason"] == (
        "A specialist should verify the work."
    )

    db_session.refresh(previous)
    assert previous.id == previous_id
    assert previous.is_current is False
    assert previous.status is WorkerAssignmentStatus.WORK_COMPLETED
    assert previous.completed_at == datetime(2026, 12, 29, 13, tzinfo=UTC)
    assert previous.rework_reason is None
    new_assignment = db_session.get(
        WorkerAssignment,
        response.json()["id"],
    )
    assert new_assignment is not None
    assert new_assignment.worker_id == selected_worker.id
    assert new_assignment.is_current is True
    assert new_assignment.status is WorkerAssignmentStatus.NEEDS_REWORK
    assert new_assignment.rework_reason == (
        "A specialist should verify the work."
    )
    assert db_session.scalar(
        select(func.count(WorkerAssignment.id)).where(
            WorkerAssignment.complaint_id == complaint.id
        )
    ) == 2
    assert db_session.scalar(
        select(func.count(WorkerAssignment.id)).where(
            WorkerAssignment.complaint_id == complaint.id,
            WorkerAssignment.is_current.is_(True),
        )
    ) == 1
    db_session.refresh(complaint)
    assert complaint.status is ComplaintStatus.SUBMITTED


@pytest.mark.parametrize(
    "reason",
    ["", "   ", "x" * 501],
)
def test_rework_reason_is_validated(
    worker_assignment_client,
    db_session,
    reason,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(db_session, department)
    assigned = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )
    assignment = db_session.get(
        WorkerAssignment,
        assigned.json()["id"],
    )
    assignment.status = WorkerAssignmentStatus.WORK_COMPLETED
    db_session.commit()

    response = worker_assignment_client.patch(
        _rework_path(complaint.id, assignment.id),
        json={"rework_reason": reason},
        headers=_auth_headers(admin),
    )

    assert response.status_code == 422
    db_session.refresh(assignment)
    assert assignment.status is WorkerAssignmentStatus.WORK_COMPLETED
    assert assignment.rework_reason is None


def test_rework_rejects_inactive_and_cross_department_workers(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    other_department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(db_session, department)
    original_worker = _create_worker(db_session, department)
    inactive_worker = _create_worker(
        db_session,
        department,
        is_active=False,
    )
    cross_department_worker = _create_worker(
        db_session,
        other_department,
    )
    assigned = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        original_worker.id,
    )
    assignment = db_session.get(
        WorkerAssignment,
        assigned.json()["id"],
    )
    assignment.status = WorkerAssignmentStatus.WORK_COMPLETED
    db_session.commit()

    inactive = worker_assignment_client.patch(
        _rework_path(complaint.id, assignment.id),
        json={
            "rework_reason": "Retry the work.",
            "worker_id": str(inactive_worker.id),
        },
        headers=_auth_headers(admin),
    )
    cross_department = worker_assignment_client.patch(
        _rework_path(complaint.id, assignment.id),
        json={
            "rework_reason": "Retry the work.",
            "worker_id": str(cross_department_worker.id),
        },
        headers=_auth_headers(admin),
    )

    assert inactive.status_code == 409
    assert cross_department.status_code == 422
    db_session.refresh(assignment)
    assert assignment.status is WorkerAssignmentStatus.WORK_COMPLETED
    assert assignment.is_current is True


def test_rework_rejects_worker_without_email(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(db_session, department, email=None)
    assigned = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )
    assignment = db_session.get(
        WorkerAssignment,
        assigned.json()["id"],
    )
    assignment.status = WorkerAssignmentStatus.WORK_COMPLETED
    db_session.commit()

    response = worker_assignment_client.patch(
        _rework_path(complaint.id, assignment.id),
        json={"rework_reason": "Please correct the final section."},
        headers=_auth_headers(admin),
    )

    assert response.status_code == 409
    assert "email address" in response.json()["detail"]
    db_session.refresh(assignment)
    assert assignment.status is WorkerAssignmentStatus.WORK_COMPLETED
    assert assignment.is_current is True
    assert assignment.rework_reason is None


def test_rework_rejects_missing_worker_portal_url(
    worker_assignment_client,
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_assignment_service,
        "get_settings",
        lambda: SimpleNamespace(worker_portal_entry_url=None),
    )
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(
        db_session,
        department,
        email="worker@example.com",
    )
    assigned = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )
    assignment = db_session.get(
        WorkerAssignment,
        assigned.json()["id"],
    )
    assignment.status = WorkerAssignmentStatus.WORK_COMPLETED
    db_session.commit()

    response = worker_assignment_client.patch(
        _rework_path(complaint.id, assignment.id),
        json={"rework_reason": "Please correct the final section."},
        headers=_auth_headers(admin),
    )

    assert response.status_code == 503
    assert "Worker Portal URL" in response.json()["detail"]
    db_session.refresh(assignment)
    assert assignment.status is WorkerAssignmentStatus.WORK_COMPLETED
    assert assignment.is_current is True
    assert assignment.rework_reason is None


def test_rework_email_is_enqueued_once(
    worker_assignment_client,
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_assignment_service,
        "get_settings",
        lambda: SimpleNamespace(
            worker_portal_entry_url="https://worker.example",
        ),
    )
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(
        db_session,
        department,
        email="worker@example.com",
    )
    assigned = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        worker.id,
    )
    assignment = db_session.get(
        WorkerAssignment,
        assigned.json()["id"],
    )
    assignment.status = WorkerAssignmentStatus.WORK_COMPLETED
    db_session.commit()

    response = worker_assignment_client.patch(
        _rework_path(complaint.id, assignment.id),
        json={"rework_reason": "Check the final measurement again."},
        headers=_auth_headers(admin),
    )
    repeated = worker_assignment_client.patch(
        _rework_path(complaint.id, assignment.id),
        json={"rework_reason": "Try once more."},
        headers=_auth_headers(admin),
    )

    assert response.status_code == 200
    assert repeated.status_code == 409
    rework_messages = db_session.scalars(
        select(EmailOutboxMessage).where(
            EmailOutboxMessage.idempotency_key.startswith(
                "worker_assignment_rework_requested:"
            )
        )
    ).all()
    assert len(rework_messages) == 1
    assert rework_messages[0].recipient == "worker@example.com"
    assert complaint.complaint_number in rework_messages[0].subject
    assert "Check the final measurement again." in rework_messages[0].body
    assert "/worker/assignments/" in rework_messages[0].body


def test_rework_notification_failure_rolls_back_assignment_changes(
    worker_assignment_client,
    db_session,
    monkeypatch,
):
    def failing_enqueue(*args, **kwargs):
        raise RuntimeError("Email outbox unavailable")

    monkeypatch.setattr(
        worker_assignment_service,
        "enqueue_email",
        failing_enqueue,
    )
    monkeypatch.setattr(
        worker_assignment_service,
        "get_settings",
        lambda: SimpleNamespace(
            worker_portal_entry_url="https://worker.example",
        ),
    )
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    _create_membership(db_session, admin, department)
    complaint = _create_classified_complaint(db_session, department)
    original_worker = _create_worker(db_session, department)
    selected_worker = _create_worker(
        db_session,
        department,
        email="selected-worker@example.com",
    )
    assigned = _assign(
        worker_assignment_client,
        admin,
        complaint.id,
        original_worker.id,
    )
    previous = db_session.get(
        WorkerAssignment,
        assigned.json()["id"],
    )
    previous.status = WorkerAssignmentStatus.WORK_COMPLETED
    db_session.commit()
    previous_id = previous.id

    with pytest.raises(RuntimeError, match="Email outbox unavailable"):
        worker_assignment_client.patch(
            _rework_path(complaint.id, previous.id),
            json={
                "rework_reason": "Please correct the final section.",
                "worker_id": str(selected_worker.id),
            },
            headers=_auth_headers(admin),
        )

    db_session.expire_all()
    restored_previous = db_session.get(WorkerAssignment, previous_id)
    assert restored_previous.status is WorkerAssignmentStatus.WORK_COMPLETED
    assert restored_previous.is_current is True
    assert restored_previous.rework_reason is None
    assert db_session.scalar(
        select(func.count(WorkerAssignment.id)).where(
            WorkerAssignment.complaint_id == complaint.id
        )
    ) == 1


def test_worker_assignment_list_filters_and_paginates(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    first_department = _create_department(db_session)
    second_department = _create_department(db_session)
    _create_membership(db_session, admin, first_department)
    _create_membership(db_session, admin, second_department)
    first_worker = _create_worker(db_session, first_department)
    second_worker = _create_worker(db_session, first_department)
    other_worker = _create_worker(db_session, second_department)
    first_complaint = _create_classified_complaint(
        db_session,
        first_department,
    )
    second_complaint = _create_classified_complaint(
        db_session,
        first_department,
    )
    third_complaint = _create_classified_complaint(
        db_session,
        first_department,
    )
    other_complaint = _create_classified_complaint(
        db_session,
        second_department,
    )
    assignments = [
        WorkerAssignment(
            complaint_id=first_complaint.id,
            worker_id=first_worker.id,
            department_id=first_department.id,
            assigned_by_admin_id=admin.id,
            status=WorkerAssignmentStatus.ASSIGNED,
            is_current=True,
        ),
        WorkerAssignment(
            complaint_id=second_complaint.id,
            worker_id=second_worker.id,
            department_id=first_department.id,
            assigned_by_admin_id=admin.id,
            status=WorkerAssignmentStatus.ACCEPTED,
            is_current=True,
        ),
        WorkerAssignment(
            complaint_id=third_complaint.id,
            worker_id=first_worker.id,
            department_id=first_department.id,
            assigned_by_admin_id=admin.id,
            status=WorkerAssignmentStatus.WORK_COMPLETED,
            is_current=False,
        ),
        WorkerAssignment(
            complaint_id=other_complaint.id,
            worker_id=other_worker.id,
            department_id=second_department.id,
            assigned_by_admin_id=admin.id,
            status=WorkerAssignmentStatus.ASSIGNED,
            is_current=True,
        ),
    ]
    db_session.add_all(assignments)
    db_session.flush()
    headers = _auth_headers(admin)

    first_page = worker_assignment_client.get(
        "/api/admin/worker-assignments",
        params={"page_size": 2},
        headers=headers,
    )
    second_page = worker_assignment_client.get(
        "/api/admin/worker-assignments",
        params={"page": 2, "page_size": 2},
        headers=headers,
    )
    department_filter = worker_assignment_client.get(
        "/api/admin/worker-assignments",
        params={"department_id": str(first_department.id)},
        headers=headers,
    )
    worker_filter = worker_assignment_client.get(
        "/api/admin/worker-assignments",
        params={"worker_id": str(first_worker.id)},
        headers=headers,
    )
    status_filter = worker_assignment_client.get(
        "/api/admin/worker-assignments",
        params={"status": WorkerAssignmentStatus.ACCEPTED.value},
        headers=headers,
    )
    current_filter = worker_assignment_client.get(
        "/api/admin/worker-assignments",
        params={"is_current": "false"},
        headers=headers,
    )

    assert first_page.status_code == second_page.status_code == 200
    assert first_page.json()["total"] == 4
    assert first_page.json()["page"] == 1
    assert first_page.json()["page_size"] == 2
    assert len(first_page.json()["items"]) == 2
    assert second_page.json()["page"] == 2
    assert len(second_page.json()["items"]) == 2
    assert department_filter.json()["total"] == 3
    assert worker_filter.json()["total"] == 2
    assert status_filter.json()["total"] == 1
    assert status_filter.json()["items"][0]["status"] == "ACCEPTED"
    assert current_filter.json()["total"] == 1
    assert current_filter.json()["items"][0]["is_current"] is False


def test_department_admin_assignment_list_is_scoped(
    worker_assignment_client,
    db_session,
):
    admin = _create_admin(db_session)
    own_department = _create_department(db_session)
    other_department = _create_department(db_session)
    _create_membership(db_session, admin, own_department)
    own_worker = _create_worker(db_session, own_department)
    other_worker = _create_worker(db_session, other_department)
    own_complaint = _create_classified_complaint(db_session, own_department)
    other_complaint = _create_classified_complaint(db_session, other_department)
    db_session.add_all(
        [
            WorkerAssignment(
                complaint_id=own_complaint.id,
                worker_id=own_worker.id,
                department_id=own_department.id,
                assigned_by_admin_id=admin.id,
            ),
            WorkerAssignment(
                complaint_id=other_complaint.id,
                worker_id=other_worker.id,
                department_id=other_department.id,
                assigned_by_admin_id=admin.id,
            ),
        ]
    )
    db_session.flush()
    headers = _auth_headers(admin)

    all_assignments = worker_assignment_client.get(
        "/api/admin/worker-assignments",
        headers=headers,
    )
    own_department_filter = worker_assignment_client.get(
        "/api/admin/worker-assignments",
        params={"department_id": str(own_department.id)},
        headers=headers,
    )
    unauthorized_department_filter = worker_assignment_client.get(
        "/api/admin/worker-assignments",
        params={"department_id": str(other_department.id)},
        headers=headers,
    )

    assert all_assignments.status_code == 200
    assert all_assignments.json()["total"] == 1
    assert all_assignments.json()["items"][0]["complaint_id"] == str(
        own_complaint.id
    )
    assert own_department_filter.json()["total"] == 1
    assert unauthorized_department_filter.status_code == 404


def test_partial_unique_index_allows_only_one_current_assignment(
    db_session,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    complaint = _create_classified_complaint(db_session, department)
    worker = _create_worker(db_session, department)
    first = WorkerAssignment(
        complaint_id=complaint.id,
        worker_id=worker.id,
        department_id=department.id,
        assigned_by_admin_id=admin.id,
        is_current=True,
    )
    db_session.add(first)
    db_session.flush()

    duplicate_current = WorkerAssignment(
        complaint_id=complaint.id,
        worker_id=worker.id,
        department_id=department.id,
        assigned_by_admin_id=admin.id,
        is_current=True,
    )
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(duplicate_current)
        db_session.flush()

    historical = WorkerAssignment(
        complaint_id=complaint.id,
        worker_id=worker.id,
        department_id=department.id,
        assigned_by_admin_id=admin.id,
        is_current=False,
    )
    db_session.add(historical)
    db_session.flush()

    assert historical.id is not None


def test_concurrent_worker_assignments_leave_one_current_record(test_engine):
    admin_id = None
    complaint_id = None
    worker_ids = None
    department_id = None
    user_id = None
    category_id = None
    with Session(test_engine) as setup:
        admin = _create_admin(setup, role=AdminRole.ADMIN)
        department = _create_department(setup)
        _create_membership(setup, admin, department)
        complaint = _create_classified_complaint(setup, department)
        first_worker = _create_worker(setup, department)
        second_worker = _create_worker(setup, department)
        setup.commit()

        admin_id = admin.id
        complaint_id = complaint.id
        worker_ids = [first_worker.id, second_worker.id]
        department_id = department.id
        user_id = complaint.user_id
        category_id = complaint.category_id

    barrier = Barrier(2)

    def assign_concurrently(worker_id):
        with Session(test_engine) as session:
            actor = session.get(Admin, admin_id)
            barrier.wait(timeout=10)
            return assign_worker_to_complaint(
                session,
                complaint_id=complaint_id,
                worker_id=worker_id,
                admin=actor,
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(assign_concurrently, worker_ids))

        assert all(created for _, created in results)
        with Session(test_engine) as verify:
            assignments = list(
                verify.scalars(
                    select(WorkerAssignment).where(
                        WorkerAssignment.complaint_id == complaint_id
                    )
                )
            )
            assert len(assignments) == 2
            assert sum(assignment.is_current for assignment in assignments) == 1
    finally:
        if all(
            value is not None
            for value in (
                admin_id,
                complaint_id,
                worker_ids,
                department_id,
                user_id,
                category_id,
            )
        ):
            with Session(test_engine) as cleanup:
                cleanup.execute(
                    delete(WorkerAssignment).where(
                        WorkerAssignment.complaint_id == complaint_id
                    )
                )
                cleanup.execute(
                    delete(Complaint).where(Complaint.id == complaint_id)
                )
                cleanup.execute(delete(User).where(User.id == user_id))
                cleanup.execute(
                    delete(Worker).where(Worker.id.in_(worker_ids))
                )
                cleanup.execute(
                    delete(DepartmentCategory).where(
                        DepartmentCategory.department_id == department_id
                    )
                )
                cleanup.execute(
                    delete(ComplaintCategory).where(
                        ComplaintCategory.id == category_id
                    )
                )
                cleanup.execute(
                    delete(DepartmentMembership).where(
                        DepartmentMembership.department_id == department_id
                    )
                )
                cleanup.execute(
                    delete(Department).where(Department.id == department_id)
                )
                cleanup.execute(delete(Admin).where(Admin.id == admin_id))
                cleanup.commit()
