from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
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
from app.services.admin_complaints_service import classify_complaint


@pytest.fixture
def classification_client(db_session, monkeypatch):
    from types import SimpleNamespace

    settings = SimpleNamespace(
        jwt_secret_key="test-classification-secret-value-32-bytes",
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


def _create_admin(db_session, *, role=AdminRole.SUPER_ADMIN, is_active=True):
    admin = Admin(
        name=f"Classification Admin {uuid4()}",
        email=f"classification-{uuid4()}@example.com",
        password_hash="classification-test-password-hash",
        role=role,
        is_active=is_active,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _auth_headers(admin):
    token = create_access_token(str(admin.id), admin.token_version)
    return {"Authorization": f"Bearer {token}"}


def _create_department(db_session, *, is_active=True):
    department = Department(
        name=f"Classification Department {uuid4()}",
        is_active=is_active,
    )
    db_session.add(department)
    db_session.flush()
    return department


def _create_category(db_session, *, is_active=True):
    category = ComplaintCategory(
        name=f"Classification Category {uuid4()}",
        slug=f"classification-category-{uuid4()}",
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
    *,
    status=ComplaintStatus.SUBMITTED,
    department=None,
    category=None,
    assigned_admin=None,
):
    user = User(whatsapp_number=f"91{uuid4().int % 10**10:010d}")
    db_session.add(user)
    db_session.flush()
    complaint = Complaint(
        user_id=user.id,
        complaint_number=f"CMP-CLASSIFY-{uuid4().hex[:12]}",
        status=status,
        conversation_state=ConversationState.COMPLETED,
        department_id=department.id if department else None,
        category_id=category.id if category else None,
        assigned_admin_id=assigned_admin.id if assigned_admin else None,
    )
    db_session.add(complaint)
    db_session.flush()
    return complaint


def _classify(
    client,
    admin,
    complaint_id,
    department_id,
    category_id,
):
    return client.patch(
        f"/api/admin/complaints/{complaint_id}/classification",
        json={
            "department_id": str(department_id),
            "category_id": str(category_id),
        },
        headers=_auth_headers(admin),
    )


def _history_for(db_session, complaint):
    return db_session.scalars(
        select(ComplaintRoutingHistory).where(
            ComplaintRoutingHistory.complaint_id == complaint.id
        )
    ).all()


def test_super_admin_classifies_unclassified_complaint_and_records_history(
    classification_client,
    db_session,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    complaint = _create_complaint(db_session)

    response = _classify(
        classification_client,
        admin,
        complaint.id,
        department.id,
        category.id,
    )
    repeated_response = _classify(
        classification_client,
        admin,
        complaint.id,
        department.id,
        category.id,
    )

    assert response.status_code == 200
    assert repeated_response.status_code == 200
    assert repeated_response.json() == response.json()
    assert response.json() == {
        "id": str(complaint.id),
        "complaint_number": complaint.complaint_number,
        "department_id": str(department.id),
        "category_id": str(category.id),
        "assigned_admin_id": None,
        "status": ComplaintStatus.SUBMITTED.value,
    }
    db_session.refresh(complaint)
    assert complaint.department_id == department.id
    assert complaint.category_id == category.id
    assert complaint.status is ComplaintStatus.SUBMITTED

    history = _history_for(db_session, complaint)
    assert len(history) == 1
    assert history[0].old_department_id is None
    assert history[0].new_department_id == department.id
    assert history[0].old_category_id is None
    assert history[0].new_category_id == category.id
    assert history[0].old_assigned_admin_id is None
    assert history[0].new_assigned_admin_id is None
    assert history[0].changed_by_admin_id == admin.id
    assert history[0].assignment_source is AssignmentSource.MANUAL
    assert history[0].created_at is not None


def test_super_admin_reclassifies_complaint_without_changing_status(
    classification_client,
    db_session,
):
    admin = _create_admin(db_session)
    old_department = _create_department(db_session)
    new_department = _create_department(db_session)
    old_category = _create_category(db_session)
    new_category = _create_category(db_session)
    _create_mapping(db_session, old_department, old_category)
    _create_mapping(db_session, new_department, new_category)
    complaint = _create_complaint(
        db_session,
        status=ComplaintStatus.UNDER_REVIEW,
        department=old_department,
        category=old_category,
    )

    response = _classify(
        classification_client,
        admin,
        complaint.id,
        new_department.id,
        new_category.id,
    )

    assert response.status_code == 200
    assert response.json()["status"] == ComplaintStatus.UNDER_REVIEW.value
    db_session.refresh(complaint)
    assert complaint.department_id == new_department.id
    assert complaint.category_id == new_category.id
    assert complaint.status is ComplaintStatus.UNDER_REVIEW
    history = _history_for(db_session, complaint)
    assert len(history) == 1
    assert history[0].old_department_id == old_department.id
    assert history[0].new_department_id == new_department.id
    assert history[0].old_category_id == old_category.id
    assert history[0].new_category_id == new_category.id
    assert history[0].changed_by_admin_id == admin.id
    assert history[0].assignment_source is AssignmentSource.MANUAL


def test_regular_admin_cannot_classify_complaint(
    classification_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    complaint = _create_complaint(db_session)

    response = _classify(
        classification_client,
        admin,
        complaint.id,
        department.id,
        category.id,
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "You do not have permission to perform this action"
    )
    assert _history_for(db_session, complaint) == []


def test_classification_rejects_nonexistent_department(
    classification_client,
    db_session,
):
    admin = _create_admin(db_session)
    category = _create_category(db_session)
    complaint = _create_complaint(db_session)

    response = _classify(
        classification_client,
        admin,
        complaint.id,
        uuid4(),
        category.id,
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Department not found"
    assert _history_for(db_session, complaint) == []


def test_classification_rejects_inactive_department(
    classification_client,
    db_session,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session, is_active=False)
    category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    complaint = _create_complaint(db_session)

    response = _classify(
        classification_client,
        admin,
        complaint.id,
        department.id,
        category.id,
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Cannot classify a complaint into an inactive department"
    )
    assert _history_for(db_session, complaint) == []


def test_classification_rejects_nonexistent_category(
    classification_client,
    db_session,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    complaint = _create_complaint(db_session)

    response = _classify(
        classification_client,
        admin,
        complaint.id,
        department.id,
        uuid4(),
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Complaint category not found"
    assert _history_for(db_session, complaint) == []


def test_classification_rejects_inactive_category(
    classification_client,
    db_session,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    category = _create_category(db_session, is_active=False)
    _create_mapping(db_session, department, category)
    complaint = _create_complaint(db_session)

    response = _classify(
        classification_client,
        admin,
        complaint.id,
        department.id,
        category.id,
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Cannot classify a complaint into an inactive category"
    )
    assert _history_for(db_session, complaint) == []


@pytest.mark.parametrize(
    "mapping_active",
    [None, False],
    ids=["missing-mapping", "inactive-mapping"],
)
def test_classification_requires_active_department_category_mapping(
    classification_client,
    db_session,
    mapping_active,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    category = _create_category(db_session)
    if mapping_active is not None:
        _create_mapping(
            db_session,
            department,
            category,
            is_active=mapping_active,
        )
    complaint = _create_complaint(db_session)

    response = _classify(
        classification_client,
        admin,
        complaint.id,
        department.id,
        category.id,
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "The selected category is not actively mapped "
        "to the selected department"
    )
    assert _history_for(db_session, complaint) == []


def test_reclassification_preserves_assigned_admin_with_active_new_membership(
    classification_client,
    db_session,
):
    super_admin = _create_admin(db_session)
    assigned_admin = _create_admin(db_session, role=AdminRole.ADMIN)
    old_department = _create_department(db_session)
    new_department = _create_department(db_session)
    old_category = _create_category(db_session)
    new_category = _create_category(db_session)
    _create_mapping(db_session, old_department, old_category)
    _create_mapping(db_session, new_department, new_category)
    _create_membership(db_session, old_department, assigned_admin)
    _create_membership(db_session, new_department, assigned_admin)
    complaint = _create_complaint(
        db_session,
        status=ComplaintStatus.UNDER_REVIEW,
        department=old_department,
        category=old_category,
        assigned_admin=assigned_admin,
    )

    response = _classify(
        classification_client,
        super_admin,
        complaint.id,
        new_department.id,
        new_category.id,
    )

    assert response.status_code == 200
    assert response.json()["assigned_admin_id"] == str(assigned_admin.id)
    db_session.refresh(complaint)
    assert complaint.assigned_admin_id == assigned_admin.id
    assert complaint.department_id == new_department.id
    assert complaint.category_id == new_category.id
    assert complaint.status is ComplaintStatus.UNDER_REVIEW
    history = _history_for(db_session, complaint)
    assert len(history) == 1
    assert history[0].old_assigned_admin_id == assigned_admin.id
    assert history[0].new_assigned_admin_id == assigned_admin.id


def test_reclassification_rejects_assigned_admin_without_active_new_membership(
    classification_client,
    db_session,
):
    super_admin = _create_admin(db_session)
    assigned_admin = _create_admin(db_session, role=AdminRole.ADMIN)
    old_department = _create_department(db_session)
    new_department = _create_department(db_session)
    old_category = _create_category(db_session)
    new_category = _create_category(db_session)
    _create_mapping(db_session, old_department, old_category)
    _create_mapping(db_session, new_department, new_category)
    _create_membership(db_session, old_department, assigned_admin)
    _create_membership(
        db_session,
        new_department,
        assigned_admin,
        is_active=False,
    )
    complaint = _create_complaint(
        db_session,
        department=old_department,
        category=old_category,
        assigned_admin=assigned_admin,
    )

    response = _classify(
        classification_client,
        super_admin,
        complaint.id,
        new_department.id,
        new_category.id,
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "The currently assigned Admin must be active and have "
        "an active membership in the new department"
    )
    db_session.refresh(complaint)
    assert complaint.department_id == old_department.id
    assert complaint.category_id == old_category.id
    assert complaint.assigned_admin_id == assigned_admin.id
    assert _history_for(db_session, complaint) == []


def test_classification_commit_failure_rolls_back_complaint_and_history(
    db_session,
    monkeypatch,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    complaint = _create_complaint(db_session)
    complaint_id = complaint.id
    db_session.commit()

    def fail_commit_after_flush():
        db_session.flush()
        raise RuntimeError("simulated classification commit failure")

    monkeypatch.setattr(db_session, "commit", fail_commit_after_flush)

    with pytest.raises(
        RuntimeError,
        match="simulated classification commit failure",
    ):
        classify_complaint(
            db_session,
            complaint_id=complaint_id,
            department_id=department.id,
            category_id=category.id,
            changed_by_admin_id=admin.id,
        )

    db_session.expire_all()
    persisted_complaint = db_session.get(Complaint, complaint_id)
    assert persisted_complaint is not None
    assert persisted_complaint.department_id is None
    assert persisted_complaint.category_id is None
    assert persisted_complaint.status is ComplaintStatus.SUBMITTED
    assert (
        db_session.scalar(
            select(ComplaintRoutingHistory.id).where(
                ComplaintRoutingHistory.complaint_id == complaint_id
            )
        )
        is None
    )


@pytest.mark.parametrize(
    "complaint_status",
    [
        ComplaintStatus.DRAFT,
        ComplaintStatus.RESOLVED,
        ComplaintStatus.REJECTED,
        ComplaintStatus.ABANDONED,
    ],
)
def test_classification_rejects_ineligible_lifecycle_status(
    classification_client,
    db_session,
    complaint_status,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    complaint = _create_complaint(db_session, status=complaint_status)

    response = _classify(
        classification_client,
        admin,
        complaint.id,
        department.id,
        category.id,
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Complaint cannot be classified in its current status"
    )
    assert _history_for(db_session, complaint) == []


def test_concurrent_classifications_serialize_and_preserve_history(test_engine):
    with Session(test_engine) as setup:
        super_admin = _create_admin(setup)
        first_department = _create_department(setup)
        second_department = _create_department(setup)
        first_category = _create_category(setup)
        second_category = _create_category(setup)
        _create_mapping(setup, first_department, first_category)
        _create_mapping(setup, second_department, second_category)
        complaint = _create_complaint(setup)
        setup.commit()

        actor_id = super_admin.id
        complaint_id = complaint.id
        user_id = complaint.user_id
        first_route = (first_department.id, first_category.id)
        second_route = (second_department.id, second_category.id)

    barrier = Barrier(2)

    def classify_concurrently(route):
        department_id, category_id = route
        with Session(test_engine) as session:
            barrier.wait(timeout=10)
            return classify_complaint(
                session,
                complaint_id=complaint_id,
                department_id=department_id,
                category_id=category_id,
                changed_by_admin_id=actor_id,
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(
                executor.map(
                    classify_concurrently,
                    [first_route, second_route],
                )
            )

        assert {result.department_id for result in results} == {
            first_route[0],
            second_route[0],
        }
        with Session(test_engine) as verify:
            final_complaint = verify.get(Complaint, complaint_id)
            histories = list(
                verify.scalars(
                    select(ComplaintRoutingHistory).where(
                        ComplaintRoutingHistory.complaint_id == complaint_id
                    )
                )
            )
            assert final_complaint is not None
            assert len(histories) == 2
            initial_history = next(
                history
                for history in histories
                if history.old_department_id is None
            )
            reclassification_history = next(
                history
                for history in histories
                if history.old_department_id is not None
            )
            assert (
                reclassification_history.old_department_id
                == initial_history.new_department_id
            )
            assert (
                reclassification_history.old_category_id
                == initial_history.new_category_id
            )
            assert (
                final_complaint.department_id
                == reclassification_history.new_department_id
            )
            assert (
                final_complaint.category_id
                == reclassification_history.new_category_id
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
                delete(DepartmentCategory).where(
                    DepartmentCategory.department_id.in_(
                        [first_route[0], second_route[0]]
                    )
                )
            )
            cleanup.execute(
                delete(Department).where(
                    Department.id.in_([first_route[0], second_route[0]])
                )
            )
            cleanup.execute(
                delete(ComplaintCategory).where(
                    ComplaintCategory.id.in_(
                        [first_route[1], second_route[1]]
                    )
                )
            )
            cleanup.execute(delete(User).where(User.id == user_id))
            cleanup.execute(delete(Admin).where(Admin.id == actor_id))
            cleanup.commit()
