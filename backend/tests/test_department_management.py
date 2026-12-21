from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core import jwt as jwt_module
from app.core.jwt import create_access_token
from app.db.session import get_db
from app.main import app
from app.models.admin import Admin, AdminRole
from app.models.complaint_category import ComplaintCategory
from app.models.department import Department
from app.models.department_category import DepartmentCategory


@pytest.fixture
def department_management_client(db_session, monkeypatch):
    settings = SimpleNamespace(
        jwt_secret_key="test-department-management-secret-value-32-bytes",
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
        name=f"Department Admin {uuid4()}",
        email=f"{uuid4()}@example.com",
        password_hash="secret-department-test-hash",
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
        name=f"Department {uuid4()}",
        is_active=is_active,
    )
    db_session.add(department)
    db_session.flush()
    return department


def _create_category(db_session, *, is_active=True):
    category = ComplaintCategory(
        name=f"Category {uuid4()}",
        slug=f"category-{uuid4()}",
        is_active=is_active,
    )
    db_session.add(category)
    db_session.flush()
    return category


@pytest.mark.parametrize(
    "path",
    [
        "/api/admin/departments",
        f"/api/admin/departments/{uuid4()}/members",
        "/api/admin/categories",
        f"/api/admin/departments/{uuid4()}/categories",
    ],
)
def test_department_management_requires_authentication(
    department_management_client,
    path,
):
    response = department_management_client.get(path)

    assert response.status_code == 401


@pytest.mark.parametrize(
    "path",
    [
        "/api/admin/departments",
        f"/api/admin/departments/{uuid4()}/members",
        "/api/admin/categories",
        f"/api/admin/departments/{uuid4()}/categories",
    ],
)
def test_regular_admin_cannot_manage_departments_members_or_categories(
    department_management_client,
    db_session,
    path,
):
    admin = _create_admin(db_session)

    response = department_management_client.get(
        path,
        headers=_auth_headers(admin),
    )

    assert response.status_code == 403


