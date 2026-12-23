from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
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
from app.models.user import User
from app.models.worker import Worker
from app.models.worker_assignment import (
    WorkerAssignment,
    WorkerAssignmentStatus,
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


def _create_admin(db_session):
    admin = Admin(
        name=f"Assignment Admin {uuid4()}",
        email=f"{uuid4()}@example.com",
        password_hash="worker-assignment-test-hash",
        role=AdminRole.SUPER_ADMIN,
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
    admin = _create_admin(db_session)
    db_session.add_all([department, category, user])
    db_session.flush()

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
        assigned_by_admin_id=admin.id,
        status=status,
        is_current=is_current,
        assigned_at=assigned_at,
    )
    db_session.add_all([message, assignment])
    db_session.flush()
    return SimpleNamespace(
        admin=admin,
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
