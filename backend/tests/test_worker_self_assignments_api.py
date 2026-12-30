from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core import jwt as admin_jwt
from app.core import worker_jwt
from app.core.config import Settings
from app.core.jwt import create_access_token
from app.core.worker_jwt import create_worker_access_token
from app.db.session import get_db
from app.main import app
from app.models.admin import Admin, AdminRole
from app.models.complaint import (
    Complaint,
    ComplaintStatus,
    ConversationState,
)
from app.models.complaint_category import ComplaintCategory
from app.models.complaint_message import ComplaintMessage, MessageType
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
from app.models.worker_assignment_attachment import (
    WorkerAssignmentAttachment,
)
from app.models.worker_assignment_action_event import (
    WorkerAssignmentActionEvent,
)
from app.services import (
    worker_assignment_attachment_service,
    worker_self_assignment_service,
)
from app.services.supabase_storage_service import (
    SupabaseStorageHTTPError,
    SupabaseUploadResult,
)
from app.services.worker_self_assignment_service import (
    accept_worker_assignment,
)

_ADMIN_SECRET = "worker-assignment-admin-secret-value-at-least-32-bytes"
_WORKER_SECRET = "worker-assignment-jwt-secret-value-at-least-32-bytes"


@pytest.fixture
def worker_self_assignment_context(db_session, monkeypatch):
    settings = Settings(
        _env_file=None,
        app_env="test",
        jwt_secret_key=_ADMIN_SECRET,
        worker_jwt_secret_key=_WORKER_SECRET,
    )
    monkeypatch.setattr(admin_jwt, "get_settings", lambda: settings)
    monkeypatch.setattr(worker_jwt, "get_settings", lambda: settings)

    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        yield SimpleNamespace(
            client=TestClient(app),
            db=db_session,
            settings=settings,
        )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)


