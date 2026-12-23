from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core import jwt as jwt_module
from app.core.jwt import create_access_token
from app.db.session import get_db
from app.main import app
from app.models.admin import Admin, AdminRole
from app.models.complaint import Complaint, ComplaintStatus, ConversationState
from app.models.complaint_category import ComplaintCategory
from app.models.complaint_routing_history import (
    AssignmentSource,
    ComplaintRoutingHistory,
)
from app.models.department import Department
from app.models.department_category import DepartmentCategory
from app.models.department_membership import DepartmentMembership
from app.models.user import User
from app.services.admin_complaints_service import assign_complaint_admin


@pytest.fixture
def assignment_client(db_session, monkeypatch):
    settings = SimpleNamespace(
        jwt_secret_key="test-assignment-secret-value-32-bytes",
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
    is_active=True,
):
    admin = Admin(
        name=f"Assignment Admin {uuid4()}",
        email=f"assignment-{uuid4()}@example.com",
        password_hash="assignment-test-password-hash",
        role=role,
        is_active=is_active,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _create_department(db_session, *, is_active=True):
    department = Department(
        name=f"Assignment Department {uuid4()}",
        is_active=is_active,
    )
    db_session.add(department)
    db_session.flush()
    return department


def _create_category(db_session):
    category = ComplaintCategory(
        name=f"Assignment Category {uuid4()}",
        slug=f"assignment-category-{uuid4()}",
    )
    db_session.add(category)
    db_session.flush()
    return category


def _create_classified_complaint(
    db_session,
    department,
    category,
    *,
    status=ComplaintStatus.SUBMITTED,
    assigned_admin=None,
):
    user = User(whatsapp_number=f"91{uuid4().int % 10**10:010d}")
    db_session.add(user)
    db_session.flush()
    complaint = Complaint(
        user_id=user.id,
        complaint_number=f"CMP-ASSIGN-{uuid4().hex[:12]}",
        department_id=department.id,
        category_id=category.id,
        assigned_admin_id=assigned_admin.id if assigned_admin else None,
        status=status,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()
    return complaint


def _create_membership(
    db_session,
    department,
    admin,
    *,
    is_active=True,
):
    membership = DepartmentMembership(
        department_id=department.id,
        admin_id=admin.id,
        is_active=is_active,
    )
    db_session.add(membership)
    db_session.flush()
    return membership


def _request_assignment(client, actor, complaint_id, admin_id):
    return client.patch(
        f"/api/admin/complaints/{complaint_id}/assignment",
        json={"admin_id": str(admin_id)},
        headers={
            "Authorization": (
                f"Bearer {create_access_token(str(actor.id), actor.token_version)}"
            )
        },
    )


def _history_for(db_session, complaint):
    return db_session.scalars(
        select(ComplaintRoutingHistory).where(
            ComplaintRoutingHistory.complaint_id == complaint.id
        )
    ).all()


def _setup_assignable_complaint(
    db_session,
    *,
    status=ComplaintStatus.SUBMITTED,
    assigned_admin=None,
    department_active=True,
):
    department = _create_department(
        db_session,
        is_active=department_active,
    )
    category = _create_category(db_session)
    db_session.add(
        DepartmentCategory(
            department_id=department.id,
            category_id=category.id,
        )
    )
    db_session.flush()
    complaint = _create_classified_complaint(
        db_session,
        department,
        category,
        status=status,
        assigned_admin=assigned_admin,
    )
    return department, category, complaint


def test_super_admin_assigns_eligible_admin_and_records_routing_history(
    assignment_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target_admin = _create_admin(db_session)
    department, category, complaint = _setup_assignable_complaint(db_session)
    _create_membership(db_session, department, target_admin)

    response = _request_assignment(
        assignment_client,
        actor,
        complaint.id,
        target_admin.id,
    )

    assert response.status_code == 200
    assert response.json() == {
        "id": str(complaint.id),
        "complaint_number": complaint.complaint_number,
        "department_id": str(department.id),
        "category_id": str(category.id),
        "assigned_admin_id": str(target_admin.id),
        "status": ComplaintStatus.SUBMITTED.value,
    }
    db_session.refresh(complaint)
    assert complaint.assigned_admin_id == target_admin.id
    assert complaint.department_id == department.id
    assert complaint.category_id == category.id
    assert complaint.status is ComplaintStatus.SUBMITTED

    history = _history_for(db_session, complaint)
    assert len(history) == 1
    assert history[0].old_department_id == department.id
    assert history[0].new_department_id == department.id
    assert history[0].old_category_id == category.id
    assert history[0].new_category_id == category.id
    assert history[0].old_assigned_admin_id is None
    assert history[0].new_assigned_admin_id == target_admin.id
    assert history[0].changed_by_admin_id == actor.id
    assert history[0].assignment_source is AssignmentSource.MANUAL
    assert history[0].created_at is not None


def test_super_admin_reassigns_and_records_previous_and_new_admin(
    assignment_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    previous_admin = _create_admin(db_session)
    target_admin = _create_admin(db_session)
    department, category, complaint = _setup_assignable_complaint(
        db_session,
        status=ComplaintStatus.UNDER_REVIEW,
    )
    _create_membership(db_session, department, previous_admin)
    _create_membership(db_session, department, target_admin)
    complaint.assigned_admin_id = previous_admin.id
    db_session.flush()

    response = _request_assignment(
        assignment_client,
        actor,
        complaint.id,
        target_admin.id,
    )

    assert response.status_code == 200
    assert response.json()["assigned_admin_id"] == str(target_admin.id)
    assert response.json()["status"] == ComplaintStatus.UNDER_REVIEW.value
    db_session.refresh(complaint)
    assert complaint.assigned_admin_id == target_admin.id
    assert complaint.department_id == department.id
    assert complaint.category_id == category.id
    assert complaint.status is ComplaintStatus.UNDER_REVIEW
    history = _history_for(db_session, complaint)
    assert len(history) == 1
    assert history[0].old_assigned_admin_id == previous_admin.id
    assert history[0].new_assigned_admin_id == target_admin.id
    assert history[0].changed_by_admin_id == actor.id


def test_repeated_assignment_returns_current_assignment_without_new_history(
    assignment_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target_admin = _create_admin(db_session)
    department, category, complaint = _setup_assignable_complaint(db_session)
    _create_membership(db_session, department, target_admin)
    complaint.assigned_admin_id = target_admin.id
    db_session.flush()

    response = _request_assignment(
        assignment_client,
        actor,
        complaint.id,
        target_admin.id,
    )

    assert response.status_code == 200
    assert response.json()["department_id"] == str(department.id)
    assert response.json()["category_id"] == str(category.id)
    assert response.json()["assigned_admin_id"] == str(target_admin.id)
    assert _history_for(db_session, complaint) == []


def test_regular_admin_cannot_assign_complaints(
    assignment_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.ADMIN)
    target_admin = _create_admin(db_session)
    department, _, complaint = _setup_assignable_complaint(db_session)
    _create_membership(db_session, department, target_admin)

    response = _request_assignment(
        assignment_client,
        actor,
        complaint.id,
        target_admin.id,
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "You do not have permission to perform this action"
    )
    assert _history_for(db_session, complaint) == []


def test_assignment_rejects_nonexistent_complaint(
    assignment_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target_admin = _create_admin(db_session)

    response = _request_assignment(
        assignment_client,
        actor,
        uuid4(),
        target_admin.id,
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Complaint not found"


def test_assignment_rejects_unclassified_complaint(
    assignment_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target_admin = _create_admin(db_session)
    user = User(whatsapp_number=f"91{uuid4().int % 10**10:010d}")
    db_session.add(user)
    db_session.flush()
    complaint = Complaint(
        user_id=user.id,
        complaint_number=f"CMP-ASSIGN-{uuid4().hex[:12]}",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()

    response = _request_assignment(
        assignment_client,
        actor,
        complaint.id,
        target_admin.id,
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Complaint must be classified before it can be assigned"
    )
    assert _history_for(db_session, complaint) == []


@pytest.mark.parametrize(
    ("target_kind", "expected_status", "expected_detail"),
    [
        ("missing", 404, "Admin not found"),
        (
            "super-admin",
            422,
            "Only regular Admin accounts can be assigned complaints",
        ),
        (
            "inactive",
            409,
            "Inactive Admin accounts cannot be assigned complaints",
        ),
        (
            "no-membership",
            422,
            "The Admin must have an active membership in the complaint department",
        ),
        (
            "inactive-membership",
            422,
            "The Admin must have an active membership in the complaint department",
        ),
    ],
)
def test_assignment_rejects_ineligible_target_admin(
    assignment_client,
    db_session,
    target_kind,
    expected_status,
    expected_detail,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department, _, complaint = _setup_assignable_complaint(db_session)
    if target_kind == "missing":
        target_id = uuid4()
    else:
        target = _create_admin(
            db_session,
            role=(
                AdminRole.SUPER_ADMIN
                if target_kind == "super-admin"
                else AdminRole.ADMIN
            ),
            is_active=target_kind != "inactive",
        )
        target_id = target.id
        if target_kind in ("inactive-membership", "inactive"):
            _create_membership(
                db_session,
                department,
                target,
                is_active=False,
            )

    response = _request_assignment(
        assignment_client,
        actor,
        complaint.id,
        target_id,
    )

    assert response.status_code == expected_status
    assert response.json()["detail"] == expected_detail
    assert complaint.assigned_admin_id is None
    assert _history_for(db_session, complaint) == []


def test_assignment_rejects_inactive_department(
    assignment_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(db_session)
    department, _, complaint = _setup_assignable_complaint(
        db_session,
        department_active=False,
    )
    _create_membership(db_session, department, target)

    response = _request_assignment(
        assignment_client,
        actor,
        complaint.id,
        target.id,
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Cannot assign a complaint in an inactive department"
    )
    assert _history_for(db_session, complaint) == []


@pytest.mark.parametrize(
    "complaint_status",
    [
        ComplaintStatus.DRAFT,
        ComplaintStatus.RESOLVED,
        ComplaintStatus.REJECTED,
        ComplaintStatus.ABANDONED,
    ],
)
def test_assignment_rejects_ineligible_lifecycle_status(
    assignment_client,
    db_session,
    complaint_status,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(db_session)
    department, _, complaint = _setup_assignable_complaint(
        db_session,
        status=complaint_status,
    )
    _create_membership(db_session, department, target)

    response = _request_assignment(
        assignment_client,
        actor,
        complaint.id,
        target.id,
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Complaint cannot be assigned in its current status"
    )
    assert _history_for(db_session, complaint) == []


def test_assignment_commit_failure_rolls_back_complaint_and_history(
    db_session,
    monkeypatch,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(db_session)
    department, _, complaint = _setup_assignable_complaint(db_session)
    _create_membership(db_session, department, target)
    complaint_id = complaint.id
    db_session.commit()

    def fail_commit_after_flush():
        db_session.flush()
        raise RuntimeError("simulated assignment commit failure")

    monkeypatch.setattr(db_session, "commit", fail_commit_after_flush)

    with pytest.raises(RuntimeError, match="simulated assignment commit failure"):
        assign_complaint_admin(
            db_session,
            complaint_id=complaint_id,
            admin_id=target.id,
            changed_by_admin_id=actor.id,
        )

    db_session.expire_all()
    persisted = db_session.get(Complaint, complaint_id)
    assert persisted is not None
    assert persisted.assigned_admin_id is None
    assert _history_for(db_session, persisted) == []


def test_concurrent_assignments_keep_current_record_and_history_consistent(
    test_engine,
):
    with Session(test_engine) as setup:
        actor = _create_admin(setup, role=AdminRole.SUPER_ADMIN)
        first_admin = _create_admin(setup)
        second_admin = _create_admin(setup)
        department, _, complaint = _setup_assignable_complaint(setup)
        _create_membership(setup, department, first_admin)
        _create_membership(setup, department, second_admin)
        setup.commit()

        actor_id = actor.id
        complaint_id = complaint.id
        user_id = complaint.user_id
        first_admin_id = first_admin.id
        second_admin_id = second_admin.id
        department_id = department.id
        category_id = complaint.category_id

    barrier = Barrier(2)

    def assign_concurrently(target_admin_id):
        with Session(test_engine) as session:
            barrier.wait(timeout=10)
            return assign_complaint_admin(
                session,
                complaint_id=complaint_id,
                admin_id=target_admin_id,
                changed_by_admin_id=actor_id,
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(
                executor.map(
                    assign_concurrently,
                    [first_admin_id, second_admin_id],
                )
            )

        assert {result.assigned_admin_id for result in results} == {
            first_admin_id,
            second_admin_id,
        }
        with Session(test_engine) as verify:
            persisted = verify.get(Complaint, complaint_id)
            histories = list(
                verify.scalars(
                    select(ComplaintRoutingHistory).where(
                        ComplaintRoutingHistory.complaint_id == complaint_id
                    )
                )
            )
            assert persisted is not None
            assert len(histories) == 2
            initial_history = next(
                history
                for history in histories
                if history.old_assigned_admin_id is None
            )
            reassignment_history = next(
                history
                for history in histories
                if history.old_assigned_admin_id is not None
            )
            assert (
                reassignment_history.old_assigned_admin_id
                == initial_history.new_assigned_admin_id
            )
            assert (
                reassignment_history.new_assigned_admin_id
                == persisted.assigned_admin_id
            )
            assert persisted.department_id == department_id
            assert persisted.category_id == category_id
            assert all(
                history.changed_by_admin_id == actor_id
                and history.assignment_source is AssignmentSource.MANUAL
                for history in histories
            )
    finally:
        with Session(test_engine) as cleanup:
            cleanup.execute(
                delete(ComplaintRoutingHistory).where(
                    ComplaintRoutingHistory.complaint_id == complaint_id
                )
            )
            cleanup.execute(
                delete(Complaint).where(Complaint.id == complaint_id)
            )
            cleanup.execute(
                delete(DepartmentMembership).where(
                    DepartmentMembership.department_id == department_id
                )
            )
            cleanup.execute(
                delete(DepartmentCategory).where(
                    DepartmentCategory.department_id == department_id
                )
            )
            cleanup.execute(
                delete(Department).where(Department.id == department_id)
            )
            cleanup.execute(
                delete(ComplaintCategory).where(
                    ComplaintCategory.id == category_id
                )
            )
            cleanup.execute(delete(User).where(User.id == user_id))
            cleanup.execute(
                delete(Admin).where(
                    Admin.id.in_(
                        [actor_id, first_admin_id, second_admin_id]
                    )
                )
            )
            cleanup.commit()
