from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core import jwt as jwt_module
from app.core.jwt import create_access_token
from app.core.security import verify_password
from app.db.session import get_db
from app.main import app
from app.models.admin import Admin, AdminRole
from app.models.admin_activity_log import (
    AdminActivityAction,
    AdminActivityLog,
    AdminActivitySource,
)
from app.schemas.admin_management import (
    AdminCreateRequest,
    AdminProfileUpdateRequest,
)
from app.services.admin_management_service import (
    create_admin_account as create_admin_account_service,
)
from app.services.admin_management_service import (
    update_admin_profile as update_admin_profile_service,
)


@pytest.fixture
def admin_management_client(db_session, monkeypatch):
    settings = SimpleNamespace(
        jwt_secret_key="test-admin-management-secret-value-32-bytes",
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
    name="Management Admin",
    email=None,
    role=AdminRole.ADMIN,
    is_active=True,
    admin_id=None,
    created_at=None,
):
    admin_values = {
        "id": admin_id or uuid4(),
        "name": name,
        "email": email or f"management-{uuid4()}@example.com",
        "password_hash": "secret-test-hash",
        "role": role,
        "is_active": is_active,
    }
    if created_at is not None:
        admin_values["created_at"] = created_at

    admin = Admin(**admin_values)
    db_session.add(admin)
    db_session.flush()
    return admin


def _auth_headers(admin):
    return {
        "Authorization": f"Bearer {create_access_token(str(admin.id))}",
    }


def _endpoint_for(kind, admin_id=None):
    if kind == "list":
        return "/api/admin/management"
    return f"/api/admin/management/{admin_id or uuid4()}"


def _activity_for_target(db_session, target_id):
    return db_session.scalar(
        select(AdminActivityLog).where(
            AdminActivityLog.target_admin_id == target_id
        )
    )


def _mutation_request(
    client,
    kind,
    *,
    payload,
    headers=None,
    admin_id=None,
):
    if kind == "create":
        return client.post(
            "/api/admin/management",
            json=payload,
            headers=headers,
        )
    return client.patch(
        f"/api/admin/management/{admin_id or uuid4()}",
        json=payload,
        headers=headers,
    )


def test_superadmin_lists_admin_and_superadmin_accounts_without_credentials(
    admin_management_client,
    db_session,
):
    superadmin = _create_admin(
        db_session,
        name="Listing Superadmin",
        role=AdminRole.SUPER_ADMIN,
    )
    admin = _create_admin(db_session, name="Listed Admin")

    response = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(superadmin),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert {item["role"] for item in body["items"]} == {
        AdminRole.ADMIN.value,
        AdminRole.SUPER_ADMIN.value,
    }
    assert {item["id"] for item in body["items"]} == {
        str(superadmin.id),
        str(admin.id),
    }
    assert set(body["items"][0]) == {
        "id",
        "name",
        "email",
        "role",
        "is_active",
        "created_at",
        "updated_at",
    }
    assert "password_hash" not in response.text
    assert "secret-test-hash" not in response.text


def test_admin_listing_paginates_and_uses_default_parameters(
    admin_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    for _ in range(4):
        _create_admin(db_session)

    first_page = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(superadmin),
        params={"page_size": 2},
    )
    second_page = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(superadmin),
        params={"page": 2, "page_size": 2},
    )
    default_page = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(superadmin),
    )

    assert first_page.status_code == second_page.status_code == 200
    assert first_page.json()["total"] == 5
    assert first_page.json()["page"] == 1
    assert first_page.json()["page_size"] == 2
    assert second_page.json()["page"] == 2
    assert len(first_page.json()["items"]) == 2
    assert len(second_page.json()["items"]) == 2
    assert {
        item["id"] for item in first_page.json()["items"]
    }.isdisjoint(item["id"] for item in second_page.json()["items"])
    assert default_page.json()["page"] == 1
    assert default_page.json()["page_size"] == 20


def test_admin_listing_searches_name_and_email_case_insensitively_and_ignores_blank(
    admin_management_client,
    db_session,
):
    superadmin = _create_admin(
        db_session,
        role=AdminRole.SUPER_ADMIN,
    )
    target = _create_admin(
        db_session,
        name="Case Sensitive Target",
        email="Mixed.Case.Target@example.com",
    )

    name_match = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(superadmin),
        params={"search": "sEnSiTiVe"},
    )
    email_match = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(superadmin),
        params={"search": "MIXED.CASE.TARGET"},
    )
    blank_search = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(superadmin),
        params={"search": "   "},
    )

    assert name_match.json()["total"] == 1
    assert name_match.json()["items"][0]["id"] == str(target.id)
    assert email_match.json()["total"] == 1
    assert email_match.json()["items"][0]["id"] == str(target.id)
    assert blank_search.json()["total"] == 2


