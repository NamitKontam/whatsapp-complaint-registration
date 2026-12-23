from uuid import uuid4

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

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


def _create_user(db_session):
    user = User(whatsapp_number=f"91{uuid4().int % 10**12:012d}")
    db_session.add(user)
    db_session.flush()
    return user


def _create_admin(db_session, *, role=AdminRole.ADMIN):
    admin = Admin(
        name=f"Routing Admin {uuid4()}",
        email=f"{uuid4()}@example.com",
        password_hash="routing-test-password-hash",
        role=role,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _create_department(db_session):
    department = Department(name=f"Routing Department {uuid4()}")
    db_session.add(department)
    db_session.flush()
    return department


def _create_category(db_session):
    category = ComplaintCategory(
        name=f"Routing Category {uuid4()}",
        slug=f"routing-category-{uuid4()}",
    )
    db_session.add(category)
    db_session.flush()
    return category


def _create_mapping(db_session, department, category):
    mapping = DepartmentCategory(
        department_id=department.id,
        category_id=category.id,
    )
    db_session.add(mapping)
    db_session.flush()
    return mapping


def _create_complaint(
    db_session,
    *,
    user,
    department_id=None,
    category_id=None,
    assigned_admin_id=None,
    status=ComplaintStatus.SUBMITTED,
):
    complaint = Complaint(
        user_id=user.id,
        department_id=department_id,
        category_id=category_id,
        assigned_admin_id=assigned_admin_id,
        status=status,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()
    return complaint


def test_existing_complaint_remains_valid_with_null_routing_fields(db_session):
    user = _create_user(db_session)

    complaint = _create_complaint(db_session, user=user)

    assert complaint.department_id is None
    assert complaint.category_id is None
    assert complaint.assigned_admin_id is None
    assert complaint.status is ComplaintStatus.SUBMITTED


def test_complaint_routing_columns_are_nullable_in_migrated_schema(db_session):
    inspector = inspect(db_session.connection())
    columns = {
        column["name"]: column
        for column in inspector.get_columns("complaints")
    }

    for column_name in (
        "department_id",
        "category_id",
        "assigned_admin_id",
    ):
        assert columns[column_name]["nullable"] is True


def test_department_category_must_be_null_or_set_together(db_session):
    user = _create_user(db_session)
    department = _create_department(db_session)
    category = _create_category(db_session)

    for department_id, category_id in (
        (department.id, None),
        (None, category.id),
    ):
        complaint = Complaint(
            user_id=user.id,
            department_id=department_id,
            category_id=category_id,
        )
        with pytest.raises(IntegrityError), db_session.begin_nested():
            db_session.add(complaint)
            db_session.flush()


def test_assignment_requires_a_department(db_session):
    user = _create_user(db_session)
    admin = _create_admin(db_session)
    complaint = Complaint(
        user_id=user.id,
        assigned_admin_id=admin.id,
    )

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(complaint)
        db_session.flush()


def test_complaint_routing_requires_an_existing_department_category_pair(
    db_session,
):
    user = _create_user(db_session)
    department = _create_department(db_session)
    category = _create_category(db_session)
    complaint = Complaint(
        user_id=user.id,
        department_id=department.id,
        category_id=category.id,
    )

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(complaint)
        db_session.flush()


def test_assigned_admin_must_have_a_department_membership_pair(db_session):
    user = _create_user(db_session)
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    admin = _create_admin(db_session)
    complaint = Complaint(
        user_id=user.id,
        department_id=department.id,
        category_id=category.id,
        assigned_admin_id=admin.id,
    )

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(complaint)
        db_session.flush()


def test_routed_complaint_uses_existing_category_and_member_associations(
    db_session,
):
    user = _create_user(db_session)
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    admin = _create_admin(db_session)
    membership = DepartmentMembership(
        department_id=department.id,
        admin_id=admin.id,
    )
    db_session.add(membership)
    db_session.flush()

    complaint = _create_complaint(
        db_session,
        user=user,
        department_id=department.id,
        category_id=category.id,
        assigned_admin_id=admin.id,
        status=ComplaintStatus.UNDER_REVIEW,
    )

    assert complaint.department_id == department.id
    assert complaint.category_id == category.id
    assert complaint.assigned_admin_id == admin.id
    assert complaint.status is ComplaintStatus.UNDER_REVIEW


def test_routing_history_preserves_initial_actor_and_reassignment(db_session):
    user = _create_user(db_session)
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_mapping(db_session, department, category)
    first_admin = _create_admin(db_session)
    second_admin = _create_admin(db_session)
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    reassignment_actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    db_session.add_all(
        [
            DepartmentMembership(
                department_id=department.id,
                admin_id=first_admin.id,
            ),
            DepartmentMembership(
                department_id=department.id,
                admin_id=second_admin.id,
            ),
        ]
    )
    db_session.flush()
    complaint = _create_complaint(
        db_session,
        user=user,
        department_id=department.id,
        category_id=category.id,
        assigned_admin_id=first_admin.id,
    )
    initial_routing = ComplaintRoutingHistory(
        complaint_id=complaint.id,
        new_department_id=department.id,
        new_category_id=category.id,
        new_assigned_admin_id=first_admin.id,
        changed_by_admin_id=actor.id,
        assignment_source=AssignmentSource.MANUAL,
    )
    reassignment = ComplaintRoutingHistory(
        complaint_id=complaint.id,
        old_department_id=department.id,
        new_department_id=department.id,
        old_category_id=category.id,
        new_category_id=category.id,
        old_assigned_admin_id=first_admin.id,
        new_assigned_admin_id=second_admin.id,
        changed_by_admin_id=reassignment_actor.id,
        assignment_source=AssignmentSource.MANUAL,
    )
    db_session.add_all([initial_routing, reassignment])
    complaint.assigned_admin_id = second_admin.id
    db_session.flush()
    db_session.refresh(initial_routing)
    db_session.refresh(reassignment)

    assert complaint.assigned_admin_id == second_admin.id
    assert initial_routing.new_assigned_admin_id == first_admin.id
    assert initial_routing.changed_by_admin_id == actor.id
    assert reassignment.old_assigned_admin_id == first_admin.id
    assert reassignment.new_assigned_admin_id == second_admin.id
    assert reassignment.changed_by_admin_id == reassignment_actor.id
    assert initial_routing.created_at is not None
    assert reassignment.created_at is not None

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.delete(complaint)
        db_session.flush()

    assert db_session.get(Complaint, complaint.id) is complaint


def test_history_old_department_requires_old_category(db_session):
    complaint = _create_complaint(db_session, user=_create_user(db_session))
    department = _create_department(db_session)
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    history = ComplaintRoutingHistory(
        complaint_id=complaint.id,
        old_department_id=department.id,
        changed_by_admin_id=actor.id,
        assignment_source=AssignmentSource.MANUAL,
    )

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(history)
        db_session.flush()


def test_history_new_category_requires_new_department(db_session):
    complaint = _create_complaint(db_session, user=_create_user(db_session))
    category = _create_category(db_session)
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    history = ComplaintRoutingHistory(
        complaint_id=complaint.id,
        new_category_id=category.id,
        changed_by_admin_id=actor.id,
        assignment_source=AssignmentSource.MANUAL,
    )

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(history)
        db_session.flush()


def test_history_old_admin_requires_old_department(db_session):
    complaint = _create_complaint(db_session, user=_create_user(db_session))
    assigned_admin = _create_admin(db_session)
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    history = ComplaintRoutingHistory(
        complaint_id=complaint.id,
        old_assigned_admin_id=assigned_admin.id,
        changed_by_admin_id=actor.id,
        assignment_source=AssignmentSource.MANUAL,
    )

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(history)
        db_session.flush()


def test_history_new_admin_requires_new_department(db_session):
    complaint = _create_complaint(db_session, user=_create_user(db_session))
    assigned_admin = _create_admin(db_session)
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    history = ComplaintRoutingHistory(
        complaint_id=complaint.id,
        new_assigned_admin_id=assigned_admin.id,
        changed_by_admin_id=actor.id,
        assignment_source=AssignmentSource.MANUAL,
    )

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(history)
        db_session.flush()
