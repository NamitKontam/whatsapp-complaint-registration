from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from threading import Barrier
from time import monotonic
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text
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
from app.services import (
    admin_complaint_distribution_service,
    admin_complaints_service,
)
from app.services.admin_complaint_distribution_service import (
    distribute_department_complaints,
)
from app.services.admin_complaints_service import assign_complaint_admin


def _wait_for_advisory_wait(test_engine, application_name):
    deadline = monotonic() + 10
    with Session(test_engine) as observer:
        while monotonic() < deadline:
            waiting = observer.scalar(
                text(
                    "SELECT EXISTS ("
                    "SELECT 1 FROM pg_stat_activity "
                    "WHERE application_name = :application_name "
                    "AND wait_event_type = 'Lock' "
                    "AND wait_event = 'advisory')"
                ),
                {"application_name": application_name},
            )
            if waiting:
                return
    pytest.fail(
        f"Database session {application_name!r} did not wait for advisory lock"
    )


@pytest.fixture
def distribution_client(db_session, monkeypatch):
    settings = SimpleNamespace(
        jwt_secret_key="test-distribution-secret-value-32-bytes",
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
    admin_id=None,
):
    admin = Admin(
        id=admin_id or uuid4(),
        name=f"Distribution Admin {uuid4()}",
        email=f"distribution-{uuid4()}@example.com",
        password_hash="distribution-test-password-hash",
        role=role,
        is_active=is_active,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _create_department(db_session, *, is_active=True):
    department = Department(
        name=f"Distribution Department {uuid4()}",
        is_active=is_active,
    )
    db_session.add(department)
    db_session.flush()
    return department


def _create_category(db_session, *, is_active=True):
    category = ComplaintCategory(
        name=f"Distribution Category {uuid4()}",
        slug=f"distribution-category-{uuid4()}",
        is_active=is_active,
    )
    db_session.add(category)
    db_session.flush()
    return category


def _create_mapping(
    db_session,
    department,
    category,
    *,
    is_active=True,
):
    mapping = DepartmentCategory(
        department_id=department.id,
        category_id=category.id,
        is_active=is_active,
    )
    db_session.add(mapping)
    db_session.flush()
    return mapping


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


def _create_complaint(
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
        complaint_number=f"CMP-DISTRIBUTE-{uuid4().hex[:12]}",
        department_id=department.id,
        category_id=category.id,
        assigned_admin_id=assigned_admin.id if assigned_admin else None,
        status=status,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()
    return complaint


def _create_unclassified_complaint(db_session, *, status):
    user = User(whatsapp_number=f"91{uuid4().int % 10**10:010d}")
    db_session.add(user)
    db_session.flush()
    complaint = Complaint(
        user_id=user.id,
        complaint_number=f"CMP-UNCLASSIFIED-{uuid4().hex[:10]}",
        status=status,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()
    return complaint


def _request_distribution(client, admin, department_id):
    return client.post(
        f"/api/admin/departments/{department_id}/distribute-complaints",
        headers={
            "Authorization": (
                f"Bearer {create_access_token(str(admin.id), admin.token_version)}"
            )
        },
    )


def _history_for(db_session, complaint):
    return db_session.scalars(
        select(ComplaintRoutingHistory).where(
            ComplaintRoutingHistory.complaint_id == complaint.id
        )
    ).all()


def _assert_auto_history(history, *, department_id, category_id, actor_id, admin_id):
    assert history.old_department_id == department_id
    assert history.new_department_id == department_id
    assert history.old_category_id == category_id
    assert history.new_category_id == category_id
    assert history.old_assigned_admin_id is None
    assert history.new_assigned_admin_id == admin_id
    assert history.changed_by_admin_id == actor_id
    assert history.assignment_source is AssignmentSource.AUTOMATIC
    assert history.created_at is not None


def test_super_admin_distributes_eligible_complaints_and_records_history(
    distribution_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    first_admin = _create_admin(db_session)
    second_admin = _create_admin(db_session)
    _create_membership(db_session, department, first_admin)
    _create_membership(db_session, department, second_admin)
    complaints = [
        _create_complaint(db_session, department, category)
        for _ in range(3)
    ]

    response = _request_distribution(
        distribution_client,
        actor,
        department.id,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["department_id"] == str(department.id)
    assert body["assigned_count"] == 3
    assert body["eligible_unassigned_complaints_processed"] == 3
    assert body["eligible_admin_count"] == 2
    assert body["unassigned_complaint_count"] == 0
    assert body["unassigned_due_to_no_eligible_admin"] is False
    assert len(body["assignments"]) == 3
    assignment_by_complaint = {
        item["complaint_id"]: item["assigned_admin_id"]
        for item in body["assignments"]
    }
    for complaint in complaints:
        db_session.refresh(complaint)
        assert complaint.assigned_admin_id == UUID(
            assignment_by_complaint[str(complaint.id)]
        )
        history = _history_for(db_session, complaint)
        assert len(history) == 1
        _assert_auto_history(
            history[0],
            department_id=department.id,
            category_id=category.id,
            actor_id=actor.id,
            admin_id=complaint.assigned_admin_id,
        )


def test_regular_admin_cannot_distribute_complaints(
    distribution_client,
    db_session,
):
    actor = _create_admin(db_session)
    department = _create_department(db_session)

    response = _request_distribution(
        distribution_client,
        actor,
        department.id,
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "You do not have permission to perform this action"
    )


def test_distribution_rejects_nonexistent_and_inactive_departments(
    distribution_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    db_session.commit()
    missing = _request_distribution(
        distribution_client,
        actor,
        uuid4(),
    )
    assert missing.status_code == 404

    inactive_department = _create_department(db_session, is_active=False)
    db_session.commit()
    inactive = _request_distribution(
        distribution_client,
        actor,
        inactive_department.id,
    )

    assert missing.json()["detail"] == "Department not found"
    assert inactive.status_code == 409
    assert inactive.json()["detail"] == (
        "Cannot distribute complaints in an inactive department"
    )


def test_distribution_filters_department_assignment_and_lifecycle(
    distribution_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    other_department = _create_department(db_session)
    category = _create_category(db_session)
    inactive_category = _create_category(db_session, is_active=False)
    inactive_mapping_category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    _create_mapping(db_session, department, inactive_category)
    _create_mapping(
        db_session,
        department,
        inactive_mapping_category,
        is_active=False,
    )
    _create_mapping(db_session, other_department, category)
    admin = _create_admin(db_session)
    _create_membership(db_session, department, admin)

    eligible = [
        _create_complaint(
            db_session,
            department,
            category,
            status=status,
        )
        for status in (
            ComplaintStatus.SUBMITTED,
            ComplaintStatus.UNDER_REVIEW,
        )
    ]
    preassigned = _create_complaint(
        db_session,
        department,
        category,
        assigned_admin=admin,
    )
    other_department_complaint = _create_complaint(
        db_session,
        other_department,
        category,
    )
    inactive_category_complaint = _create_complaint(
        db_session,
        department,
        inactive_category,
    )
    inactive_mapping_complaint = _create_complaint(
        db_session,
        department,
        inactive_mapping_category,
    )
    excluded = [
        _create_complaint(
            db_session,
            department,
            category,
            status=status,
        )
        for status in (
            ComplaintStatus.RESOLVED,
            ComplaintStatus.REJECTED,
            ComplaintStatus.DRAFT,
            ComplaintStatus.ABANDONED,
        )
    ]
    unclassified = _create_unclassified_complaint(
        db_session,
        status=ComplaintStatus.SUBMITTED,
    )

    response = _request_distribution(
        distribution_client,
        actor,
        department.id,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["assigned_count"] == 2
    assert body["eligible_unassigned_complaints_processed"] == 2
    assigned_ids = {item["complaint_id"] for item in body["assignments"]}
    assert assigned_ids == {str(item.id) for item in eligible}
    for complaint in [
        preassigned,
        other_department_complaint,
        inactive_category_complaint,
        inactive_mapping_complaint,
        *excluded,
        unclassified,
    ]:
        db_session.refresh(complaint)
        assert complaint.assigned_admin_id == (
            admin.id if complaint is preassigned else None
        )
        if complaint is not preassigned:
            assert _history_for(db_session, complaint) == []


def test_classification_assignment_and_distribution_api_workflow_is_idempotent(
    distribution_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    assigned_admin = _create_admin(db_session)
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    _create_membership(db_session, department, assigned_admin)
    manually_routed = _create_unclassified_complaint(
        db_session,
        status=ComplaintStatus.SUBMITTED,
    )
    automatically_routed = _create_complaint(
        db_session,
        department,
        category,
        status=ComplaintStatus.UNDER_REVIEW,
    )
    headers = {
        "Authorization": (
            f"Bearer {create_access_token(str(actor.id), actor.token_version)}"
        )
    }

    classification_payload = {
        "department_id": str(department.id),
        "category_id": str(category.id),
    }
    classification_url = (
        f"/api/admin/complaints/{manually_routed.id}/classification"
    )
    classification = distribution_client.patch(
        classification_url,
        json=classification_payload,
        headers=headers,
    )
    repeated_classification = distribution_client.patch(
        classification_url,
        json=classification_payload,
        headers=headers,
    )

    assert classification.status_code == 200
    assert repeated_classification.status_code == 200
    assert repeated_classification.json() == classification.json()
    assert classification.json()["status"] == ComplaintStatus.SUBMITTED.value
    db_session.refresh(manually_routed)
    assert manually_routed.department_id == department.id
    assert manually_routed.category_id == category.id
    assert manually_routed.assigned_admin_id is None
    assert manually_routed.status is ComplaintStatus.SUBMITTED
    classification_history = _history_for(db_session, manually_routed)
    assert len(classification_history) == 1
    assert classification_history[0].old_department_id is None
    assert classification_history[0].new_department_id == department.id
    assert classification_history[0].old_category_id is None
    assert classification_history[0].new_category_id == category.id
    assert classification_history[0].changed_by_admin_id == actor.id
    assert (
        classification_history[0].assignment_source
        is AssignmentSource.MANUAL
    )

    assignment_url = f"/api/admin/complaints/{manually_routed.id}/assignment"
    assignment_payload = {"admin_id": str(assigned_admin.id)}
    assignment = distribution_client.patch(
        assignment_url,
        json=assignment_payload,
        headers=headers,
    )
    repeated_assignment = distribution_client.patch(
        assignment_url,
        json=assignment_payload,
        headers=headers,
    )

    assert assignment.status_code == 200
    assert repeated_assignment.status_code == 200
    assert repeated_assignment.json() == assignment.json()
    assert assignment.json()["status"] == ComplaintStatus.SUBMITTED.value
    db_session.refresh(manually_routed)
    assert manually_routed.department_id == department.id
    assert manually_routed.category_id == category.id
    assert manually_routed.assigned_admin_id == assigned_admin.id
    assert manually_routed.status is ComplaintStatus.SUBMITTED
    manual_history = _history_for(db_session, manually_routed)
    assert len(manual_history) == 2
    assignment_history = next(
        row
        for row in manual_history
        if row.new_assigned_admin_id == assigned_admin.id
    )
    assert assignment_history.old_department_id == department.id
    assert assignment_history.new_department_id == department.id
    assert assignment_history.old_category_id == category.id
    assert assignment_history.new_category_id == category.id
    assert assignment_history.old_assigned_admin_id is None
    assert assignment_history.new_assigned_admin_id == assigned_admin.id
    assert assignment_history.changed_by_admin_id == actor.id
    assert assignment_history.assignment_source is AssignmentSource.MANUAL

    distribution = _request_distribution(
        distribution_client,
        actor,
        department.id,
    )

    assert distribution.status_code == 200
    distribution_body = distribution.json()
    assert distribution_body["department_id"] == str(department.id)
    assert distribution_body["assigned_count"] == 1
    assert distribution_body["eligible_unassigned_complaints_processed"] == 1
    assert distribution_body["eligible_admin_count"] == 1
    assert distribution_body["unassigned_complaint_count"] == 0
    assert distribution_body["unassigned_due_to_no_eligible_admin"] is False
    assert distribution_body["assignments"] == [
        {
            "complaint_id": str(automatically_routed.id),
            "assigned_admin_id": str(assigned_admin.id),
        }
    ]

    db_session.refresh(manually_routed)
    db_session.refresh(automatically_routed)
    assert manually_routed.assigned_admin_id == assigned_admin.id
    assert automatically_routed.assigned_admin_id == assigned_admin.id
    assert manually_routed.status is ComplaintStatus.SUBMITTED
    assert automatically_routed.status is ComplaintStatus.UNDER_REVIEW
    assert len(_history_for(db_session, manually_routed)) == 2
    automatic_history = _history_for(db_session, automatically_routed)
    assert len(automatic_history) == 1
    _assert_auto_history(
        automatic_history[0],
        department_id=department.id,
        category_id=category.id,
        actor_id=actor.id,
        admin_id=assigned_admin.id,
    )


def test_only_active_regular_members_of_active_department_are_eligible(
    distribution_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    eligible_admin = _create_admin(db_session)
    inactive_admin = _create_admin(db_session, is_active=False)
    super_admin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    inactive_membership_admin = _create_admin(db_session)
    _create_membership(db_session, department, eligible_admin)
    _create_membership(db_session, department, inactive_admin)
    _create_membership(db_session, department, super_admin)
    _create_membership(
        db_session,
        department,
        inactive_membership_admin,
        is_active=False,
    )
    complaint = _create_complaint(db_session, department, category)

    response = _request_distribution(
        distribution_client,
        actor,
        department.id,
    )

    assert response.status_code == 200
    assert response.json()["eligible_admin_count"] == 1
    assert response.json()["assignments"] == [
        {
            "complaint_id": str(complaint.id),
            "assigned_admin_id": str(eligible_admin.id),
        }
    ]


def test_no_eligible_admins_leave_complaints_unassigned(
    distribution_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    complaints = [
        _create_complaint(db_session, department, category)
        for _ in range(2)
    ]

    response = _request_distribution(
        distribution_client,
        actor,
        department.id,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["assigned_count"] == 0
    assert body["eligible_unassigned_complaints_processed"] == 2
    assert body["eligible_admin_count"] == 0
    assert body["assignments"] == []
    assert body["unassigned_complaint_count"] == 2
    assert body["unassigned_due_to_no_eligible_admin"] is True
    for complaint in complaints:
        db_session.refresh(complaint)
        assert complaint.assigned_admin_id is None
        assert _history_for(db_session, complaint) == []


def test_distribution_uses_global_open_workload_and_updates_it_per_assignment(
    distribution_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    other_department = _create_department(db_session)
    category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    _create_mapping(db_session, other_department, category)
    admin_a = _create_admin(db_session, admin_id=UUID(int=101))
    admin_b = _create_admin(db_session, admin_id=UUID(int=102))
    admin_c = _create_admin(db_session, admin_id=UUID(int=103))
    for admin in (admin_a, admin_b, admin_c):
        _create_membership(db_session, department, admin)
        _create_membership(db_session, other_department, admin)

    workload_counts = {
        admin_a: [ComplaintStatus.SUBMITTED] * 3
        + [ComplaintStatus.RESOLVED, ComplaintStatus.REJECTED],
        admin_b: [ComplaintStatus.UNDER_REVIEW] * 5,
        admin_c: [ComplaintStatus.SUBMITTED] * 3,
    }
    for admin, statuses in workload_counts.items():
        for index, complaint_status in enumerate(statuses):
            workload_complaint = _create_complaint(
                db_session,
                other_department,
                category,
                status=complaint_status,
                assigned_admin=admin,
            )
            db_session.add(
                ComplaintRoutingHistory(
                    complaint_id=workload_complaint.id,
                    old_department_id=other_department.id,
                    new_department_id=other_department.id,
                    old_category_id=category.id,
                    new_category_id=category.id,
                    old_assigned_admin_id=None,
                    new_assigned_admin_id=admin.id,
                    changed_by_admin_id=actor.id,
                    assignment_source=(
                        AssignmentSource.MANUAL
                        if index % 2 == 0
                        else AssignmentSource.AUTOMATIC
                    ),
                )
            )
    target_complaints = [
        _create_complaint(db_session, department, category)
        for _ in range(4)
    ]
    db_session.flush()

    response = _request_distribution(
        distribution_client,
        actor,
        department.id,
    )

    assert response.status_code == 200
    results = response.json()["assignments"]
    assert [item["assigned_admin_id"] for item in results] == [
        str(admin_a.id),
        str(admin_c.id),
        str(admin_a.id),
        str(admin_c.id),
    ]
    ordered_target_complaints = sorted(
        target_complaints,
        key=lambda complaint: (complaint.created_at, complaint.id.int),
    )
    assert [item["complaint_id"] for item in results] == [
        str(complaint.id) for complaint in ordered_target_complaints
    ]


def test_repeated_distribution_does_not_overwrite_assignments_or_history(
    distribution_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    admin = _create_admin(db_session)
    _create_membership(db_session, department, admin)
    complaint = _create_complaint(db_session, department, category)

    first = _request_distribution(distribution_client, actor, department.id)
    original_admin_id = first.json()["assignments"][0]["assigned_admin_id"]
    history_before = _history_for(db_session, complaint)
    second = _request_distribution(distribution_client, actor, department.id)

    assert first.status_code == second.status_code == 200
    assert second.json()["assigned_count"] == 0
    assert second.json()["eligible_unassigned_complaints_processed"] == 0
    db_session.refresh(complaint)
    assert str(complaint.assigned_admin_id) == original_admin_id
    assert _history_for(db_session, complaint) == history_before


def test_distribution_commit_failure_rolls_back_all_assignments_and_history(
    db_session,
    monkeypatch,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    admin = _create_admin(db_session)
    _create_membership(db_session, department, admin)
    complaints = [
        _create_complaint(db_session, department, category)
        for _ in range(2)
    ]
    db_session.commit()

    def fail_commit_after_flush():
        db_session.flush()
        raise RuntimeError("simulated distribution commit failure")

    monkeypatch.setattr(db_session, "commit", fail_commit_after_flush)

    with pytest.raises(RuntimeError, match="simulated distribution commit failure"):
        distribute_department_complaints(
            db_session,
            department_id=department.id,
            changed_by_admin_id=actor.id,
        )

    db_session.expire_all()
    for complaint in complaints:
        persisted = db_session.get(Complaint, complaint.id)
        assert persisted is not None
        assert persisted.assigned_admin_id is None
        assert _history_for(db_session, persisted) == []


def test_concurrent_distributions_serialize_workload_and_history(test_engine):
    with Session(test_engine) as setup:
        actor = _create_admin(setup, role=AdminRole.SUPER_ADMIN)
        department = _create_department(setup)
        category = _create_category(setup)
        _create_mapping(setup, department, category)
        first_admin = _create_admin(setup, admin_id=UUID(int=201))
        second_admin = _create_admin(setup, admin_id=UUID(int=202))
        _create_membership(setup, department, first_admin)
        _create_membership(setup, department, second_admin)
        complaints = [
            _create_complaint(setup, department, category)
            for _ in range(4)
        ]
        setup.commit()
        department_id = department.id
        category_id = category.id
        actor_id = actor.id
        complaint_ids = [complaint.id for complaint in complaints]

    barrier = Barrier(2)

    def distribute():
        with Session(test_engine) as session:
            barrier.wait(timeout=10)
            return distribute_department_complaints(
                session,
                department_id=department_id,
                changed_by_admin_id=actor_id,
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first, second = list(executor.map(lambda _: distribute(), range(2)))

        assert first.assigned_count + second.assigned_count == 4
        assert first.eligible_unassigned_complaints_processed + (
            second.eligible_unassigned_complaints_processed
        ) == 4
        with Session(test_engine) as verify:
            histories = list(
                verify.scalars(
                    select(ComplaintRoutingHistory).where(
                        ComplaintRoutingHistory.complaint_id.in_(complaint_ids)
                    )
                )
            )
            assert len(histories) == 4
            for complaint_id in complaint_ids:
                complaint = verify.get(Complaint, complaint_id)
                complaint_history = [
                    history
                    for history in histories
                    if history.complaint_id == complaint_id
                ]
                assert complaint is not None
                assert complaint.assigned_admin_id is not None
                assert len(complaint_history) == 1
                assert (
                    complaint_history[0].new_assigned_admin_id
                    == complaint.assigned_admin_id
                )
                assert (
                    complaint_history[0].assignment_source
                    is AssignmentSource.AUTOMATIC
                )
    finally:
        with Session(test_engine) as cleanup:
            cleanup.execute(
                delete(ComplaintRoutingHistory).where(
                    ComplaintRoutingHistory.complaint_id.in_(complaint_ids)
                )
            )
            cleanup.execute(
                delete(Complaint).where(Complaint.id.in_(complaint_ids))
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
            cleanup.execute(
                delete(Admin).where(
                    Admin.id.in_([actor_id, UUID(int=201), UUID(int=202)])
                )
            )
            cleanup.commit()


def test_concurrent_manual_assignment_and_distribution_share_serialization_lock(
    test_engine,
):
    with Session(test_engine) as setup:
        actor = _create_admin(setup, role=AdminRole.SUPER_ADMIN)
        first_admin = _create_admin(setup, admin_id=UUID(int=301))
        second_admin = _create_admin(setup, admin_id=UUID(int=302))
        department = _create_department(setup)
        category = _create_category(setup)
        _create_mapping(setup, department, category)
        _create_membership(setup, department, first_admin)
        _create_membership(setup, department, second_admin)
        complaint = _create_complaint(setup, department, category)
        setup.commit()
        actor_id = actor.id
        complaint_id = complaint.id
        department_id = department.id
        category_id = category.id
        user_id = complaint.user_id

    barrier = Barrier(2)

    def manual_assign():
        with Session(test_engine) as session:
            barrier.wait(timeout=10)
            return assign_complaint_admin(
                session,
                complaint_id=complaint_id,
                admin_id=UUID(int=301),
                changed_by_admin_id=actor_id,
            )

    def auto_distribute():
        with Session(test_engine) as session:
            barrier.wait(timeout=10)
            return distribute_department_complaints(
                session,
                department_id=department_id,
                changed_by_admin_id=actor_id,
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            manual_future = executor.submit(manual_assign)
            distribution_future = executor.submit(auto_distribute)
            manual_future.result()
            distribution_future.result()

        with Session(test_engine) as verify:
            complaint = verify.get(Complaint, complaint_id)
            histories = list(
                verify.scalars(
                    select(ComplaintRoutingHistory).where(
                        ComplaintRoutingHistory.complaint_id == complaint_id
                    )
                )
            )
            assert complaint is not None
            assert complaint.assigned_admin_id in (
                UUID(int=301),
                UUID(int=302),
            )
            assert len(histories) in (1, 2)
            ordered_histories = sorted(histories, key=lambda row: row.created_at)
            for previous, current in pairwise(ordered_histories):
                assert (
                    current.old_assigned_admin_id
                    == previous.new_assigned_admin_id
                )
            assert (
                ordered_histories[-1].new_assigned_admin_id
                == complaint.assigned_admin_id
            )
            assert all(
                row.assignment_source
                in (AssignmentSource.MANUAL, AssignmentSource.AUTOMATIC)
                for row in histories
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
                    Admin.id.in_([actor_id, UUID(int=301), UUID(int=302)])
                )
            )
            cleanup.commit()


def test_manual_assignment_updates_global_workload_before_distribution(
    test_engine,
    monkeypatch,
):
    assert test_engine.dialect.name == "postgresql"
    with Session(test_engine) as setup:
        actor = _create_admin(setup, role=AdminRole.SUPER_ADMIN)
        admin_a = _create_admin(setup, admin_id=UUID(int=401))
        admin_b = _create_admin(setup, admin_id=UUID(int=402))
        manual_department = _create_department(setup)
        distribution_department = _create_department(setup)
        manual_category = _create_category(setup)
        distribution_category = _create_category(setup)
        _create_mapping(setup, manual_department, manual_category)
        _create_mapping(setup, distribution_department, distribution_category)
        _create_membership(setup, manual_department, admin_a)
        _create_membership(setup, distribution_department, admin_a)
        _create_membership(setup, distribution_department, admin_b)
        manual_complaint = _create_complaint(
            setup,
            manual_department,
            manual_category,
        )
        distribution_complaint = _create_complaint(
            setup,
            distribution_department,
            distribution_category,
        )
        setup.commit()
        actor_id = actor.id
        admin_a_id = admin_a.id
        admin_b_id = admin_b.id
        manual_department_id = manual_department.id
        manual_category_id = manual_category.id
        distribution_department_id = distribution_department.id
        distribution_category_id = distribution_category.id
        manual_complaint_id = manual_complaint.id
        distribution_complaint_id = distribution_complaint.id
        manual_user_id = manual_complaint.user_id
        distribution_user_id = distribution_complaint.user_id

    manual_lock_acquired = Barrier(2)
    release_manual = Barrier(2)
    distribution_started = Barrier(2)
    original_manual_lock = (
        admin_complaints_service.lock_complaint_routing_operations
    )

    def pause_manual_after_lock(session):
        original_manual_lock(session)
        if session.info.get("pause_after_routing_lock"):
            manual_lock_acquired.wait(timeout=10)
            release_manual.wait(timeout=10)

    monkeypatch.setattr(
        admin_complaints_service,
        "lock_complaint_routing_operations",
        pause_manual_after_lock,
    )
    application_name = f"manual-workload-test-{uuid4().hex[:12]}"

    def run_manual_assignment():
        with Session(test_engine) as session:
            session.info["pause_after_routing_lock"] = True
            return assign_complaint_admin(
                session,
                complaint_id=manual_complaint_id,
                admin_id=admin_a_id,
                changed_by_admin_id=actor_id,
            )

    def run_distribution():
        with Session(test_engine) as session:
            session.execute(
                text("SELECT set_config('application_name', :name, false)"),
                {"name": application_name},
            )
            distribution_started.wait(timeout=10)
            return distribute_department_complaints(
                session,
                department_id=distribution_department_id,
                changed_by_admin_id=actor_id,
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            manual_future = executor.submit(run_manual_assignment)
            manual_lock_acquired.wait(timeout=10)
            distribution_future = executor.submit(run_distribution)
            distribution_started.wait(timeout=10)
            _wait_for_advisory_wait(test_engine, application_name)
            release_manual.wait(timeout=10)
            manual_result = manual_future.result(timeout=10)
            distribution_result = distribution_future.result(timeout=10)

        assert manual_result.assigned_admin_id == admin_a_id
        assert distribution_result.assigned_count == 1
        assert distribution_result.assignments[0].complaint_id == (
            distribution_complaint_id
        )
        assert distribution_result.assignments[0].assigned_admin_id == admin_b_id

        with Session(test_engine) as verify:
            manual_record = verify.get(Complaint, manual_complaint_id)
            distribution_record = verify.get(
                Complaint,
                distribution_complaint_id,
            )
            manual_history = list(
                verify.scalars(
                    select(ComplaintRoutingHistory).where(
                        ComplaintRoutingHistory.complaint_id
                        == manual_complaint_id
                    )
                )
            )
            automatic_history = list(
                verify.scalars(
                    select(ComplaintRoutingHistory).where(
                        ComplaintRoutingHistory.complaint_id
                        == distribution_complaint_id
                    )
                )
            )
            assert manual_record is not None
            assert distribution_record is not None
            assert manual_record.assigned_admin_id == admin_a_id
            assert distribution_record.assigned_admin_id == admin_b_id
            assert len(manual_history) == len(automatic_history) == 1
            assert manual_history[0].old_assigned_admin_id is None
            assert manual_history[0].new_assigned_admin_id == admin_a_id
            assert manual_history[0].assignment_source is AssignmentSource.MANUAL
            _assert_auto_history(
                automatic_history[0],
                department_id=distribution_department_id,
                category_id=distribution_category_id,
                actor_id=actor_id,
                admin_id=admin_b_id,
            )
    finally:
        release_manual.abort()
        with Session(test_engine) as cleanup:
            complaint_ids = [manual_complaint_id, distribution_complaint_id]
            department_ids = [
                manual_department_id,
                distribution_department_id,
            ]
            category_ids = [manual_category_id, distribution_category_id]
            cleanup.execute(
                delete(ComplaintRoutingHistory).where(
                    ComplaintRoutingHistory.complaint_id.in_(complaint_ids)
                )
            )
            cleanup.execute(
                delete(Complaint).where(Complaint.id.in_(complaint_ids))
            )
            cleanup.execute(
                delete(DepartmentMembership).where(
                    DepartmentMembership.department_id.in_(department_ids)
                )
            )
            cleanup.execute(
                delete(DepartmentCategory).where(
                    DepartmentCategory.department_id.in_(department_ids)
                )
            )
            cleanup.execute(
                delete(Department).where(Department.id.in_(department_ids))
            )
            cleanup.execute(
                delete(ComplaintCategory).where(
                    ComplaintCategory.id.in_(category_ids)
                )
            )
            cleanup.execute(
                delete(User).where(
                    User.id.in_([manual_user_id, distribution_user_id])
                )
            )
            cleanup.execute(
                delete(Admin).where(
                    Admin.id.in_([actor_id, admin_a_id, admin_b_id])
                )
            )
            cleanup.commit()


def test_distributions_in_different_departments_share_global_lock(
    test_engine,
    monkeypatch,
):
    assert test_engine.dialect.name == "postgresql"
    with Session(test_engine) as setup:
        actor = _create_admin(setup, role=AdminRole.SUPER_ADMIN)
        admin_a = _create_admin(setup, admin_id=UUID(int=501))
        admin_b = _create_admin(setup, admin_id=UUID(int=502))
        first_department = _create_department(setup)
        second_department = _create_department(setup)
        first_category = _create_category(setup)
        second_category = _create_category(setup)
        _create_mapping(setup, first_department, first_category)
        _create_mapping(setup, second_department, second_category)
        for department in (first_department, second_department):
            _create_membership(setup, department, admin_a)
            _create_membership(setup, department, admin_b)
        first_complaint = _create_complaint(
            setup,
            first_department,
            first_category,
        )
        second_complaint = _create_complaint(
            setup,
            second_department,
            second_category,
        )
        setup.commit()
        actor_id = actor.id
        admin_a_id = admin_a.id
        admin_b_id = admin_b.id
        department_ids = [first_department.id, second_department.id]
        category_ids = [first_category.id, second_category.id]
        complaint_ids = [first_complaint.id, second_complaint.id]
        user_ids = [first_complaint.user_id, second_complaint.user_id]

    first_lock_acquired = Barrier(2)
    release_first = Barrier(2)
    second_started = Barrier(2)
    original_distribution_lock = (
        admin_complaint_distribution_service.lock_complaint_routing_operations
    )

    def pause_first_distribution(session):
        original_distribution_lock(session)
        if session.info.get("pause_after_routing_lock"):
            first_lock_acquired.wait(timeout=10)
            release_first.wait(timeout=10)

    monkeypatch.setattr(
        admin_complaint_distribution_service,
        "lock_complaint_routing_operations",
        pause_first_distribution,
    )
    application_name = f"cross-dept-distribute-{uuid4().hex[:12]}"

    def distribute(department_id, *, pause=False, wait_name=None):
        with Session(test_engine) as session:
            if wait_name:
                session.execute(
                    text(
                        "SELECT set_config('application_name', :name, false)"
                    ),
                    {"name": wait_name},
                )
            if pause:
                session.info["pause_after_routing_lock"] = True
            else:
                second_started.wait(timeout=10)
            return distribute_department_complaints(
                session,
                department_id=department_id,
                changed_by_admin_id=actor_id,
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first_future = executor.submit(
                distribute,
                department_ids[0],
                pause=True,
            )
            first_lock_acquired.wait(timeout=10)
            second_future = executor.submit(
                distribute,
                department_ids[1],
                wait_name=application_name,
            )
            second_started.wait(timeout=10)
            _wait_for_advisory_wait(test_engine, application_name)
            release_first.wait(timeout=10)
            first_result = first_future.result(timeout=10)
            second_result = second_future.result(timeout=10)

        assert first_result.assigned_count == second_result.assigned_count == 1
        assert first_result.assignments[0].complaint_id == complaint_ids[0]
        assert second_result.assignments[0].complaint_id == complaint_ids[1]
        assert {
            first_result.assignments[0].assigned_admin_id,
            second_result.assignments[0].assigned_admin_id,
        } == {admin_a_id, admin_b_id}

        with Session(test_engine) as verify:
            for index, complaint_id in enumerate(complaint_ids):
                complaint = verify.get(Complaint, complaint_id)
                history = list(
                    verify.scalars(
                        select(ComplaintRoutingHistory).where(
                            ComplaintRoutingHistory.complaint_id
                            == complaint_id
                        )
                    )
                )
                assert complaint is not None
                assert len(history) == 1
                assert history[0].new_assigned_admin_id == (
                    complaint.assigned_admin_id
                )
                _assert_auto_history(
                    history[0],
                    department_id=department_ids[index],
                    category_id=category_ids[index],
                    actor_id=actor_id,
                    admin_id=complaint.assigned_admin_id,
                )
    finally:
        release_first.abort()
        with Session(test_engine) as cleanup:
            cleanup.execute(
                delete(ComplaintRoutingHistory).where(
                    ComplaintRoutingHistory.complaint_id.in_(complaint_ids)
                )
            )
            cleanup.execute(
                delete(Complaint).where(Complaint.id.in_(complaint_ids))
            )
            cleanup.execute(
                delete(DepartmentMembership).where(
                    DepartmentMembership.department_id.in_(department_ids)
                )
            )
            cleanup.execute(
                delete(DepartmentCategory).where(
                    DepartmentCategory.department_id.in_(department_ids)
                )
            )
            cleanup.execute(
                delete(Department).where(Department.id.in_(department_ids))
            )
            cleanup.execute(
                delete(ComplaintCategory).where(
                    ComplaintCategory.id.in_(category_ids)
                )
            )
            cleanup.execute(delete(User).where(User.id.in_(user_ids)))
            cleanup.execute(
                delete(Admin).where(
                    Admin.id.in_([actor_id, admin_a_id, admin_b_id])
                )
            )
            cleanup.commit()