def test_admin_listing_filters_by_role_and_active_status(
    admin_management_client,
    db_session,
):
    superadmin = _create_admin(
        db_session,
        role=AdminRole.SUPER_ADMIN,
        is_active=True,
    )
    active_admin = _create_admin(db_session, is_active=True)
    inactive_admin = _create_admin(db_session, is_active=False)

    role_response = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(superadmin),
        params={"role": AdminRole.ADMIN.value},
    )
    active_response = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(superadmin),
        params={"is_active": "true"},
    )
    inactive_response = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(superadmin),
        params={"is_active": "false"},
    )

    assert {item["id"] for item in role_response.json()["items"]} == {
        str(active_admin.id),
        str(inactive_admin.id),
    }
    assert {item["id"] for item in active_response.json()["items"]} == {
        str(superadmin.id),
        str(active_admin.id),
    }
    assert {item["id"] for item in inactive_response.json()["items"]} == {
        str(inactive_admin.id),
    }


def test_admin_listing_combines_search_role_and_active_filters(
    admin_management_client,
    db_session,
):
    superadmin = _create_admin(
        db_session,
        role=AdminRole.SUPER_ADMIN,
    )
    matching = _create_admin(
        db_session,
        name="Needle Target",
        role=AdminRole.ADMIN,
        is_active=False,
    )
    _create_admin(
        db_session,
        name="Needle Other Role",
        role=AdminRole.SUPER_ADMIN,
        is_active=False,
    )
    _create_admin(
        db_session,
        name="Other Inactive Admin",
        role=AdminRole.ADMIN,
        is_active=False,
    )

    response = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(superadmin),
        params={
            "search": "needle",
            "role": AdminRole.ADMIN.value,
            "is_active": "false",
        },
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["id"] == str(matching.id)


@pytest.mark.parametrize(
    ("sort_by", "sort_order", "expected_names"),
    [
        ("name", "asc", ["Alpha", "Mike", "Zulu"]),
        ("name", "desc", ["Zulu", "Mike", "Alpha"]),
        ("email", "asc", ["Alpha", "Mike", "Zulu"]),
        ("email", "desc", ["Zulu", "Mike", "Alpha"]),
        ("created_at", "asc", ["Zulu", "Alpha", "Mike"]),
        ("created_at", "desc", ["Mike", "Alpha", "Zulu"]),
    ],
)
def test_admin_listing_sorts_by_each_allowed_field(
    admin_management_client,
    db_session,
    sort_by,
    sort_order,
    expected_names,
):
    start = datetime(2026, 12, 1, tzinfo=UTC)
    accounts = [
        ("Zulu", "zulu@example.com", AdminRole.SUPER_ADMIN, start),
        ("Alpha", "alpha@example.com", AdminRole.ADMIN, start + timedelta(days=1)),
        ("Mike", "mike@example.com", AdminRole.ADMIN, start + timedelta(days=2)),
    ]
    superadmin = None
    for index, (name, email, role, created_at) in enumerate(accounts, start=1):
        admin = _create_admin(
            db_session,
            name=name,
            email=email,
            role=role,
            admin_id=UUID(int=index),
            created_at=created_at,
        )
        if role is AdminRole.SUPER_ADMIN:
            superadmin = admin

    response = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(superadmin),
        params={"sort_by": sort_by, "sort_order": sort_order},
    )

    assert response.status_code == 200
    assert [item["name"] for item in response.json()["items"]] == expected_names


@pytest.mark.parametrize("sort_order", ["asc", "desc"])
def test_admin_listing_uses_id_as_sort_tiebreaker(
    admin_management_client,
    db_session,
    sort_order,
):
    low_id = _create_admin(
        db_session,
        name="Same Name",
        role=AdminRole.SUPER_ADMIN,
        admin_id=UUID(int=10),
    )
    high_id = _create_admin(
        db_session,
        name="Same Name",
        role=AdminRole.ADMIN,
        admin_id=UUID(int=20),
    )

    response = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(low_id),
        params={"sort_by": "name", "sort_order": sort_order},
    )

    assert [item["id"] for item in response.json()["items"]] == [
        str(low_id.id),
        str(high_id.id),
    ]


