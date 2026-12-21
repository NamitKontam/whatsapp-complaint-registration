from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.admin import Admin, AdminRole
from app.models.complaint_category import ComplaintCategory
from app.models.department import Department
from app.models.department_category import DepartmentCategory
from app.models.department_membership import DepartmentMembership


def _create_admin(db_session, role=AdminRole.ADMIN):
    admin = Admin(
        name="Department Test Admin",
        email=f"{uuid4()}@example.com",
        password_hash="test-password-hash",
        role=role,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _create_department(db_session, name=None):
    department = Department(name=name or f"Department {uuid4()}")
    db_session.add(department)
    db_session.flush()
    return department


def _create_category(db_session):
    category = ComplaintCategory(
        name="Example Category",
        slug=f"example-{uuid4()}",
    )
    db_session.add(category)
    db_session.flush()
    return category


def test_create_department_with_defaults(db_session):
    department = Department(name=f"Department {uuid4()}")

    db_session.add(department)
    db_session.flush()
    db_session.refresh(department)

    assert department.id is not None
    assert department.is_active is True
    assert department.created_at is not None
    assert department.updated_at is not None


def test_departments_with_different_names_can_coexist(db_session):
    first = _create_department(db_session, "Public Works")
    second = _create_department(db_session, "Parks")

    assert first.id != second.id
    assert first.name != second.name


def test_department_names_are_unique_case_insensitively(db_session):
    _create_department(db_session, "Public Works")
    duplicate = Department(name="public works")

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(duplicate)
        db_session.flush()


def test_department_name_index_uses_lower_name_expression():
    index = next(
        index
        for index in Department.__table__.indexes
        if index.name == "uq_departments_name_lower"
    )

    assert index.unique is True
    assert str(index.expressions[0]) == "lower(name)"


def test_department_name_exact_duplicate_is_rejected(db_session):
    name = f"Department {uuid4()}"
    _create_department(db_session, name)
    duplicate = Department(name=name)

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(duplicate)
        db_session.flush()


def test_department_membership_supports_many_admins_and_departments(db_session):
    first_admin = _create_admin(db_session)
    second_admin = _create_admin(db_session)
    first_department = _create_department(db_session)
    second_department = _create_department(db_session)

    db_session.add_all(
        [
            DepartmentMembership(
                department=first_department,
                admin=first_admin,
            ),
            DepartmentMembership(
                department=first_department,
                admin=second_admin,
            ),
            DepartmentMembership(
                department=second_department,
                admin=first_admin,
            ),
        ]
    )
    db_session.flush()

    assert len(first_department.memberships) == 2
    assert len(first_admin.department_memberships) == 2


def test_duplicate_department_membership_is_rejected(db_session):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    db_session.add(
        DepartmentMembership(
            department=department,
            admin=admin,
            is_active=False,
        )
    )
    db_session.flush()

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            DepartmentMembership(department=department, admin=admin)
        )
        db_session.flush()


def test_department_category_mapping_is_unique(db_session):
    department = _create_department(db_session)
    category = _create_category(db_session)
    db_session.add(
        DepartmentCategory(
            department=department,
            category=category,
            is_active=False,
        )
    )
    db_session.flush()

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            DepartmentCategory(department=department, category=category)
        )
        db_session.flush()


@pytest.mark.parametrize(
    ("model", "invalid_field"),
    [
        (DepartmentMembership, "department_id"),
        (DepartmentMembership, "admin_id"),
        (DepartmentCategory, "department_id"),
        (DepartmentCategory, "category_id"),
    ],
)
def test_associations_reject_unknown_foreign_keys(
    db_session,
    model,
    invalid_field,
):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    category = _create_category(db_session)
    if model is DepartmentMembership:
        values = {
            "department_id": department.id,
            "admin_id": admin.id,
        }
    else:
        values = {
            "department_id": department.id,
            "category_id": category.id,
        }
    values[invalid_field] = uuid4()
    association = model(**values)

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(association)
        db_session.flush()


@pytest.mark.parametrize("record_type", ["admin", "department"])
def test_membership_foreign_keys_restrict_deletion(db_session, record_type):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    membership = DepartmentMembership(department=department, admin=admin)
    db_session.add(membership)
    db_session.commit()

    db_session.delete(admin if record_type == "admin" else department)
    with pytest.raises(IntegrityError):
        db_session.flush()

    db_session.rollback()
    assert db_session.get(DepartmentMembership, membership.id) is not None


@pytest.mark.parametrize("record_type", ["department", "category"])
def test_category_mapping_foreign_keys_restrict_deletion(
    db_session,
    record_type,
):
    department = _create_department(db_session)
    category = _create_category(db_session)
    mapping = DepartmentCategory(department=department, category=category)
    db_session.add(mapping)
    db_session.commit()

    db_session.delete(department if record_type == "department" else category)
    with pytest.raises(IntegrityError):
        db_session.flush()

    db_session.rollback()
    assert db_session.get(DepartmentCategory, mapping.id) is not None


def test_department_membership_records_can_be_deactivated(db_session):
    admin = _create_admin(db_session)
    department = _create_department(db_session)
    membership = DepartmentMembership(
        department=department,
        admin=admin,
        is_active=False,
    )

    db_session.add(membership)
    db_session.flush()

    assert db_session.get(DepartmentMembership, membership.id) is not None
    assert membership.is_active is False


def test_department_category_mapping_records_can_be_deactivated(db_session):
    department = _create_department(db_session)
    category = _create_category(db_session)
    mapping = DepartmentCategory(
        department=department,
        category=category,
        is_active=False,
    )

    db_session.add(mapping)
    db_session.flush()

    assert db_session.get(DepartmentCategory, mapping.id) is not None
    assert mapping.is_active is False