def test_superadmin_creates_lists_and_updates_departments(
    department_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    headers = _auth_headers(superadmin)

    created = department_management_client.post(
        "/api/admin/departments",
        json={"name": "Public Works", "description": "Roads and services"},
        headers=headers,
    )
    assert created.status_code == 201
    department_id = created.json()["id"]
    assert created.json()["is_active"] is True

    listed = department_management_client.get(
        "/api/admin/departments?search=Public&page=1&page_size=10",
        headers=headers,
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == department_id

    updated = department_management_client.patch(
        f"/api/admin/departments/{department_id}",
        json={"name": "Public Works Division", "is_active": False},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Public Works Division"
    assert updated.json()["is_active"] is False
    assert db_session.get(Department, department_id).is_active is False


def test_department_name_conflict_is_case_insensitive(
    department_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    headers = _auth_headers(superadmin)
    first = department_management_client.post(
        "/api/admin/departments",
        json={"name": "Water Services"},
        headers=headers,
    )
    assert first.status_code == 201

    duplicate = department_management_client.post(
        "/api/admin/departments",
        json={"name": "water services"},
        headers=headers,
    )

    assert duplicate.status_code == 409


def test_department_update_returns_not_found(
    department_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = department_management_client.patch(
        f"/api/admin/departments/{uuid4()}",
        json={"is_active": False},
        headers=_auth_headers(superadmin),
    )

    assert response.status_code == 404


def test_department_membership_lifecycle_and_safe_response(
    department_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    member = _create_admin(db_session)
    first_department = _create_department(db_session)
    second_department = _create_department(db_session)
    headers = _auth_headers(superadmin)
    payload = {"admin_id": str(member.id)}

    first_added = department_management_client.post(
        f"/api/admin/departments/{first_department.id}/members",
        json=payload,
        headers=headers,
    )
    second_added = department_management_client.post(
        f"/api/admin/departments/{second_department.id}/members",
        json=payload,
        headers=headers,
    )

    assert first_added.status_code == 201
    assert second_added.status_code == 201
    assert first_added.json()["admin_id"] == str(member.id)
    assert first_added.json()["role"] == AdminRole.ADMIN.value
    assert "password_hash" not in first_added.json()
    assert "token_version" not in first_added.json()

    deactivated = department_management_client.patch(
        f"/api/admin/departments/{first_department.id}/members/{member.id}",
        json={"is_active": False},
        headers=headers,
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    assert db_session.get(Admin, member.id).is_active is True

    reactivated = department_management_client.patch(
        f"/api/admin/departments/{first_department.id}/members/{member.id}",
        json={"is_active": True},
        headers=headers,
    )
    assert reactivated.status_code == 200
    assert reactivated.json()["is_active"] is True

    member_list = department_management_client.get(
        f"/api/admin/departments/{first_department.id}/members",
        headers=headers,
    )
    assert member_list.status_code == 200
    assert member_list.json()["total"] == 1


@pytest.mark.parametrize(
    ("role", "is_active", "expected_status"),
    [
        (AdminRole.SUPER_ADMIN, True, 422),
        (AdminRole.ADMIN, False, 409),
    ],
)
def test_ineligible_admin_cannot_be_added_to_department(
    department_management_client,
    db_session,
    role,
    is_active,
    expected_status,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    target = _create_admin(db_session, role=role, is_active=is_active)

    response = department_management_client.post(
        f"/api/admin/departments/{department.id}/members",
        json={"admin_id": str(target.id)},
        headers=_auth_headers(superadmin),
    )

    assert response.status_code == expected_status


def test_membership_rejects_nonexistent_admin(
    department_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    headers = _auth_headers(superadmin)

    missing_admin = department_management_client.post(
        f"/api/admin/departments/{department.id}/members",
        json={"admin_id": str(uuid4())},
        headers=headers,
    )

    assert missing_admin.status_code == 404


def test_membership_rejects_nonexistent_department(
    department_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(db_session)
    missing_department = department_management_client.post(
        f"/api/admin/departments/{uuid4()}/members",
        json={"admin_id": str(target.id)},
        headers=_auth_headers(superadmin),
    )

    assert missing_department.status_code == 404


def test_duplicate_membership_returns_conflict(
    department_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    member = _create_admin(db_session)
    department = _create_department(db_session)
    url = f"/api/admin/departments/{department.id}/members"
    headers = _auth_headers(superadmin)
    payload = {"admin_id": str(member.id)}

    assert department_management_client.post(
        url,
        json=payload,
        headers=headers,
    ).status_code == 201
    duplicate = department_management_client.post(
        url,
        json=payload,
        headers=headers,
    )

    assert duplicate.status_code == 409


def test_membership_operations_require_existing_active_department(
    department_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    member = _create_admin(db_session)
    inactive_department = _create_department(db_session, is_active=False)

    response = department_management_client.post(
        f"/api/admin/departments/{inactive_department.id}/members",
        json={"admin_id": str(member.id)},
        headers=_auth_headers(superadmin),
    )

    assert response.status_code == 409


def test_superadmin_creates_lists_updates_and_conflicts_on_category_slug(
    department_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    headers = _auth_headers(superadmin)
    created = department_management_client.post(
        "/api/admin/categories",
        json={
            "name": "Road Damage",
            "slug": "  ROAD-DAMAGE  ",
            "description": "Damage to roads",
        },
        headers=headers,
    )

    assert created.status_code == 201
    category_id = created.json()["id"]
    assert created.json()["slug"] == "road-damage"

    listed = department_management_client.get(
        "/api/admin/categories?is_active=true",
        headers=headers,
    )
    assert listed.status_code == 200
    assert any(item["id"] == category_id for item in listed.json()["items"])

    duplicate = department_management_client.post(
        "/api/admin/categories",
        json={"name": "Other", "slug": "ROAD-DAMAGE"},
        headers=headers,
    )
    assert duplicate.status_code == 409

    updated = department_management_client.patch(
        f"/api/admin/categories/{category_id}",
        json={"is_active": False},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["is_active"] is False
    assert db_session.get(ComplaintCategory, category_id).is_active is False


def test_category_update_returns_not_found(
    department_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = department_management_client.patch(
        f"/api/admin/categories/{uuid4()}",
        json={"name": "Updated"},
        headers=_auth_headers(superadmin),
    )

    assert response.status_code == 404


def test_department_category_replacement_preserves_history_and_allows_sharing(
    department_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    first_department = _create_department(db_session)
    second_department = _create_department(db_session)
    first_category = _create_category(db_session)
    second_category = _create_category(db_session)
    headers = _auth_headers(superadmin)

    first_mapping = department_management_client.put(
        f"/api/admin/departments/{first_department.id}/categories",
        json={
            "category_ids": [
                str(first_category.id),
                str(first_category.id),
                str(second_category.id),
            ]
        },
        headers=headers,
    )
    assert first_mapping.status_code == 200
    assert len(first_mapping.json()["items"]) == 2
    assert {item["category_id"] for item in first_mapping.json()["items"]} == {
        str(first_category.id),
        str(second_category.id),
    }

    second_mapping = department_management_client.put(
        f"/api/admin/departments/{second_department.id}/categories",
        json={"category_ids": [str(first_category.id)]},
        headers=headers,
    )
    assert second_mapping.status_code == 200

    replacement = department_management_client.put(
        f"/api/admin/departments/{first_department.id}/categories",
        json={"category_ids": [str(second_category.id)]},
        headers=headers,
    )
    assert replacement.status_code == 200
    assert [item["category_id"] for item in replacement.json()["items"]] == [
        str(second_category.id)
    ]

    historical = department_management_client.get(
        f"/api/admin/departments/{first_department.id}/categories",
        headers=headers,
    )
    assert historical.status_code == 200
    assert len(historical.json()["items"]) == 2
    assert sum(
        item["is_active"] is False for item in historical.json()["items"]
    ) == 1
    assert (
        db_session.query(DepartmentCategory)
        .filter_by(
            department_id=first_department.id,
            category_id=first_category.id,
        )
        .count()
        == 1
    )


def test_mapping_rejects_nonexistent_category(
    department_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)

    missing = department_management_client.put(
        f"/api/admin/departments/{department.id}/categories",
        json={"category_ids": [str(uuid4())]},
        headers=_auth_headers(superadmin),
    )

    assert missing.status_code == 404


def test_mapping_rejects_inactive_category(
    department_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    inactive_category = _create_category(db_session, is_active=False)
    inactive = department_management_client.put(
        f"/api/admin/departments/{department.id}/categories",
        json={"category_ids": [str(inactive_category.id)]},
        headers=_auth_headers(superadmin),
    )

    assert inactive.status_code == 409


def test_mapping_rejects_inactive_department(
    department_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    inactive_department = _create_department(db_session, is_active=False)
    category = _create_category(db_session)
    inactive_department_mapping = department_management_client.put(
        f"/api/admin/departments/{inactive_department.id}/categories",
        json={"category_ids": [str(category.id)]},
        headers=_auth_headers(superadmin),
    )

    assert inactive_department_mapping.status_code == 409


def test_inactive_department_can_clear_mappings(
    department_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    category = _create_category(db_session)
    db_session.add(
        DepartmentCategory(
            department_id=department.id,
            category_id=category.id,
        )
    )
    db_session.flush()
    department.is_active = False
    db_session.flush()

    response = department_management_client.put(
        f"/api/admin/departments/{department.id}/categories",
        json={"category_ids": []},
        headers=_auth_headers(superadmin),
    )

    assert response.status_code == 200
    assert response.json()["items"] == []
    assert (
        db_session.query(DepartmentCategory)
        .filter_by(department_id=department.id)
        .one()
        .is_active
        is False
    )