@pytest.mark.parametrize(
    ("query", "value"),
    [
        ("sort_by", "password_hash"),
        ("sort_order", "sideways"),
    ],
)
def test_admin_listing_rejects_unsupported_sorting(
    admin_management_client,
    db_session,
    query,
    value,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(superadmin),
        params={query: value},
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "query",
    [
        {"page": 0},
        {"page_size": 0},
        {"page_size": 101},
    ],
)
def test_admin_listing_validates_pagination_boundaries(
    admin_management_client,
    db_session,
    query,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(superadmin),
        params=query,
    )

    assert response.status_code == 422


def test_admin_listing_returns_empty_page_for_no_matches(
    admin_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = admin_management_client.get(
        _endpoint_for("list"),
        headers=_auth_headers(superadmin),
        params={"search": "no-such-admin"},
    )

    assert response.status_code == 200
    assert response.json()["items"] == []
    assert response.json()["total"] == 0


@pytest.mark.parametrize("role", [AdminRole.ADMIN, AdminRole.SUPER_ADMIN])
def test_superadmin_can_retrieve_admin_and_superadmin_details(
    admin_management_client,
    db_session,
    role,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(db_session, role=role)

    response = admin_management_client.get(
        _endpoint_for("detail", target.id),
        headers=_auth_headers(superadmin),
    )

    assert response.status_code == 200
    assert response.json()["id"] == str(target.id)
    assert response.json()["role"] == role.value
    assert "password_hash" not in response.json()
    assert "secret-test-hash" not in response.text
    assert set(response.json()) == {
        "id",
        "name",
        "email",
        "role",
        "is_active",
        "created_at",
        "updated_at",
    }


def test_admin_detail_returns_404_for_missing_uuid(
    admin_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = admin_management_client.get(
        _endpoint_for("detail", uuid4()),
        headers=_auth_headers(superadmin),
    )

    assert response.status_code == 404


def test_admin_detail_rejects_invalid_uuid(
    admin_management_client,
    db_session,
):
    superadmin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = admin_management_client.get(
        "/api/admin/management/not-a-uuid",
        headers=_auth_headers(superadmin),
    )

    assert response.status_code == 422


@pytest.mark.parametrize("endpoint_kind", ["list", "detail"])
def test_admin_role_is_forbidden_from_management_endpoints(
    admin_management_client,
    db_session,
    endpoint_kind,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)

    response = admin_management_client.get(
        _endpoint_for(endpoint_kind),
        headers=_auth_headers(admin),
    )

    assert response.status_code == 403


@pytest.mark.parametrize("endpoint_kind", ["list", "detail"])
def test_unauthenticated_requests_are_rejected_from_management_endpoints(
    admin_management_client,
    endpoint_kind,
):
    response = admin_management_client.get(_endpoint_for(endpoint_kind))

    assert response.status_code == 401


def test_superadmin_creates_admin_with_default_role_and_safe_audit(
    admin_management_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    password = "StrongInitialPassword123"

    response = admin_management_client.post(
        "/api/admin/management",
        headers=_auth_headers(actor),
        json={
            "name": "  Created Admin ",
            "email": " New.Admin@Example.COM ",
            "initial_password": password,
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Created Admin"
    assert body["email"] == "new.admin@example.com"
    assert body["role"] == AdminRole.ADMIN.value
    assert "password_hash" not in body
    assert password not in response.text

    created = db_session.scalar(
        select(Admin).where(Admin.email == "new.admin@example.com")
    )
    assert created is not None
    assert created.password_hash != password
    assert verify_password(password, created.password_hash)

    activity = _activity_for_target(db_session, created.id)
    assert activity is not None
    assert activity.actor_admin_id == actor.id
    assert activity.action is AdminActivityAction.ADMIN_CREATED
    assert activity.source is AdminActivitySource.API
    assert activity.before_values is None
    assert activity.after_values == {
        "name": "Created Admin",
        "email": "new.admin@example.com",
        "role": AdminRole.ADMIN.value,
        "is_active": True,
    }


def test_superadmin_can_create_another_superadmin(
    admin_management_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = admin_management_client.post(
        "/api/admin/management",
        headers=_auth_headers(actor),
        json={
            "name": "Second Superadmin",
            "email": "second.superadmin@example.com",
            "initial_password": "StrongInitialPassword123",
            "role": AdminRole.SUPER_ADMIN.value,
        },
    )

    assert response.status_code == 201
    assert response.json()["role"] == AdminRole.SUPER_ADMIN.value


def test_create_admin_rejects_duplicate_email(
    admin_management_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    _create_admin(db_session, email="duplicate@example.com")

    response = admin_management_client.post(
        "/api/admin/management",
        headers=_auth_headers(actor),
        json={
            "name": "Duplicate",
            "email": " DUPLICATE@example.com ",
            "initial_password": "StrongInitialPassword123",
        },
    )

    assert response.status_code == 409
    assert "duplicate@example.com" not in response.text


def test_create_admin_maps_email_uniqueness_race_to_conflict(
    admin_management_client,
    db_session,
    monkeypatch,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    class UniqueIndexViolation(Exception):
        diag = SimpleNamespace(constraint_name="ix_admins_email")

    def fail_commit():
        raise IntegrityError("INSERT INTO admins", {}, UniqueIndexViolation())

    monkeypatch.setattr(db_session, "commit", fail_commit)
    response = admin_management_client.post(
        "/api/admin/management",
        headers=_auth_headers(actor),
        json={
            "name": "Raced Admin",
            "email": "raced@example.com",
            "initial_password": "StrongInitialPassword123",
        },
    )

    assert response.status_code == 409
    assert db_session.scalar(
        select(Admin.id).where(Admin.email == "raced@example.com")
    ) is None


def test_admin_creation_rolls_back_when_audit_insert_fails(db_session):
    email = "audit-failure-create@example.com"
    activity_count_before = db_session.scalar(
        select(func.count(AdminActivityLog.id))
    ) or 0
    payload = AdminCreateRequest(
        name="Should Roll Back",
        email=email,
        initial_password="StrongInitialPassword123",
    )

    with pytest.raises(IntegrityError):
        create_admin_account_service(
            db_session,
            actor_admin_id=uuid4(),
            payload=payload,
        )

    assert db_session.scalar(
        select(Admin.id).where(Admin.email == email)
    ) is None
    assert db_session.scalar(
        select(func.count(AdminActivityLog.id))
    ) == activity_count_before


def test_admin_profile_update_changes_name_only_and_audits_changed_fields(
    admin_management_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(
        db_session,
        name="Before Name",
        email="before.name@example.com",
    )

    response = admin_management_client.patch(
        f"/api/admin/management/{target.id}",
        headers=_auth_headers(actor),
        json={"name": "After Name"},
    )

    assert response.status_code == 200
    assert response.json()["name"] == "After Name"
    assert response.json()["email"] == "before.name@example.com"
    activity = _activity_for_target(db_session, target.id)
    assert activity.actor_admin_id == actor.id
    assert activity.action is AdminActivityAction.PROFILE_UPDATED
    assert activity.source is AdminActivitySource.API
    assert activity.before_values == {"name": "Before Name"}
    assert activity.after_values == {"name": "After Name"}


def test_admin_profile_update_changes_email_only_and_normalizes_it(
    admin_management_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(
        db_session,
        name="Unchanged Name",
        email="before.email@example.com",
    )

    response = admin_management_client.patch(
        f"/api/admin/management/{target.id}",
        headers=_auth_headers(actor),
        json={"email": " New.Email@Example.COM "},
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Unchanged Name"
    assert response.json()["email"] == "new.email@example.com"
    activity = _activity_for_target(db_session, target.id)
    assert activity.before_values == {"email": "before.email@example.com"}
    assert activity.after_values == {"email": "new.email@example.com"}


def test_admin_profile_update_changes_both_fields(
    admin_management_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(
        db_session,
        name="Before Both",
        email="before.both@example.com",
    )

    response = admin_management_client.patch(
        f"/api/admin/management/{target.id}",
        headers=_auth_headers(actor),
        json={
            "name": "After Both",
            "email": "after.both@example.com",
        },
    )

    assert response.status_code == 200
    activity = _activity_for_target(db_session, target.id)
    assert activity.before_values == {
        "name": "Before Both",
        "email": "before.both@example.com",
    }
    assert activity.after_values == {
        "name": "After Both",
        "email": "after.both@example.com",
    }


def test_admin_profile_update_returns_404_for_missing_target(
    admin_management_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = admin_management_client.patch(
        f"/api/admin/management/{uuid4()}",
        headers=_auth_headers(actor),
        json={"name": "Updated"},
    )

    assert response.status_code == 404


def test_admin_profile_update_rejects_duplicate_email(
    admin_management_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(db_session, email="target@example.com")
    _create_admin(db_session, email="already-used@example.com")

    response = admin_management_client.patch(
        f"/api/admin/management/{target.id}",
        headers=_auth_headers(actor),
        json={"email": "already-used@example.com"},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "An Admin with this email already exists"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("role", AdminRole.SUPER_ADMIN.value),
        ("is_active", False),
        ("password", "StrongInitialPassword123"),
        ("password_hash", "not-allowed"),
    ],
)
def test_admin_profile_update_rejects_protected_fields(
    admin_management_client,
    db_session,
    field,
    value,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(db_session)

    response = admin_management_client.patch(
        f"/api/admin/management/{target.id}",
        headers=_auth_headers(actor),
        json={"name": "Allowed Name", field: value},
    )

    assert response.status_code == 422


def test_admin_profile_noop_does_not_create_an_audit_record(
    admin_management_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(
        db_session,
        name="No Change",
        email="no.change@example.com",
    )

    response = admin_management_client.patch(
        f"/api/admin/management/{target.id}",
        headers=_auth_headers(actor),
        json={
            "name": "No Change",
            "email": " NO.CHANGE@example.com ",
        },
    )

    assert response.status_code == 200
    assert db_session.scalar(
        select(func.count(AdminActivityLog.id)).where(
            AdminActivityLog.target_admin_id == target.id
        )
    ) == 0


def test_admin_profile_update_rolls_back_when_audit_insert_fails(db_session):
    target = _create_admin(
        db_session,
        name="Original Name",
        email="rollback-profile@example.com",
    )
    db_session.commit()
    payload = AdminProfileUpdateRequest(name="Changed Name")

    with pytest.raises(IntegrityError):
        update_admin_profile_service(
            db_session,
            actor_admin_id=uuid4(),
            admin_id=target.id,
            payload=payload,
        )

    updated_target = db_session.scalar(
        select(Admin).where(Admin.id == target.id)
    )
    assert updated_target.name == "Original Name"
    assert db_session.scalar(
        select(func.count(AdminActivityLog.id)).where(
            AdminActivityLog.target_admin_id == target.id
        )
    ) == 0


@pytest.mark.parametrize("kind", ["create", "update"])
def test_admin_role_cannot_mutate_admin_management_accounts(
    admin_management_client,
    db_session,
    kind,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    target = _create_admin(db_session)
    payload = (
        {
            "name": "Created",
            "email": f"created-{uuid4()}@example.com",
            "initial_password": "StrongInitialPassword123",
        }
        if kind == "create"
        else {"name": "Updated"}
    )

    response = _mutation_request(
        admin_management_client,
        kind,
        payload=payload,
        headers=_auth_headers(admin),
        admin_id=target.id,
    )

    assert response.status_code == 403


@pytest.mark.parametrize("kind", ["create", "update"])
def test_unauthenticated_requests_cannot_mutate_admin_accounts(
    admin_management_client,
    db_session,
    kind,
):
    target = _create_admin(db_session)
    payload = (
        {
            "name": "Created",
            "email": f"created-{uuid4()}@example.com",
            "initial_password": "StrongInitialPassword123",
        }
        if kind == "create"
        else {"name": "Updated"}
    )

    response = _mutation_request(
        admin_management_client,
        kind,
        payload=payload,
        admin_id=target.id,
    )

    assert response.status_code == 401


@pytest.mark.parametrize("kind", ["create", "update"])
def test_inactive_superadmin_cannot_mutate_admin_accounts(
    admin_management_client,
    db_session,
    kind,
):
    superadmin = _create_admin(
        db_session,
        role=AdminRole.SUPER_ADMIN,
        is_active=False,
    )
    target = _create_admin(db_session)
    payload = (
        {
            "name": "Created",
            "email": f"created-{uuid4()}@example.com",
            "initial_password": "StrongInitialPassword123",
        }
        if kind == "create"
        else {"name": "Updated"}
    )

    response = _mutation_request(
        admin_management_client,
        kind,
        payload=payload,
        headers=_auth_headers(superadmin),
        admin_id=target.id,
    )

    assert response.status_code == 401


@pytest.mark.parametrize("endpoint_kind", ["list", "detail"])
def test_inactive_superadmin_is_rejected_from_management_endpoints(
    admin_management_client,
    db_session,
    endpoint_kind,
):
    superadmin = _create_admin(
        db_session,
        role=AdminRole.SUPER_ADMIN,
        is_active=False,
    )

    response = admin_management_client.get(
        _endpoint_for(endpoint_kind),
        headers=_auth_headers(superadmin),
    )

    assert response.status_code == 401