def _create_admin(
    db_session,
    *,
    role=AdminRole.ADMIN,
    email=None,
    is_active=True,
):
    admin = Admin(
        name=f"Assignment Admin {uuid4()}",
        email=email if email is not None else f"{uuid4()}@example.com",
        password_hash="worker-assignment-test-hash",
        role=role,
        is_active=is_active,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _create_case(
    db_session,
    *,
    worker=None,
    status=WorkerAssignmentStatus.ASSIGNED,
    is_current=True,
    worker_active=True,
    assigned_at=None,
    assigned_admin_id=False,
    responsible_admin=None,
    assigned_by_admin=None,
    responsible_admin_role=AdminRole.ADMIN,
    responsible_admin_active=True,
    membership_active=True,
    responsible_admin_email=None,
):
    department = (
        db_session.get(Department, worker.department_id)
        if worker is not None
        else Department(name=f"Worker Assignment Dept {uuid4()}")
    )
    category = ComplaintCategory(
        name=f"Worker Assignment Category {uuid4()}",
        slug=f"worker-assignment-{uuid4()}",
    )
    user = User(whatsapp_number=f"91{uuid4().int % 10**12:012d}")
    assigned_by_admin = assigned_by_admin or _create_admin(
        db_session,
        role=responsible_admin_role,
        email=responsible_admin_email,
        is_active=responsible_admin_active,
    )
    responsible_admin = responsible_admin or assigned_by_admin
    db_session.add_all([department, category, user])
    db_session.flush()
    if assigned_admin_id:
        db_membership = DepartmentMembership(
            department_id=department.id,
            admin_id=responsible_admin.id,
            is_active=membership_active,
        )
        db_session.add(db_membership)

    mapping = DepartmentCategory(
        department_id=department.id,
        category_id=category.id,
    )
    db_session.add(mapping)
    if worker is None:
        worker = Worker(
            name=f"Worker {uuid4()}",
            phone_number=f"+1{uuid4().int % 10**14:014d}",
            department_id=department.id,
            is_active=worker_active,
        )
        db_session.add(worker)
    db_session.flush()

    complaint = Complaint(
        user_id=user.id,
        complaint_number=f"CMP-WORKER-{uuid4().hex[:12]}",
        department_id=department.id,
        category_id=category.id,
        assigned_admin_id=(
            responsible_admin.id if assigned_admin_id else None
        ),
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()
    message = ComplaintMessage(
        complaint_id=complaint.id,
        whatsapp_message_id=f"worker-assignment-{uuid4()}",
        message_type=MessageType.LOCATION,
        text_content="Streetlight is broken",
        location_name="North Park",
        location_address="1 Example Street",
    )
    assignment = WorkerAssignment(
        complaint_id=complaint.id,
        worker_id=worker.id,
        department_id=department.id,
        assigned_by_admin_id=assigned_by_admin.id,
        status=status,
        is_current=is_current,
        assigned_at=assigned_at,
    )
    db_session.add_all([message, assignment])
    db_session.flush()
    return SimpleNamespace(
        admin=responsible_admin,
        assigned_by_admin=assigned_by_admin,
        admin_id=responsible_admin.id,
        assigned_by_admin_id=assigned_by_admin.id,
        assignment=assignment,
        category=category,
        department=department,
        mapping=mapping,
        message=message,
        complaint=complaint,
        user=user,
        worker=worker,
    )


def _worker_headers(worker):
    token = create_worker_access_token(
        str(worker.id),
        worker.token_version,
    )
    return {"Authorization": f"Bearer {token}"}


def _admin_headers(admin):
    token = create_access_token(
        str(admin.id),
        admin.token_version,
    )
    return {"Authorization": f"Bearer {token}"}


def _assignment_url(assignment_id):
    return f"/api/worker/assignments/{assignment_id}"


def _cleanup_case(engine, case):
    with Session(engine) as db:
        db.execute(
            delete(WorkerAssignment).where(
                WorkerAssignment.id == case.assignment_id
            )
        )
        db.execute(
            delete(ComplaintMessage).where(
                ComplaintMessage.id == case.message_id
            )
        )
        db.execute(
            delete(Complaint).where(Complaint.id == case.complaint_id)
        )
        db.execute(
            delete(DepartmentMembership).where(
                DepartmentMembership.admin_id.in_(
                    [
                        case.admin_id,
                        getattr(
                            case,
                            "assigned_by_admin_id",
                            case.admin_id,
                        ),
                    ]
                )
            )
        )
        db.execute(delete(User).where(User.id == case.user_id))
        db.execute(
            delete(DepartmentCategory).where(
                DepartmentCategory.id == case.mapping_id
            )
        )
        db.execute(
            delete(ComplaintCategory).where(
                ComplaintCategory.id == case.category_id
            )
        )
        db.execute(delete(Worker).where(Worker.id == case.worker_id))
        db.execute(delete(Department).where(Department.id == case.department_id))
        db.execute(delete(Admin).where(Admin.id == case.admin_id))
        db.commit()


def test_worker_assignment_list_is_scoped_filtered_and_paginated(
    worker_self_assignment_context,
):
    context = worker_self_assignment_context
    now = datetime.now(UTC)
    own_current = _create_case(context.db, assigned_at=now)
    own_historical = _create_case(
        context.db,
        worker=own_current.worker,
        status=WorkerAssignmentStatus.WORK_COMPLETED,
        is_current=False,
        assigned_at=now - timedelta(days=1),
    )
    other_worker_case = _create_case(
        context.db,
        assigned_at=now - timedelta(days=2),
    )
    headers = _worker_headers(own_current.worker)

    response = context.client.get(
        "/api/worker/assignments",
        params={
            "page": 1,
            "page_size": 1,
            "worker_id": str(other_worker_case.worker.id),
        },
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert len(response.json()["items"]) == 1
    assert response.json()["items"][0]["id"] == str(
        own_current.assignment.id
    )
    assert "worker_id" not in response.json()["items"][0]

    historical = context.client.get(
        "/api/worker/assignments",
        params={"status": "WORK_COMPLETED", "is_current": "false"},
        headers=headers,
    )
    assert historical.status_code == 200
    assert historical.json()["total"] == 1
    assert historical.json()["items"][0]["id"] == str(
        own_historical.assignment.id
    )


def test_worker_assignment_detail_contains_only_safe_complaint_summary(
    worker_self_assignment_context,
):
    context = worker_self_assignment_context
    case = _create_case(context.db)

    response = context.client.get(
        _assignment_url(case.assignment.id),
        headers=_worker_headers(case.worker),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["complaint_id"] == str(case.complaint.id)
    assert body["complaint_description"] == "Streetlight is broken"
    assert body["complaint_category"] == case.category.name
    assert body["complaint_status"] == ComplaintStatus.SUBMITTED.value
    assert body["department_id"] == str(case.department.id)
    assert body["department_name"] == case.department.name
    assert body["location_name"] == "North Park"
    assert body["location_address"] == "1 Example Street"
    assert body["issue_description"] is None
    assert "worker_phone_number" not in body
    assert "assigned_by_admin_id" not in body
    assert "assigned_by_admin_name" not in body
    assert "user_id" not in body


def test_worker_cannot_read_another_workers_assignment(
    worker_self_assignment_context,
):
    context = worker_self_assignment_context
    owner_case = _create_case(context.db)
    other_case = _create_case(context.db)
    headers = _worker_headers(owner_case.worker)

    list_response = context.client.get(
        "/api/worker/assignments",
        headers=headers,
    )
    detail_response = context.client.get(
        _assignment_url(other_case.assignment.id),
        headers=headers,
    )

    assert list_response.status_code == 200
    assert list_response.json()["total"] == 1
    assert list_response.json()["items"][0]["id"] == str(
        owner_case.assignment.id
    )
    assert detail_response.status_code == 404


def test_inactive_worker_and_admin_token_cannot_use_worker_assignment_api(
    worker_self_assignment_context,
):
    context = worker_self_assignment_context
    case = _create_case(context.db)
    inactive_case = _create_case(context.db, worker_active=False)

    inactive_response = context.client.get(
        "/api/worker/assignments",
        headers=_worker_headers(inactive_case.worker),
    )
    anonymous_response = context.client.get("/api/worker/assignments")
    admin_response = context.client.get(
        "/api/worker/assignments",
        headers=_admin_headers(case.admin),
    )

    assert inactive_response.status_code == 401
    assert anonymous_response.status_code == 401
    assert admin_response.status_code == 401


def test_worker_accept_start_and_complete_lifecycle_without_complaint_changes(
    worker_self_assignment_context,
):
    context = worker_self_assignment_context
    case = _create_case(context.db)
    headers = _worker_headers(case.worker)
    url = _assignment_url(case.assignment.id)

    accepted = context.client.patch(f"{url}/accept", headers=headers)
    started = context.client.patch(f"{url}/start", headers=headers)
    completed = context.client.patch(f"{url}/complete", headers=headers)
    repeated = context.client.patch(f"{url}/complete", headers=headers)

    assert accepted.status_code == 200
    assert accepted.json()["status"] == WorkerAssignmentStatus.ACCEPTED.value
    assert accepted.json()["accepted_at"] is not None
    assert started.status_code == 200
    assert started.json()["status"] == WorkerAssignmentStatus.IN_PROGRESS.value
    assert started.json()["started_at"] is not None
    assert completed.status_code == 200
    assert completed.json()["status"] == (
        WorkerAssignmentStatus.WORK_COMPLETED.value
    )
    assert completed.json()["completed_at"] is not None
    assert repeated.status_code == 409

    context.db.refresh(case.complaint)
    assert case.complaint.status is ComplaintStatus.SUBMITTED
    assert case.complaint.department_id == case.department.id
    assert case.complaint.category_id == case.category.id
    assert case.complaint.assigned_admin_id is None


def test_action_comments_create_completion_and_issue_events(
    worker_self_assignment_context,
):
    context = worker_self_assignment_context

    completion = _create_case(context.db, status=WorkerAssignmentStatus.IN_PROGRESS)
    completion_headers = _worker_headers(completion.worker)
    completed = context.client.patch(
        f"{_assignment_url(completion.assignment.id)}/complete",
        json={"comments": "  Repaired the streetlight.  "},
        headers=completion_headers,
    )
    assert completed.status_code == 200
    assert completed.json()["status"] == WorkerAssignmentStatus.WORK_COMPLETED.value
    completion_events = context.db.scalars(
        select(WorkerAssignmentActionEvent).where(
            WorkerAssignmentActionEvent.assignment_id
            == completion.assignment.id
        )
    ).all()
    assert len(completion_events) == 1
    assert completion_events[0].action_type is WorkerAssignmentStatus.WORK_COMPLETED
    assert completion_events[0].comments == "Repaired the streetlight."

    issue = _create_case(context.db, status=WorkerAssignmentStatus.IN_PROGRESS)
    reported = context.client.patch(
        f"{_assignment_url(issue.assignment.id)}/report-issue",
        json={"description": "  Access is blocked.  "},
        headers=_worker_headers(issue.worker),
    )
    assert reported.status_code == 200
    assert reported.json()["status"] == WorkerAssignmentStatus.ISSUE_REPORTED.value
    issue_events = context.db.scalars(
        select(WorkerAssignmentActionEvent).where(
            WorkerAssignmentActionEvent.assignment_id == issue.assignment.id
        )
    ).all()
    assert len(issue_events) == 1
    assert issue_events[0].action_type is WorkerAssignmentStatus.ISSUE_REPORTED
    assert issue_events[0].comments == "Access is blocked."


def test_multipart_completion_persists_attachment_on_action_event(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(
        context.db,
        status=WorkerAssignmentStatus.IN_PROGRESS,
        assigned_admin_id=True,
    )
    uploads = []

    class MultipartCompletionStorage:
        async def upload(self, storage_key, content, *, content_type):
            uploads.append((storage_key, content, content_type))
            return SupabaseUploadResult(
                storage_key=storage_key,
                bucket="private-worker-files",
            )

        async def delete(self, storage_key):
            return None

    monkeypatch.setattr(
        worker_self_assignment_service,
        "get_supabase_storage_service",
        lambda: MultipartCompletionStorage(),
    )
    image = b"\xff\xd8\xff\xe0multipart-test\xff\xd9"
    response = context.client.patch(
        f"{_assignment_url(case.assignment.id)}/complete",
        data={"comments": "  Replaced the damaged fixture.  "},
        files={"files": ("completion.jpg", image, "image/jpeg")},
        headers=_worker_headers(case.worker),
    )

    assert response.status_code == 200
    assert response.json()["status"] == WorkerAssignmentStatus.WORK_COMPLETED.value
    assert len(uploads) == 1
    storage_key, uploaded_bytes, uploaded_mime_type = uploads[0]
    assert uploaded_bytes == image
    assert uploaded_mime_type == "image/jpeg"

    events = context.db.scalars(
        select(WorkerAssignmentActionEvent).where(
            WorkerAssignmentActionEvent.assignment_id == case.assignment.id
        )
    ).all()
    assert [event.action_type for event in events] == [
        WorkerAssignmentStatus.WORK_COMPLETED
    ]
    attachment = context.db.scalar(
        select(WorkerAssignmentAttachment).where(
            WorkerAssignmentAttachment.assignment_id == case.assignment.id
        )
    )
    assert attachment is not None
    assert attachment.action_event_id == events[0].id
    assert attachment.assignment_id == case.assignment.id
    assert attachment.storage_key == storage_key

    history = context.client.get(
        f"/api/admin/complaints/{case.complaint.id}/worker-assignments",
        headers=_admin_headers(case.admin),
    )
    assert history.status_code == 200
    assignment_item = history.json()["items"][0]
    event_item = next(
        event
        for event in assignment_item["action_events"]
        if event["action_type"] == "WORK_COMPLETED"
    )
    assert event_item["attachments"][0]["original_filename"] == "completion.jpg"
    assert event_item["attachments"][0]["action_event_id"] == str(events[0].id)


def test_multipart_issue_report_persists_attachment_on_action_event(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(
        context.db,
        status=WorkerAssignmentStatus.IN_PROGRESS,
        assigned_admin_id=True,
    )
    uploads = []

    class MultipartIssueStorage:
        async def upload(self, storage_key, content, *, content_type):
            uploads.append((storage_key, content, content_type))
            return SupabaseUploadResult(
                storage_key=storage_key,
                bucket="private-worker-files",
            )

        async def delete(self, storage_key):
            return None

    monkeypatch.setattr(
        worker_self_assignment_service,
        "get_supabase_storage_service",
        lambda: MultipartIssueStorage(),
    )
    image = b"\xff\xd8\xff\xe0issue-test\xff\xd9"
    response = context.client.patch(
        f"{_assignment_url(case.assignment.id)}/report-issue",
        data={"comments": "  The access gate is blocked.  "},
        files={"files": ("issue.jpg", image, "image/jpeg")},
        headers=_worker_headers(case.worker),
    )

    assert response.status_code == 200
    assert response.json()["status"] == WorkerAssignmentStatus.ISSUE_REPORTED.value
    assert len(uploads) == 1
    storage_key, uploaded_bytes, uploaded_mime_type = uploads[0]
    assert uploaded_bytes == image
    assert uploaded_mime_type == "image/jpeg"

    events = context.db.scalars(
        select(WorkerAssignmentActionEvent).where(
            WorkerAssignmentActionEvent.assignment_id == case.assignment.id
        )
    ).all()
    assert [event.action_type for event in events] == [
        WorkerAssignmentStatus.ISSUE_REPORTED
    ]
    attachment = context.db.scalar(
        select(WorkerAssignmentAttachment).where(
            WorkerAssignmentAttachment.assignment_id == case.assignment.id
        )
    )
    assert attachment is not None
    assert attachment.action_event_id == events[0].id
    assert attachment.assignment_id == case.assignment.id
    assert attachment.storage_key == storage_key

    history = context.client.get(
        f"/api/admin/complaints/{case.complaint.id}/worker-assignments",
        headers=_admin_headers(case.admin),
    )
    assert history.status_code == 200
    assignment_item = history.json()["items"][0]
    event_item = next(
        event
        for event in assignment_item["action_events"]
        if event["action_type"] == "ISSUE_REPORTED"
    )
    assert event_item["comments"] == "The access gate is blocked."
    assert event_item["attachments"][0]["original_filename"] == "issue.jpg"


def test_multipart_issue_report_falls_back_to_description(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(
        context.db,
        status=WorkerAssignmentStatus.IN_PROGRESS,
    )

    class MultipartFallbackStorage:
        async def upload(self, storage_key, content, *, content_type):
            return SupabaseUploadResult(
                storage_key=storage_key,
                bucket="private-worker-files",
            )

        async def delete(self, storage_key):
            return None

    monkeypatch.setattr(
        worker_self_assignment_service,
        "get_supabase_storage_service",
        lambda: MultipartFallbackStorage(),
    )
    response = context.client.patch(
        f"{_assignment_url(case.assignment.id)}/report-issue",
        data={"description": "  Legacy description fallback.  "},
        files={"files": ("legacy.jpg", b"\xff\xd8\xff\xefallback\xff\xd9", "image/jpeg")},
        headers=_worker_headers(case.worker),
    )

    assert response.status_code == 200
    assert response.json()["status"] == WorkerAssignmentStatus.ISSUE_REPORTED.value
    assert response.json()["issue_description"] == "Legacy description fallback."


@pytest.mark.parametrize(
    ("action", "status"),
    [
        ("complete", WorkerAssignmentStatus.IN_PROGRESS),
        ("report-issue", WorkerAssignmentStatus.IN_PROGRESS),
    ],
)
def test_action_submission_rejects_empty_comments_and_files(
    worker_self_assignment_context,
    action,
    status,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, status=status)
    body = (
        {"comments": "   "}
        if action == "complete"
        else {"description": "   "}
    )
    response = context.client.patch(
        f"{_assignment_url(case.assignment.id)}/{action}",
        json=body,
        headers=_worker_headers(case.worker),
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("initial_status", "action"),
    [
        (WorkerAssignmentStatus.ASSIGNED, "start"),
        (WorkerAssignmentStatus.ASSIGNED, "complete"),
        (WorkerAssignmentStatus.ACCEPTED, "accept"),
        (WorkerAssignmentStatus.ACCEPTED, "complete"),
        (WorkerAssignmentStatus.IN_PROGRESS, "accept"),
        (WorkerAssignmentStatus.WORK_COMPLETED, "start"),
        (WorkerAssignmentStatus.WORK_COMPLETED, "report-issue"),
        (WorkerAssignmentStatus.NEEDS_REWORK, "report-issue"),
        (WorkerAssignmentStatus.ISSUE_REPORTED, "report-issue"),
    ],
)
def test_worker_assignment_rejects_invalid_transitions(
    worker_self_assignment_context,
    initial_status,
    action,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, status=initial_status)

    request_options = {"headers": _worker_headers(case.worker)}
    if action == "report-issue":
        request_options["json"] = {"description": "Blocked"}
    response = context.client.patch(
        f"{_assignment_url(case.assignment.id)}/{action}",
        **request_options,
    )

    assert response.status_code == 409
    context.db.refresh(case.assignment)
    assert case.assignment.status is initial_status


@pytest.mark.parametrize(
    "initial_status",
    [
        WorkerAssignmentStatus.ASSIGNED,
        WorkerAssignmentStatus.ACCEPTED,
        WorkerAssignmentStatus.IN_PROGRESS,
    ],
)
def test_worker_can_report_issue_from_allowed_states_without_changing_complaint(
    worker_self_assignment_context,
    initial_status,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, status=initial_status)

    response = context.client.patch(
        f"{_assignment_url(case.assignment.id)}/report-issue",
        json={"description": "  A replacement part is needed.  "},
        headers=_worker_headers(case.worker),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == WorkerAssignmentStatus.ISSUE_REPORTED.value
    assert body["issue_description"] == "A replacement part is needed."
    assert body["issue_reported_at"] is not None
    assert body["completed_at"] is None
    context.db.refresh(case.complaint)
    assert case.complaint.status is ComplaintStatus.SUBMITTED
    assert case.complaint.department_id == case.department.id
    assert case.complaint.category_id == case.category.id


def test_issue_report_enqueues_one_email_to_responsible_admin(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    context.settings.admin_portal_entry_url = "https://admin.example.test/"
    monkeypatch.setattr(
        worker_self_assignment_service,
        "get_settings",
        lambda: context.settings,
    )
    case = _create_case(context.db, assigned_admin_id=True)
    calls = []
    real_enqueue = worker_self_assignment_service.enqueue_email

    def tracking_enqueue(db, **kwargs):
        calls.append(kwargs)
        return real_enqueue(db, **kwargs)

    monkeypatch.setattr(
        worker_self_assignment_service,
        "enqueue_email",
        tracking_enqueue,
    )

    response = context.client.patch(
        f"{_assignment_url(case.assignment.id)}/report-issue",
        json={"description": "  Replacement cable required.  "},
        headers=_worker_headers(case.worker),
    )

    assert response.status_code == 200
    assert len(calls) == 1
    assert calls[0]["recipient"] == case.admin.email
    assert calls[0]["subject"] == (
        f"Worker reported an issue: {case.complaint.complaint_number}"
    )
    assert case.complaint.complaint_number in calls[0]["body"]
    assert "Replacement cable required." in calls[0]["body"]
    assert "requires Admin attention" in calls[0]["body"]
    assert (
        f"View complaint: https://admin.example.test"
        f"/complaints/{case.complaint.id}"
    ) in calls[0]["body"]
    assert case.user.whatsapp_number not in calls[0]["body"]
    assert "North Park" not in calls[0]["body"]
    assert "1 Example Street" not in calls[0]["body"]
    assert calls[0]["idempotency_key"].startswith(
        f"worker_issue_reported:{case.assignment.id}:"
    )

    rows = context.db.scalars(
        select(EmailOutboxMessage).where(
            EmailOutboxMessage.idempotency_key == calls[0]["idempotency_key"]
        )
    ).all()
    assert len(rows) == 1


def test_issue_report_uses_responsible_admin_not_assignment_creator(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    assigned_by_admin = _create_admin(
        context.db,
        email="creator@example.com",
    )
    responsible_admin = _create_admin(
        context.db,
        email="responsible@example.com",
    )
    case = _create_case(
        context.db,
        responsible_admin=responsible_admin,
        assigned_by_admin=assigned_by_admin,
        assigned_admin_id=True,
    )
    calls = []
    real_enqueue = worker_self_assignment_service.enqueue_email

    def tracking_enqueue(db, **kwargs):
        calls.append(kwargs)
        return real_enqueue(db, **kwargs)

    monkeypatch.setattr(
        worker_self_assignment_service,
        "enqueue_email",
        tracking_enqueue,
    )

    response = context.client.patch(
        f"{_assignment_url(case.assignment.id)}/report-issue",
        json={"description": "Equipment is blocked"},
        headers=_worker_headers(case.worker),
    )

    assert response.status_code == 200
    assert len(calls) == 1
    assert calls[0]["recipient"] == "responsible@example.com"
    assert calls[0]["recipient"] != "creator@example.com"


def test_issue_report_without_responsible_admin_skips_email(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, assigned_admin_id=False)

    def unexpected_enqueue(*args, **kwargs):
        raise AssertionError("Notification must be skipped")

    monkeypatch.setattr(
        worker_self_assignment_service,
        "enqueue_email",
        unexpected_enqueue,
    )

    response = context.client.patch(
        f"{_assignment_url(case.assignment.id)}/report-issue",
        json={"description": "Blocked"},
        headers=_worker_headers(case.worker),
    )

    assert response.status_code == 200
    assert response.json()["status"] == WorkerAssignmentStatus.ISSUE_REPORTED.value


@pytest.mark.parametrize(
    ("scenario", "expected_skips"),
    [
        ("inactive_admin", True),
        ("super_admin", True),
        ("inactive_membership", True),
        ("invalid_email", True),
        ("missing_email", True),
        ("missing_assigned_admin", True),
        ("inactive_department", True),
    ],
)
def test_issue_report_invalid_recipient_skips_email(
    worker_self_assignment_context,
    monkeypatch,
    scenario,
    expected_skips,
):
    context = worker_self_assignment_context
    kwargs = {}
    if scenario == "inactive_admin":
        kwargs.update(responsible_admin_active=False)
    elif scenario == "super_admin":
        kwargs.update(responsible_admin_role=AdminRole.SUPER_ADMIN)
    elif scenario == "inactive_membership":
        kwargs.update(membership_active=False)
    elif scenario == "invalid_email":
        kwargs.update(responsible_admin_email="not-an-email")
    elif scenario == "missing_email":
        kwargs.update(responsible_admin_email="")
    elif scenario in (
        "missing_assigned_admin",
        "inactive_department",
    ):
        kwargs.update(responsible_admin_email="responsible@example.com")

    case = _create_case(context.db, assigned_admin_id=True, **kwargs)

    if scenario == "missing_assigned_admin":
        original_scalar = context.db.scalar

        def scalar_resolving_no_assigned_admin(statement, *args, **kwargs):
            entity = next(
                (
                    description.get("entity")
                    for description in getattr(
                        statement,
                        "column_descriptions",
                        (),
                    )
                ),
                None,
            )
            if entity is Admin:
                return None
            return original_scalar(statement, *args, **kwargs)

        monkeypatch.setattr(
            context.db,
            "scalar",
            scalar_resolving_no_assigned_admin,
        )
    elif scenario == "inactive_department":
        case.department.is_active = False
        context.db.flush()

    def unexpected_enqueue(*args, **kwargs):
        raise AssertionError("Notification must be skipped")

    monkeypatch.setattr(
        worker_self_assignment_service,
        "enqueue_email",
        unexpected_enqueue,
    )

    response = context.client.patch(
        f"{_assignment_url(case.assignment.id)}/report-issue",
        json={"description": "Blocked"},
        headers=_worker_headers(case.worker),
    )

    assert response.status_code == 200
    assert expected_skips is True


def test_issue_report_enqueue_failure_rolls_back_transition(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, assigned_admin_id=True)
    context.db.commit()

    def failing_enqueue(*args, **kwargs):
        raise RuntimeError("Email outbox unavailable")

    monkeypatch.setattr(
        worker_self_assignment_service,
        "enqueue_email",
        failing_enqueue,
    )

    with pytest.raises(RuntimeError, match="Email outbox unavailable"):
        worker_self_assignment_service.report_worker_assignment_issue(
            context.db,
            worker_id=case.worker.id,
            expected_token_version=case.worker.token_version,
            assignment_id=case.assignment.id,
            description="Cable is damaged",
        )

    restored = context.db.get(
        WorkerAssignment,
        case.assignment.id,
    )
    assert restored.status is WorkerAssignmentStatus.ASSIGNED
    assert restored.issue_description is None
    assert restored.issue_reported_at is None
    assert context.db.scalar(
        select(func.count(EmailOutboxMessage.id))
    ) == 0


def test_repeated_issue_report_returns_conflict_without_second_email(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, assigned_admin_id=True)
    calls = []
    real_enqueue = worker_self_assignment_service.enqueue_email

    def tracking_enqueue(db, **kwargs):
        calls.append(kwargs)
        return real_enqueue(db, **kwargs)

    monkeypatch.setattr(
        worker_self_assignment_service,
        "enqueue_email",
        tracking_enqueue,
    )
    url = _assignment_url(case.assignment.id)

    first = context.client.patch(
        f"{url}/report-issue",
        json={"description": "First issue"},
        headers=_worker_headers(case.worker),
    )
    repeated = context.client.patch(
        f"{url}/report-issue",
        json={"description": "Repeated issue"},
        headers=_worker_headers(case.worker),
    )

    assert first.status_code == 200
    assert repeated.status_code == 409
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("event", "configured_value", "app_env"),
    [
        ("issue", None, "test"),
        ("issue", " ", "test"),
        ("issue", "http://admin.example.test", "production"),
        ("completion", None, "test"),
        ("completion", " ", "test"),
        ("completion", "http://admin.example.test", "production"),
    ],
)
def test_notification_without_valid_admin_url_omits_link(
    worker_self_assignment_context,
    monkeypatch,
    event,
    configured_value,
    app_env,
):
    context = worker_self_assignment_context
    context.settings.app_env = app_env
    context.settings.admin_portal_entry_url = configured_value
    monkeypatch.setattr(
        worker_self_assignment_service,
        "get_settings",
        lambda: context.settings,
    )
    case = _create_case(context.db, assigned_admin_id=True)
    calls = []
    real_enqueue = worker_self_assignment_service.enqueue_email

    def tracking_enqueue(db, **kwargs):
        calls.append(kwargs)
        return real_enqueue(db, **kwargs)

    monkeypatch.setattr(
        worker_self_assignment_service,
        "enqueue_email",
        tracking_enqueue,
    )
    url = _assignment_url(case.assignment.id)
    headers = _worker_headers(case.worker)

    if event == "issue":
        response = context.client.patch(
            f"{url}/report-issue",
            json={"description": "Blocked"},
            headers=headers,
        )
    else:
        assert context.client.patch(
            f"{url}/accept",
            headers=headers,
        ).status_code == 200
        assert context.client.patch(
            f"{url}/start",
            headers=headers,
        ).status_code == 200
        response = context.client.patch(
            f"{url}/complete",
            headers=headers,
        )

    assert response.status_code == 200
    assert len(calls) == 1
    assert "View complaint:" not in calls[0]["body"]


def test_completion_enqueues_one_email_to_responsible_admin(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    context.settings.admin_portal_entry_url = "https://admin.example.test/"
    monkeypatch.setattr(
        worker_self_assignment_service,
        "get_settings",
        lambda: context.settings,
    )
    case = _create_case(context.db, assigned_admin_id=True)
    calls = []
    real_enqueue = worker_self_assignment_service.enqueue_email

    def tracking_enqueue(db, **kwargs):
        calls.append(kwargs)
        return real_enqueue(db, **kwargs)

    monkeypatch.setattr(
        worker_self_assignment_service,
        "enqueue_email",
        tracking_enqueue,
    )
    headers = _worker_headers(case.worker)
    url = _assignment_url(case.assignment.id)

    accepted = context.client.patch(f"{url}/accept", headers=headers)
    started = context.client.patch(f"{url}/start", headers=headers)
    completed = context.client.patch(f"{url}/complete", headers=headers)

    assert accepted.status_code == 200
    assert started.status_code == 200
    assert completed.status_code == 200
    assert len(calls) == 1
    assert calls[0]["recipient"] == case.admin.email
    assert calls[0]["subject"] == (
        f"Worker submission awaiting review: "
        f"{case.complaint.complaint_number}"
    )
    assert case.complaint.complaint_number in calls[0]["body"]
    assert "awaiting Admin review" in calls[0]["body"]
    assert (
        f"View complaint: https://admin.example.test"
        f"/complaints/{case.complaint.id}"
    ) in calls[0]["body"]
    assert case.user.whatsapp_number not in calls[0]["body"]
    assert "North Park" not in calls[0]["body"]
    assert "1 Example Street" not in calls[0]["body"]

    completed_at = datetime.fromisoformat(completed.json()["completed_at"])
    assert calls[0]["idempotency_key"] == (
        f"worker_completion:{case.assignment.id}:"
        f"{completed_at.isoformat(timespec='microseconds')}"
    )


def test_completion_uses_responsible_admin_not_assignment_creator(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    assigned_by_admin = _create_admin(
        context.db,
        email="creator@example.com",
    )
    responsible_admin = _create_admin(
        context.db,
        email="responsible@example.com",
    )
    case = _create_case(
        context.db,
        responsible_admin=responsible_admin,
        assigned_by_admin=assigned_by_admin,
        assigned_admin_id=True,
    )
    calls = []
    real_enqueue = worker_self_assignment_service.enqueue_email

    def tracking_enqueue(db, **kwargs):
        calls.append(kwargs)
        return real_enqueue(db, **kwargs)

    monkeypatch.setattr(
        worker_self_assignment_service,
        "enqueue_email",
        tracking_enqueue,
    )
    headers = _worker_headers(case.worker)
    url = _assignment_url(case.assignment.id)

    assert context.client.patch(f"{url}/accept", headers=headers).status_code == 200
    assert context.client.patch(f"{url}/start", headers=headers).status_code == 200
    completed = context.client.patch(f"{url}/complete", headers=headers)

    assert completed.status_code == 200
    assert len(calls) == 1
    assert calls[0]["recipient"] == "responsible@example.com"
    assert calls[0]["recipient"] != "creator@example.com"


@pytest.mark.parametrize(
    ("scenario",),
    [
        ("missing_assigned_admin",),
        ("missing_department",),
        ("inactive_department",),
        ("missing_admin",),
        ("inactive_admin",),
        ("super_admin",),
        ("missing_email",),
        ("invalid_email",),
        ("inactive_membership",),
    ],
)
def test_completion_invalid_recipient_skips_email(
    worker_self_assignment_context,
    monkeypatch,
    scenario,
):
    context = worker_self_assignment_context
    kwargs = {}
    if scenario in (
        "inactive_department",
        "missing_department",
        "missing_assigned_admin",
        "missing_admin",
    ):
        kwargs["responsible_admin_email"] = "responsible@example.com"
    elif scenario == "inactive_admin":
        kwargs["responsible_admin_active"] = False
    elif scenario == "super_admin":
        kwargs["responsible_admin_role"] = AdminRole.SUPER_ADMIN
    elif scenario == "missing_email":
        kwargs["responsible_admin_email"] = ""
    elif scenario == "invalid_email":
        kwargs["responsible_admin_email"] = "not-an-email"
    elif scenario == "inactive_membership":
        kwargs["membership_active"] = False

    case = _create_case(context.db, assigned_admin_id=True, **kwargs)

    if scenario == "inactive_department":
        case.department.is_active = False
        context.db.flush()
    elif scenario == "missing_assigned_admin":
        case.complaint.assigned_admin_id = None
        context.db.flush()
    elif scenario in ("missing_department", "missing_admin"):
        original_scalar = context.db.scalar

        def scalar_missing_resolver(statement, *args, **kwargs):
            entity = next(
                (
                    description.get("entity")
                    for description in getattr(
                        statement,
                        "column_descriptions",
                        (),
                    )
                ),
                None,
            )
            if (
                scenario in ("missing_assigned_admin", "missing_admin")
                and entity is Admin
            ):
                return None
            if scenario == "missing_department" and entity is Department:
                return None
            return original_scalar(statement, *args, **kwargs)

        monkeypatch.setattr(
            context.db,
            "scalar",
            scalar_missing_resolver,
        )

    def unexpected_enqueue(*args, **kwargs):
        raise AssertionError("Notification must be skipped")

    monkeypatch.setattr(
        worker_self_assignment_service,
        "enqueue_email",
        unexpected_enqueue,
    )
    headers = _worker_headers(case.worker)
    url = _assignment_url(case.assignment.id)

    assert context.client.patch(f"{url}/accept", headers=headers).status_code == 200
    assert context.client.patch(f"{url}/start", headers=headers).status_code == 200
    completed = context.client.patch(f"{url}/complete", headers=headers)

    assert completed.status_code == 200
    assert completed.json()["status"] == (
        WorkerAssignmentStatus.WORK_COMPLETED.value
    )


def test_completion_enqueue_failure_rolls_back_transition(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(
        context.db,
        status=WorkerAssignmentStatus.IN_PROGRESS,
        assigned_admin_id=True,
    )
    context.db.commit()

    def failing_enqueue(*args, **kwargs):
        raise RuntimeError("Email outbox unavailable")

    monkeypatch.setattr(
        worker_self_assignment_service,
        "enqueue_email",
        failing_enqueue,
    )

    with pytest.raises(RuntimeError, match="Email outbox unavailable"):
        worker_self_assignment_service.complete_worker_assignment(
            context.db,
            worker_id=case.worker.id,
            expected_token_version=case.worker.token_version,
            assignment_id=case.assignment.id,
        )

    restored = context.db.get(
        WorkerAssignment,
        case.assignment.id,
    )
    assert restored.status is WorkerAssignmentStatus.IN_PROGRESS
    assert restored.completed_at is None
    assert context.db.scalar(
        select(func.count(EmailOutboxMessage.id))
    ) == 0


def test_repeated_completion_returns_conflict_without_second_email(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, assigned_admin_id=True)
    calls = []
    real_enqueue = worker_self_assignment_service.enqueue_email

    def tracking_enqueue(db, **kwargs):
        calls.append(kwargs)
        return real_enqueue(db, **kwargs)

    monkeypatch.setattr(
        worker_self_assignment_service,
        "enqueue_email",
        tracking_enqueue,
    )
    headers = _worker_headers(case.worker)
    url = _assignment_url(case.assignment.id)

    assert context.client.patch(f"{url}/accept", headers=headers).status_code == 200
    assert context.client.patch(f"{url}/start", headers=headers).status_code == 200
    completed = context.client.patch(f"{url}/complete", headers=headers)
    repeated = context.client.patch(f"{url}/complete", headers=headers)

    assert completed.status_code == 200
    assert repeated.status_code == 409
    assert len(calls) == 1


def test_completion_after_rework_has_new_idempotency_key(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, assigned_admin_id=True)
    calls = []
    real_enqueue = worker_self_assignment_service.enqueue_email

    def tracking_enqueue(db, **kwargs):
        calls.append(kwargs)
        return real_enqueue(db, **kwargs)

    monkeypatch.setattr(
        worker_self_assignment_service,
        "enqueue_email",
        tracking_enqueue,
    )
    headers = _worker_headers(case.worker)
    url = _assignment_url(case.assignment.id)

    assert context.client.patch(f"{url}/accept", headers=headers).status_code == 200
    assert context.client.patch(f"{url}/start", headers=headers).status_code == 200
    first = context.client.patch(f"{url}/complete", headers=headers)
    assert first.status_code == 200

    context.db.refresh(case.assignment)
    case.assignment.status = WorkerAssignmentStatus.NEEDS_REWORK
    context.db.commit()

    assert context.client.patch(f"{url}/start", headers=headers).status_code == 200
    original_scalar = context.db.scalar
    first_completed_at = datetime.fromisoformat(
        first.json()["completed_at"]
    )
    later_completed_at = first_completed_at + timedelta(seconds=1)

    def scalar_with_later_completion(statement, *args, **kwargs):
        if "now()" in str(statement).lower():
            return later_completed_at
        return original_scalar(statement, *args, **kwargs)

    monkeypatch.setattr(
        context.db,
        "scalar",
        scalar_with_later_completion,
    )
    later = context.client.patch(f"{url}/complete", headers=headers)

    assert later.status_code == 200
    assert len(calls) == 2
    assert calls[0]["idempotency_key"] != calls[1]["idempotency_key"]


def test_later_issue_report_after_rework_has_new_idempotency_key(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, assigned_admin_id=True)
    calls = []
    real_enqueue = worker_self_assignment_service.enqueue_email

    def tracking_enqueue(db, **kwargs):
        calls.append(kwargs)
        return real_enqueue(db, **kwargs)

    monkeypatch.setattr(
        worker_self_assignment_service,
        "enqueue_email",
        tracking_enqueue,
    )
    url = _assignment_url(case.assignment.id)

    first = context.client.patch(
        f"{url}/report-issue",
        json={"description": "Initial issue"},
        headers=_worker_headers(case.worker),
    )
    assert first.status_code == 200

    context.db.refresh(case.assignment)
    case.assignment.status = WorkerAssignmentStatus.NEEDS_REWORK
    context.db.commit()

    started = context.client.patch(
        f"{url}/start",
        headers=_worker_headers(case.worker),
    )
    assert started.status_code == 200

    later = context.client.patch(
        f"{url}/report-issue",
        json={"description": "Later issue"},
        headers=_worker_headers(case.worker),
    )

    assert later.status_code == 200
    assert len(calls) == 2
    assert calls[0]["idempotency_key"] != calls[1]["idempotency_key"]


def test_worker_can_resume_after_admin_requests_rework(
    worker_self_assignment_context,
):
    context = worker_self_assignment_context
    case = _create_case(
        context.db,
        status=WorkerAssignmentStatus.NEEDS_REWORK,
    )

    response = context.client.patch(
        f"{_assignment_url(case.assignment.id)}/start",
        headers=_worker_headers(case.worker),
    )

    assert response.status_code == 200
    assert response.json()["status"] == WorkerAssignmentStatus.IN_PROGRESS.value
    context.db.refresh(case.complaint)
    assert case.complaint.status is ComplaintStatus.SUBMITTED


@pytest.mark.parametrize(
    "description",
    ["", "   ", "x" * 501],
)
def test_issue_report_rejects_empty_or_excessive_description(
    worker_self_assignment_context,
    description,
):
    context = worker_self_assignment_context
    case = _create_case(context.db)

    response = context.client.patch(
        f"{_assignment_url(case.assignment.id)}/report-issue",
        json={"description": description},
        headers=_worker_headers(case.worker),
    )

    assert response.status_code == 422
    context.db.refresh(case.assignment)
    assert case.assignment.status is WorkerAssignmentStatus.ASSIGNED
    assert case.assignment.issue_description is None


def test_historical_assignment_cannot_be_modified(
    worker_self_assignment_context,
):
    context = worker_self_assignment_context
    case = _create_case(
        context.db,
        is_current=False,
        status=WorkerAssignmentStatus.ASSIGNED,
    )

    response = context.client.patch(
        f"{_assignment_url(case.assignment.id)}/accept",
        headers=_worker_headers(case.worker),
    )

    assert response.status_code == 409
    context.db.refresh(case.assignment)
    assert case.assignment.status is WorkerAssignmentStatus.ASSIGNED


def test_concurrent_accept_attempts_only_transition_once(test_engine):
    with Session(test_engine) as setup:
        case = _create_case(setup)
        setup.commit()
        case_data = SimpleNamespace(
            assignment_id=case.assignment.id,
            worker_id=case.worker.id,
            token_version=case.worker.token_version,
            admin_id=case.admin.id,
            complaint_id=case.complaint.id,
            message_id=case.message.id,
            user_id=case.user.id,
            mapping_id=case.mapping.id,
            category_id=case.category.id,
            department_id=case.department.id,
        )

    barrier = Barrier(2)

    def accept_concurrently():
        with Session(test_engine) as db:
            barrier.wait(timeout=10)
            try:
                accept_worker_assignment(
                    db,
                    worker_id=case_data.worker_id,
                    expected_token_version=case_data.token_version,
                    assignment_id=case_data.assignment_id,
                )
                return "accepted"
            except HTTPException as error:
                return error.status_code

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: accept_concurrently(), range(2)))

        assert results.count("accepted") == 1
        assert results.count(409) == 1
        with Session(test_engine) as verify:
            assignment = verify.scalar(
                select(WorkerAssignment).where(
                    WorkerAssignment.id == case_data.assignment_id
                )
            )
            assert assignment.status is WorkerAssignmentStatus.ACCEPTED
            assert assignment.accepted_at is not None
    finally:
        _cleanup_case(test_engine, case_data)


def _attachment_upload_content(mime_type):
    if mime_type == "application/pdf":
        return b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
    if mime_type == "image/jpeg":
        return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
    if mime_type == "image/png":
        return (
            b"\x89PNG\r\n\x1a\n"
            + b"\x00\x00\x00\rIHDR"
            + b"\x00" * 13
            + b"\x00" * 4
            + b"\x00\x00\x00\x04IDATdata"
            + b"\x00" * 4
            + b"\x00\x00\x00\x00IEND\xaeB`\x82"
        )
    webp_chunk = b"VP8 " + (4).to_bytes(4, "little") + b"DATA"
    return (
        b"RIFF"
        + (4 + len(webp_chunk)).to_bytes(4, "little")
        + b"WEBP"
        + webp_chunk
    )


class MockWorkerAttachmentStorage:
    def __init__(self, *, upload_error=None, delete_error=None):
        self.upload_error = upload_error
        self.delete_error = delete_error
        self.uploads = []
        self.deletions = []

    async def upload(self, storage_key, content, *, content_type):
        if self.upload_error is not None:
            raise self.upload_error
        self.uploads.append((storage_key, content, content_type))
        return SupabaseUploadResult(
            storage_key=storage_key,
            bucket="private-worker-files",
        )

    async def delete(self, storage_key):
        self.deletions.append(storage_key)
        if self.delete_error is not None:
            raise self.delete_error


def _mock_worker_attachment_storage(
    monkeypatch,
    *,
    upload_error=None,
    delete_error=None,
):
    storage = MockWorkerAttachmentStorage(
        upload_error=upload_error,
        delete_error=delete_error,
    )
    monkeypatch.setattr(
        worker_assignment_attachment_service,
        "get_supabase_storage_service",
        lambda: storage,
    )
    return storage


@pytest.mark.parametrize(
    ("filename", "claimed_mime_type", "actual_mime_type"),
    [
        ("report.pdf", "text/plain", "application/pdf"),
        ("photo.jpg", "application/pdf", "image/jpeg"),
        ("image.png", "text/plain", "image/png"),
        ("photo.webp", "image/png", "image/webp"),
    ],
)
def test_worker_can_upload_supported_assignment_attachments(
    worker_self_assignment_context,
    monkeypatch,
    filename,
    claimed_mime_type,
    actual_mime_type,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, status=WorkerAssignmentStatus.ACCEPTED)
    content = _attachment_upload_content(actual_mime_type)
    storage = _mock_worker_attachment_storage(monkeypatch)

    response = context.client.post(
        f"{_assignment_url(case.assignment.id)}/attachments",
        headers=_worker_headers(case.worker),
        files={"file": (filename, content, claimed_mime_type)},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["assignment_id"] == str(case.assignment.id)
    assert body["uploader_worker_id"] == str(case.worker.id)
    assert body["original_filename"] == filename
    assert body["mime_type"] == actual_mime_type
    assert body["file_size_bytes"] == len(content)
    assert "storage_key" not in body
    assert "bucket" not in body
    assert len(storage.uploads) == 1
    storage_key, uploaded_content, uploaded_mime_type = storage.uploads[0]
    assert storage_key.startswith(f"worker/{case.assignment.id}/")
    assert uploaded_content == content
    assert uploaded_mime_type == actual_mime_type

    attachment = context.db.get(
        WorkerAssignmentAttachment,
        UUID(body["id"]),
    )
    assert attachment is not None
    assert attachment.assignment_id == case.assignment.id
    assert attachment.uploader_worker_id == case.worker.id
    assert attachment.storage_key == storage_key


def test_worker_attachment_upload_is_assignment_scoped_and_authenticated(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, status=WorkerAssignmentStatus.ACCEPTED)
    other_case = _create_case(context.db, status=WorkerAssignmentStatus.ACCEPTED)
    storage = _mock_worker_attachment_storage(monkeypatch)
    upload = {
        "file": (
            "report.pdf",
            _attachment_upload_content("application/pdf"),
            "application/pdf",
        )
    }

    wrong_worker = context.client.post(
        f"{_assignment_url(case.assignment.id)}/attachments",
        headers=_worker_headers(other_case.worker),
        files=upload,
    )
    anonymous = context.client.post(
        f"{_assignment_url(case.assignment.id)}/attachments",
        files=upload,
    )

    assert wrong_worker.status_code == 404
    assert anonymous.status_code == 401
    assert storage.uploads == []


def test_worker_attachment_upload_rejects_invalid_assignment_state(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, status=WorkerAssignmentStatus.ASSIGNED)
    storage = _mock_worker_attachment_storage(monkeypatch)

    response = context.client.post(
        f"{_assignment_url(case.assignment.id)}/attachments",
        headers=_worker_headers(case.worker),
        files={
            "file": (
                "report.pdf",
                _attachment_upload_content("application/pdf"),
                "application/pdf",
            )
        },
    )

    assert response.status_code == 409
    assert storage.uploads == []


def test_worker_attachment_upload_rejects_unsupported_content(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, status=WorkerAssignmentStatus.ACCEPTED)
    storage = _mock_worker_attachment_storage(monkeypatch)

    response = context.client.post(
        f"{_assignment_url(case.assignment.id)}/attachments",
        headers=_worker_headers(case.worker),
        files={
            "file": (
                "document.pdf",
                b"not actually a PDF",
                "application/pdf",
            )
        },
    )

    assert response.status_code == 415
    assert storage.uploads == []


def test_worker_attachment_upload_rejects_files_over_10_mib(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, status=WorkerAssignmentStatus.ACCEPTED)
    storage = _mock_worker_attachment_storage(monkeypatch)
    oversized_content = (
        b"%PDF-1.7"
        + b"x"
        * (worker_assignment_attachment_service.MAX_WORKER_ATTACHMENT_SIZE_BYTES + 1 - 8)
    )

    response = context.client.post(
        f"{_assignment_url(case.assignment.id)}/attachments",
        headers=_worker_headers(case.worker),
        files={
            "file": (
                "large.pdf",
                oversized_content,
                "application/pdf",
            )
        },
    )

    assert response.status_code == 413
    assert storage.uploads == []


def test_worker_attachment_upload_reports_storage_failure(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, status=WorkerAssignmentStatus.IN_PROGRESS)
    storage = _mock_worker_attachment_storage(
        monkeypatch,
        upload_error=SupabaseStorageHTTPError(503),
    )

    response = context.client.post(
        f"{_assignment_url(case.assignment.id)}/attachments",
        headers=_worker_headers(case.worker),
        files={
            "file": (
                "report.pdf",
                _attachment_upload_content("application/pdf"),
                "application/pdf",
            )
        },
    )

    assert response.status_code == 502
    assert storage.uploads == []
    assert (
        context.db.query(WorkerAssignmentAttachment)
        .filter_by(assignment_id=case.assignment.id)
        .count()
        == 0
    )


def test_worker_attachment_persistence_failure_deletes_uploaded_object(
    worker_self_assignment_context,
    monkeypatch,
):
    context = worker_self_assignment_context
    case = _create_case(context.db, status=WorkerAssignmentStatus.IN_PROGRESS)
    storage = _mock_worker_attachment_storage(monkeypatch)

    def fail_commit():
        raise RuntimeError("simulated metadata persistence failure")

    monkeypatch.setattr(context.db, "commit", fail_commit)
    response = context.client.post(
        f"{_assignment_url(case.assignment.id)}/attachments",
        headers=_worker_headers(case.worker),
        files={
            "file": (
                "report.pdf",
                _attachment_upload_content("application/pdf"),
                "application/pdf",
            )
        },
    )

    assert response.status_code == 500
    assert len(storage.uploads) == 1
    assert storage.deletions == [storage.uploads[0][0]]
    assert (
        context.db.query(WorkerAssignmentAttachment)
        .filter_by(assignment_id=case.assignment.id)
        .count()
        == 0
    )
