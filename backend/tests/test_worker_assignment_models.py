from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.admin import Admin, AdminRole
from app.models.complaint import Complaint, ConversationState
from app.models.department import Department
from app.models.user import User
from app.models.worker import Worker
from app.models.worker_assignment import (
    WorkerAssignment,
    WorkerAssignmentStatus,
)


def _create_user(db_session):
    user = User(whatsapp_number=f"91{uuid4().int % 10**12:012d}")
    db_session.add(user)
    db_session.flush()
    return user


def _create_complaint(db_session):
    complaint = Complaint(
        user_id=_create_user(db_session).id,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()
    return complaint


def _create_department(db_session):
    department = Department(name=f"Assignment Department {uuid4()}")
    db_session.add(department)
    db_session.flush()
    return department


def _create_worker(db_session, department=None):
    department = department or _create_department(db_session)
    worker = Worker(
        name="Assignment Test Worker",
        phone_number=f"+1202555{uuid4().int % 10**4:04d}",
        department_id=department.id,
    )
    db_session.add(worker)
    db_session.flush()
    return worker


def _create_admin(db_session):
    admin = Admin(
        name="Assignment Test Admin",
        email=f"{uuid4()}@example.com",
        password_hash="assignment-test-password-hash",
        role=AdminRole.ADMIN,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _assignment_values(db_session):
    complaint = _create_complaint(db_session)
    worker = _create_worker(db_session)
    admin = _create_admin(db_session)
    return {
        "complaint_id": complaint.id,
        "worker_id": worker.id,
        "department_id": worker.department_id,
        "assigned_by_admin_id": admin.id,
    }


def test_create_worker_assignment_with_defaults(db_session):
    complaint = _create_complaint(db_session)
    worker = _create_worker(db_session)
    admin = _create_admin(db_session)
    assignment = WorkerAssignment(
        complaint_id=complaint.id,
        worker_id=worker.id,
        department_id=worker.department_id,
        assigned_by_admin_id=admin.id,
    )

    db_session.add(assignment)
    db_session.flush()
    db_session.refresh(assignment)

    assert assignment.id is not None
    assert assignment.status is WorkerAssignmentStatus.ASSIGNED
    assert assignment.is_current is True
    assert assignment.assigned_at is not None
    assert assignment.accepted_at is None
    assert assignment.started_at is None
    assert assignment.completed_at is None
    assert assignment.created_at is not None
    assert assignment.updated_at is not None


@pytest.mark.parametrize(
    "status",
    [
        WorkerAssignmentStatus.ASSIGNED,
        WorkerAssignmentStatus.ACCEPTED,
        WorkerAssignmentStatus.IN_PROGRESS,
        WorkerAssignmentStatus.WORK_COMPLETED,
        WorkerAssignmentStatus.ISSUE_REPORTED,
        WorkerAssignmentStatus.NEEDS_REWORK,
    ],
)
def test_worker_assignment_accepts_each_status(db_session, status):
    assignment = WorkerAssignment(
        **_assignment_values(db_session),
        status=status,
    )

    db_session.add(assignment)
    db_session.flush()

    assert assignment.status is status


@pytest.mark.parametrize(
    "required_field",
    [
        "complaint_id",
        "worker_id",
        "department_id",
        "assigned_by_admin_id",
    ],
)
def test_worker_assignment_requires_all_foreign_keys(
    db_session,
    required_field,
):
    values = _assignment_values(db_session)
    values[required_field] = None
    assignment = WorkerAssignment(**values)

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(assignment)
        db_session.flush()


def test_worker_assignment_relationships(db_session):
    complaint = _create_complaint(db_session)
    worker = _create_worker(db_session)
    admin = _create_admin(db_session)
    department = worker.department
    assignment = WorkerAssignment(
        complaint=complaint,
        worker=worker,
        department=department,
        assigned_by_admin=admin,
    )

    db_session.add(assignment)
    db_session.flush()

    assert assignment in complaint.worker_assignments
    assert assignment in worker.assignments
    assert assignment in admin.worker_assignments
    assert assignment.complaint is complaint
    assert assignment.worker is worker
    assert assignment.department is department
    assert assignment.assigned_by_admin is admin


@pytest.mark.parametrize(
    "foreign_key",
    [
        "complaint_id",
        "worker_id",
        "department_id",
        "assigned_by_admin_id",
    ],
)
def test_worker_assignment_rejects_unknown_foreign_keys(
    db_session,
    foreign_key,
):
    values = _assignment_values(db_session)
    values[foreign_key] = uuid4()
    assignment = WorkerAssignment(**values)

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(assignment)
        db_session.flush()


@pytest.mark.parametrize(
    ("parent_type", "parent_field"),
    [
        ("complaint", "complaint"),
        ("worker", "worker"),
        ("department", "department"),
        ("admin", "assigned_by_admin"),
    ],
)
def test_worker_assignment_restricts_parent_deletion(
    db_session,
    parent_type,
    parent_field,
):
    complaint = _create_complaint(db_session)
    worker = _create_worker(db_session)
    department = _create_department(db_session)
    admin = _create_admin(db_session)
    assignment = WorkerAssignment(
        complaint=complaint,
        worker=worker,
        department=department,
        assigned_by_admin=admin,
    )
    db_session.add(assignment)
    db_session.commit()
    assignment_id = assignment.id
    parent = {
        "complaint": complaint,
        "worker": worker,
        "department": department,
        "admin": admin,
    }[parent_type]

    db_session.delete(parent)
    with pytest.raises(IntegrityError):
        db_session.flush()

    db_session.rollback()
    assert db_session.get(WorkerAssignment, assignment_id) is not None
    assert getattr(assignment, parent_field) is not None
