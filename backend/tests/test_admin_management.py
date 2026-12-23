from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from queue import Queue
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy import event as sqlalchemy_event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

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
    AdminActivationUpdateRequest,
    AdminCreateRequest,
    AdminProfileUpdateRequest,
    AdminRoleUpdateRequest,
)
from app.services.admin_management_service import (
    create_admin_account as create_admin_account_service,
)
from app.services.admin_management_service import (
    update_admin_activation as update_admin_activation_service,
)
from app.services.admin_management_service import (
    update_admin_profile as update_admin_profile_service,
)
from app.services.admin_management_service import (
    update_admin_role as update_admin_role_service,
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
    token_version=0,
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
        "token_version": token_version,
    }
    if created_at is not None:
        admin_values["created_at"] = created_at

    admin = Admin(**admin_values)
    db_session.add(admin)
    db_session.flush()
    return admin


def _auth_headers(admin):
    return {
        "Authorization": (
            f"Bearer {create_access_token(str(admin.id), admin.token_version)}"
        ),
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


def _create_activity(
    db_session,
    *,
    actor_admin_id,
    target_admin_id,
    action=AdminActivityAction.PROFILE_UPDATED,
    source=AdminActivitySource.API,
    created_at=None,
    activity_id=None,
    before_values=None,
    after_values=None,
):
    activity = AdminActivityLog(
        id=activity_id,
        actor_admin_id=actor_admin_id,
        target_admin_id=target_admin_id,
        action=action,
        source=source,
        before_values=before_values,
        after_values=after_values,
        created_at=created_at,
    )
    db_session.add(activity)
    db_session.flush()
    return activity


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
    if kind in {"role", "activation"}:
        return client.patch(
            f"/api/admin/management/{admin_id or uuid4()}/{kind}",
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
    assert created.token_version == 0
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


@pytest.mark.parametrize("kind", ["create", "update", "role", "activation"])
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
        else {"role": AdminRole.ADMIN.value}
        if kind == "role"
        else {"is_active": False}
        if kind == "activation"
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


@pytest.mark.parametrize("kind", ["create", "update", "role", "activation"])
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
        else {"role": AdminRole.ADMIN.value}
        if kind == "role"
        else {"is_active": False}
        if kind == "activation"
        else {"name": "Updated"}
    )

    response = _mutation_request(
        admin_management_client,
        kind,
        payload=payload,
        admin_id=target.id,
    )

    assert response.status_code == 401


@pytest.mark.parametrize("kind", ["create", "update", "role", "activation"])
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
        else {"role": AdminRole.ADMIN.value}
        if kind == "role"
        else {"is_active": False}
        if kind == "activation"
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


def test_admin_role_can_be_promoted_with_safe_audit(
    admin_management_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(db_session, role=AdminRole.ADMIN)

    response = admin_management_client.patch(
        f"/api/admin/management/{target.id}/role",
        headers=_auth_headers(actor),
        json={"role": AdminRole.SUPER_ADMIN.value},
    )

    assert response.status_code == 200
    assert response.json()["role"] == AdminRole.SUPER_ADMIN.value
    activity = _activity_for_target(db_session, target.id)
    assert activity.actor_admin_id == actor.id
    assert activity.action is AdminActivityAction.ROLE_CHANGED
    assert activity.source is AdminActivitySource.API
    assert activity.before_values == {"role": AdminRole.ADMIN.value}
    assert activity.after_values == {"role": AdminRole.SUPER_ADMIN.value}


def test_superadmin_can_demote_another_superadmin_with_safe_audit(
    admin_management_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = admin_management_client.patch(
        f"/api/admin/management/{target.id}/role",
        headers=_auth_headers(actor),
        json={"role": AdminRole.ADMIN.value},
    )

    assert response.status_code == 200
    assert response.json()["role"] == AdminRole.ADMIN.value
    activity = _activity_for_target(db_session, target.id)
    assert activity.actor_admin_id == actor.id
    assert activity.action is AdminActivityAction.ROLE_CHANGED
    assert activity.before_values == {"role": AdminRole.SUPER_ADMIN.value}
    assert activity.after_values == {"role": AdminRole.ADMIN.value}


def test_superadmin_cannot_demote_themselves(
    admin_management_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = admin_management_client.patch(
        f"/api/admin/management/{actor.id}/role",
        headers=_auth_headers(actor),
        json={"role": AdminRole.ADMIN.value},
    )

    assert response.status_code == 403
    assert db_session.scalar(
        select(func.count(AdminActivityLog.id)).where(
            AdminActivityLog.target_admin_id == actor.id
        )
    ) == 0


def test_superadmin_cannot_deactivate_themselves(
    admin_management_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = admin_management_client.patch(
        f"/api/admin/management/{actor.id}/activation",
        headers=_auth_headers(actor),
        json={"is_active": False},
    )

    assert response.status_code == 403
    assert actor.is_active is True
    assert db_session.scalar(
        select(func.count(AdminActivityLog.id)).where(
            AdminActivityLog.target_admin_id == actor.id
        )
    ) == 0


@pytest.mark.parametrize(
    (
        "current_value",
        "requested_value",
        "expected_action",
        "expected_token_version",
    ),
    [
        (False, True, AdminActivityAction.ACTIVATED, 7),
        (True, False, AdminActivityAction.DEACTIVATED, 8),
    ],
)
def test_admin_activation_changes_record_safe_audit(
    admin_management_client,
    db_session,
    current_value,
    requested_value,
    expected_action,
    expected_token_version,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(
        db_session,
        role=AdminRole.ADMIN,
        is_active=current_value,
        token_version=7,
    )

    response = admin_management_client.patch(
        f"/api/admin/management/{target.id}/activation",
        headers=_auth_headers(actor),
        json={"is_active": requested_value},
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is requested_value
    assert target.token_version == expected_token_version
    activity = _activity_for_target(db_session, target.id)
    assert activity.actor_admin_id == actor.id
    assert activity.action is expected_action
    assert activity.source is AdminActivitySource.API
    assert activity.before_values == {"is_active": current_value}
    assert activity.after_values == {"is_active": requested_value}


def test_superadmin_can_deactivate_another_superadmin_when_one_remains(
    admin_management_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = admin_management_client.patch(
        f"/api/admin/management/{target.id}/activation",
        headers=_auth_headers(actor),
        json={"is_active": False},
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is False
    activity = _activity_for_target(db_session, target.id)
    assert activity.action is AdminActivityAction.DEACTIVATED
    assert activity.before_values == {"is_active": True}
    assert activity.after_values == {"is_active": False}


def test_deactivation_invalidates_old_token_after_reactivation(
    admin_management_client,
    db_session,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(
        db_session,
        role=AdminRole.SUPER_ADMIN,
        token_version=5,
    )
    old_token = create_access_token(str(target.id), target.token_version)
    old_headers = {"Authorization": f"Bearer {old_token}"}

    assert admin_management_client.get(
        "/api/admin/management",
        headers=old_headers,
    ).status_code == 200

    deactivation = admin_management_client.patch(
        f"/api/admin/management/{target.id}/activation",
        headers=_auth_headers(actor),
        json={"is_active": False},
    )

    assert deactivation.status_code == 200
    assert target.token_version == 6
    assert admin_management_client.get(
        "/api/admin/management",
        headers=old_headers,
    ).status_code == 401

    activation = admin_management_client.patch(
        f"/api/admin/management/{target.id}/activation",
        headers=_auth_headers(actor),
        json={"is_active": True},
    )

    assert activation.status_code == 200
    assert target.token_version == 6
    assert admin_management_client.get(
        "/api/admin/management",
        headers=old_headers,
    ).status_code == 401

    new_token = create_access_token(str(target.id), target.token_version)
    assert admin_management_client.get(
        "/api/admin/management",
        headers={"Authorization": f"Bearer {new_token}"},
    ).status_code == 200


@pytest.mark.parametrize(
    ("kind", "role", "is_active", "payload"),
    [
        (
            "role",
            AdminRole.SUPER_ADMIN,
            True,
            {"role": AdminRole.ADMIN.value},
        ),
        (
            "activation",
            AdminRole.SUPER_ADMIN,
            True,
            {"is_active": False},
        ),
    ],
)
def test_last_active_superadmin_cannot_be_demoted_or_deactivated(
    db_session,
    kind,
    role,
    is_active,
    payload,
):
    target = _create_admin(
        db_session,
        role=role,
        is_active=is_active,
    )
    db_session.commit()

    with pytest.raises(HTTPException) as exc_info:
        if kind == "role":
            update_admin_role_service(
                db_session,
                actor_admin_id=uuid4(),
                admin_id=target.id,
                payload=AdminRoleUpdateRequest(**payload),
            )
        else:
            update_admin_activation_service(
                db_session,
                actor_admin_id=uuid4(),
                admin_id=target.id,
                payload=AdminActivationUpdateRequest(**payload),
            )

    assert exc_info.value.status_code == 409
    unchanged = db_session.scalar(
        select(Admin).where(Admin.id == target.id)
    )
    assert unchanged.role is AdminRole.SUPER_ADMIN
    assert unchanged.is_active is True
    assert db_session.scalar(
        select(func.count(AdminActivityLog.id)).where(
            AdminActivityLog.target_admin_id == target.id
        )
    ) == 0


@pytest.mark.parametrize(
    ("kind", "target_role", "target_active", "payload"),
    [
        (
            "role",
            AdminRole.ADMIN,
            True,
            {"role": AdminRole.ADMIN.value},
        ),
        (
            "activation",
            AdminRole.ADMIN,
            True,
            {"is_active": True},
        ),
        (
            "activation",
            AdminRole.ADMIN,
            False,
            {"is_active": False},
        ),
    ],
)
def test_role_and_activation_noops_do_not_create_audit_records(
    admin_management_client,
    db_session,
    kind,
    target_role,
    target_active,
    payload,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    target = _create_admin(
        db_session,
        role=target_role,
        is_active=target_active,
        token_version=9,
    )

    response = _mutation_request(
        admin_management_client,
        kind,
        payload=payload,
        headers=_auth_headers(actor),
        admin_id=target.id,
    )

    assert response.status_code == 200
    assert target.token_version == 9
    assert db_session.scalar(
        select(func.count(AdminActivityLog.id)).where(
            AdminActivityLog.target_admin_id == target.id
        )
    ) == 0


@pytest.mark.parametrize("kind", ["role", "activation"])
def test_role_and_activation_return_404_for_missing_targets(
    admin_management_client,
    db_session,
    kind,
):
    actor = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    payload = (
        {"role": AdminRole.SUPER_ADMIN.value}
        if kind == "role"
        else {"is_active": True}
    )

    response = _mutation_request(
        admin_management_client,
        kind,
        payload=payload,
        headers=_auth_headers(actor),
    )

    assert response.status_code == 404


@pytest.mark.parametrize(
    ("kind", "target_role", "target_active", "payload"),
    [
        (
            "role",
            AdminRole.ADMIN,
            True,
            {"role": AdminRole.SUPER_ADMIN.value},
        ),
        (
            "activation",
            AdminRole.ADMIN,
            True,
            {"is_active": False},
        ),
    ],
)
def test_role_and_activation_changes_roll_back_when_audit_insert_fails(
    db_session,
    kind,
    target_role,
    target_active,
    payload,
):
    target = _create_admin(
        db_session,
        role=target_role,
        is_active=target_active,
        token_version=10,
    )
    db_session.commit()

    with pytest.raises(IntegrityError):
        if kind == "role":
            update_admin_role_service(
                db_session,
                actor_admin_id=uuid4(),
                admin_id=target.id,
                payload=AdminRoleUpdateRequest(**payload),
            )
        else:
            update_admin_activation_service(
                db_session,
                actor_admin_id=uuid4(),
                admin_id=target.id,
                payload=AdminActivationUpdateRequest(**payload),
            )

    unchanged = db_session.scalar(
        select(Admin).where(Admin.id == target.id)
    )
    assert unchanged.role is target_role
    assert unchanged.is_active is target_active
    assert unchanged.token_version == 10
    assert db_session.scalar(
        select(func.count(AdminActivityLog.id)).where(
            AdminActivityLog.target_admin_id == target.id
        )
    ) == 0


@pytest.mark.parametrize(
    ("kind", "target_role", "target_active", "payload"),
    [
        (
            "role",
            AdminRole.ADMIN,
            True,
            {"role": AdminRole.SUPER_ADMIN.value},
        ),
        (
            "activation",
            AdminRole.ADMIN,
            True,
            {"is_active": False},
        ),
    ],
)
def test_role_and_activation_changes_roll_back_when_commit_fails(
    db_session,
    monkeypatch,
    kind,
    target_role,
    target_active,
    payload,
):
    target = _create_admin(
        db_session,
        role=target_role,
        is_active=target_active,
        token_version=10,
    )
    db_session.commit()

    def fail_commit():
        raise RuntimeError("simulated commit failure")

    monkeypatch.setattr(db_session, "commit", fail_commit)
    with pytest.raises(RuntimeError, match="simulated commit failure"):
        if kind == "role":
            update_admin_role_service(
                db_session,
                actor_admin_id=uuid4(),
                admin_id=target.id,
                payload=AdminRoleUpdateRequest(**payload),
            )
        else:
            update_admin_activation_service(
                db_session,
                actor_admin_id=uuid4(),
                admin_id=target.id,
                payload=AdminActivationUpdateRequest(**payload),
            )

    unchanged = db_session.scalar(
        select(Admin).where(Admin.id == target.id)
    )
    assert unchanged.role is target_role
    assert unchanged.is_active is target_active
    assert unchanged.token_version == 10
    assert db_session.scalar(
        select(func.count(AdminActivityLog.id)).where(
            AdminActivityLog.target_admin_id == target.id
        )
    ) == 0


def test_concurrent_superadmin_deactivations_preserve_one_active_account(
    test_engine,
):
    if test_engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL advisory locks are required")

    actor_id = uuid4()
    target_id = uuid4()
    first_before_commit = Event()
    release_first_commit = Event()
    second_backend_pid = Queue()
    first_session = Session(test_engine)

    with Session(test_engine) as setup_session:
        setup_session.add_all(
            [
                Admin(
                    id=actor_id,
                    name="Concurrent Actor",
                    email=f"{actor_id}@example.com",
                    password_hash="test-hash",
                    role=AdminRole.SUPER_ADMIN,
                    is_active=True,
                ),
                Admin(
                    id=target_id,
                    name="Concurrent Target",
                    email=f"{target_id}@example.com",
                    password_hash="test-hash",
                    role=AdminRole.SUPER_ADMIN,
                    is_active=True,
                ),
            ]
        )
        setup_session.commit()

    def pause_first_commit(_session):
        first_before_commit.set()
        if not release_first_commit.wait(timeout=10):
            raise TimeoutError("Timed out waiting to release the first commit")

    sqlalchemy_event.listen(
        first_session,
        "before_commit",
        pause_first_commit,
        once=True,
    )

    def deactivate(session, actor, target):
        try:
            return update_admin_activation_service(
                session,
                actor_admin_id=actor,
                admin_id=target,
                payload=AdminActivationUpdateRequest(is_active=False),
            )
        except HTTPException as error:
            return error
        finally:
            session.close()

    def second_operation():
        with Session(test_engine) as session:
            second_backend_pid.put(session.scalar(select(func.pg_backend_pid())))
            return deactivate(session, target_id, actor_id)

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first_future = executor.submit(
                deactivate,
                first_session,
                actor_id,
                target_id,
            )
            assert first_before_commit.wait(timeout=5)

            second_future = executor.submit(second_operation)
            backend_pid = second_backend_pid.get(timeout=5)

            deadline = monotonic() + 5
            advisory_wait_seen = False
            while monotonic() < deadline:
                with Session(test_engine) as observer:
                    wait_state = observer.execute(
                        text(
                            "SELECT wait_event_type, wait_event "
                            "FROM pg_stat_activity WHERE pid = :pid"
                        ),
                        {"pid": backend_pid},
                    ).one_or_none()
                if wait_state == ("Lock", "advisory"):
                    advisory_wait_seen = True
                    break
                sleep(0.01)

            assert advisory_wait_seen
            release_first_commit.set()
            first_result = first_future.result(timeout=5)
            second_result = second_future.result(timeout=5)

        assert not isinstance(first_result, HTTPException)
        assert isinstance(second_result, HTTPException)
        assert second_result.status_code == 409

        with Session(test_engine) as check_session:
            active_superadmins = check_session.scalar(
                select(func.count(Admin.id)).where(
                    Admin.role == AdminRole.SUPER_ADMIN,
                    Admin.is_active.is_(True),
                )
            )
            assert active_superadmins == 1
            assert check_session.scalar(
                select(func.count(AdminActivityLog.id)).where(
                    AdminActivityLog.target_admin_id == target_id,
                    AdminActivityLog.action
                    == AdminActivityAction.DEACTIVATED,
                )
            ) == 1
    finally:
        release_first_commit.set()
        first_session.close()
        with Session(test_engine) as cleanup_session:
            cleanup_session.execute(
                delete(AdminActivityLog).where(
                    or_(
                        AdminActivityLog.actor_admin_id.in_(
                            [actor_id, target_id]
                        ),
                        AdminActivityLog.target_admin_id.in_(
                            [actor_id, target_id]
                        ),
                    )
                )
            )
            cleanup_session.execute(
                delete(Admin).where(Admin.id.in_([actor_id, target_id]))
            )
            cleanup_session.commit()


def test_activation_refreshes_target_state_after_concurrent_update(test_engine):
    target_id = uuid4()
    with Session(test_engine) as setup_session:
        setup_session.add(
            Admin(
                id=target_id,
                name="Stale State Target",
                email=f"{target_id}@example.com",
                password_hash="test-hash",
                role=AdminRole.SUPER_ADMIN,
                is_active=True,
            )
        )
        setup_session.commit()

    try:
        with Session(test_engine) as session:
            cached_target = session.get(Admin, target_id)
            assert cached_target.is_active is True

            with Session(test_engine) as concurrent_session:
                concurrent_target = concurrent_session.get(Admin, target_id)
                concurrent_target.is_active = False
                concurrent_session.commit()

            response = update_admin_activation_service(
                session,
                actor_admin_id=target_id,
                admin_id=target_id,
                payload=AdminActivationUpdateRequest(is_active=True),
            )

            assert response.is_active is True
            activity = session.scalar(
                select(AdminActivityLog).where(
                    AdminActivityLog.target_admin_id == target_id
                )
            )
            assert activity.action is AdminActivityAction.ACTIVATED
            assert activity.before_values == {"is_active": False}
            assert activity.after_values == {"is_active": True}
    finally:
        with Session(test_engine) as cleanup_session:
            cleanup_session.execute(
                delete(AdminActivityLog).where(
                    or_(
                        AdminActivityLog.actor_admin_id == target_id,
                        AdminActivityLog.target_admin_id == target_id,
                    )
                )
            )
            cleanup_session.execute(
                delete(Admin).where(Admin.id == target_id)
            )
            cleanup_session.commit()


def test_superadmin_can_list_activity_with_current_names_and_safe_fields(
    admin_management_client,
    db_session,
):
    reviewer = _create_admin(
        db_session,
        role=AdminRole.SUPER_ADMIN,
    )
    actor = _create_admin(
        db_session,
        name="Inactive Actor",
        is_active=False,
    )
    target = _create_admin(
        db_session,
        name="Inactive Target",
        is_active=False,
    )
    _create_activity(
        db_session,
        actor_admin_id=actor.id,
        target_admin_id=target.id,
        action=AdminActivityAction.PROFILE_UPDATED,
        before_values={"name": "Old Target"},
        after_values={"name": "Inactive Target"},
    )

    response = admin_management_client.get(
        "/api/admin/management/activity",
        headers=_auth_headers(reviewer),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    activity = body["items"][0]
    assert set(activity) == {
        "id",
        "actor_admin_id",
        "actor_admin_name",
        "target_admin_id",
        "target_admin_name",
        "action",
        "source",
        "before_values",
        "after_values",
        "created_at",
    }
    assert activity["actor_admin_id"] == str(actor.id)
    assert activity["actor_admin_name"] == "Inactive Actor"
    assert activity["target_admin_id"] == str(target.id)
    assert activity["target_admin_name"] == "Inactive Target"
    assert activity["source"] == AdminActivitySource.API.value
    assert activity["before_values"]["name"] == "Old Target"
    assert activity["after_values"]["name"] == "Inactive Target"
    safe_value_fields = {"name", "email", "role", "is_active"}
    assert set(activity["before_values"]) <= safe_value_fields
    assert set(activity["after_values"]) <= safe_value_fields
    assert "password_hash" not in response.text
    assert "secret-test-hash" not in response.text


def test_bootstrap_activity_has_null_actor_id_and_name(
    admin_management_client,
    db_session,
):
    reviewer = _create_admin(
        db_session,
        role=AdminRole.SUPER_ADMIN,
    )
    target = _create_admin(db_session, name="Bootstrap Target")
    _create_activity(
        db_session,
        actor_admin_id=None,
        target_admin_id=target.id,
        action=AdminActivityAction.ADMIN_CREATED,
        source=AdminActivitySource.BOOTSTRAP,
    )

    response = admin_management_client.get(
        "/api/admin/management/activity",
        headers=_auth_headers(reviewer),
    )

    assert response.status_code == 200
    activity = response.json()["items"][0]
    assert activity["actor_admin_id"] is None
    assert activity["actor_admin_name"] is None
    assert activity["target_admin_name"] == "Bootstrap Target"
    assert activity["source"] == AdminActivitySource.BOOTSTRAP.value


def test_ordinary_admin_cannot_list_activity(
    admin_management_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)

    response = admin_management_client.get(
        "/api/admin/management/activity",
        headers=_auth_headers(admin),
    )

    assert response.status_code == 403


def test_unauthenticated_request_cannot_list_activity(admin_management_client):
    response = admin_management_client.get(
        "/api/admin/management/activity"
    )

    assert response.status_code == 401


def test_inactive_superadmin_cannot_list_activity(
    admin_management_client,
    db_session,
):
    superadmin = _create_admin(
        db_session,
        role=AdminRole.SUPER_ADMIN,
        is_active=False,
    )

    response = admin_management_client.get(
        "/api/admin/management/activity",
        headers=_auth_headers(superadmin),
    )

    assert response.status_code == 401


def test_activity_filters_and_combined_filters(
    admin_management_client,
    db_session,
):
    reviewer = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    actor_a = _create_admin(db_session, name="Actor A")
    actor_b = _create_admin(db_session, name="Actor B")
    target_a = _create_admin(db_session, name="Target A")
    target_b = _create_admin(db_session, name="Target B")
    first_time = datetime(2025, 5, 1, 10, tzinfo=UTC)
    second_time = datetime(2025, 5, 1, 11, tzinfo=UTC)
    third_time = datetime(2025, 5, 1, 12, tzinfo=UTC)
    first = _create_activity(
        db_session,
        actor_admin_id=actor_a.id,
        target_admin_id=target_a.id,
        action=AdminActivityAction.ROLE_CHANGED,
        created_at=first_time,
    )
    second = _create_activity(
        db_session,
        actor_admin_id=actor_a.id,
        target_admin_id=target_b.id,
        action=AdminActivityAction.ACTIVATED,
        created_at=second_time,
    )
    third = _create_activity(
        db_session,
        actor_admin_id=actor_b.id,
        target_admin_id=target_a.id,
        action=AdminActivityAction.ROLE_CHANGED,
        created_at=third_time,
    )
    headers = _auth_headers(reviewer)

    cases = [
        ({"action": "ROLE_CHANGED"}, {first.id, third.id}),
        ({"actor_admin_id": str(actor_a.id)}, {first.id, second.id}),
        ({"target_admin_id": str(target_a.id)}, {first.id, third.id}),
        (
            {
                "action": "ROLE_CHANGED",
                "actor_admin_id": str(actor_a.id),
                "target_admin_id": str(target_a.id),
                "start_date": first_time.isoformat(),
                "end_date": second_time.isoformat(),
            },
            {first.id},
        ),
    ]
    for params, expected_ids in cases:
        response = admin_management_client.get(
            "/api/admin/management/activity",
            headers=headers,
            params=params,
        )

        assert response.status_code == 200
        assert {
            UUID(item["id"]) for item in response.json()["items"]
        } == expected_ids


def test_activity_date_filters_include_both_boundaries(
    admin_management_client,
    db_session,
):
    reviewer = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    actor = _create_admin(db_session)
    target = _create_admin(db_session)
    start = datetime(2025, 6, 1, 10, tzinfo=UTC)
    end = datetime(2025, 6, 1, 11, tzinfo=UTC)
    before = _create_activity(
        db_session,
        actor_admin_id=actor.id,
        target_admin_id=target.id,
        created_at=start - timedelta(seconds=1),
    )
    at_start = _create_activity(
        db_session,
        actor_admin_id=actor.id,
        target_admin_id=target.id,
        created_at=start,
    )
    at_end = _create_activity(
        db_session,
        actor_admin_id=actor.id,
        target_admin_id=target.id,
        created_at=end,
    )
    after = _create_activity(
        db_session,
        actor_admin_id=actor.id,
        target_admin_id=target.id,
        created_at=end + timedelta(seconds=1),
    )

    response = admin_management_client.get(
        "/api/admin/management/activity",
        headers=_auth_headers(reviewer),
        params={
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
        },
    )

    assert response.status_code == 200
    assert {
        UUID(item["id"]) for item in response.json()["items"]
    } == {at_start.id, at_end.id}
    assert before.id not in {
        UUID(item["id"]) for item in response.json()["items"]
    }
    assert after.id not in {
        UUID(item["id"]) for item in response.json()["items"]
    }


@pytest.mark.parametrize(
    ("filter_name", "expected_included", "expected_excluded"),
    [
        ("start_date", {1, 2}, {0}),
        ("end_date", {0, 1}, {2}),
    ],
)
def test_activity_start_and_end_date_filters_work_individually(
    admin_management_client,
    db_session,
    filter_name,
    expected_included,
    expected_excluded,
):
    reviewer = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    actor = _create_admin(db_session)
    target = _create_admin(db_session)
    timestamps = [
        datetime(2025, 6, 2, hour, tzinfo=UTC)
        for hour in (9, 10, 11)
    ]
    activities = [
        _create_activity(
            db_session,
            actor_admin_id=actor.id,
            target_admin_id=target.id,
            created_at=timestamp,
        )
        for timestamp in timestamps
    ]
    response = admin_management_client.get(
        "/api/admin/management/activity",
        headers=_auth_headers(reviewer),
        params={
            filter_name: timestamps[1].isoformat(),
            "sort_order": "asc",
        },
    )

    assert response.status_code == 200
    returned_ids = {
        UUID(item["id"]) for item in response.json()["items"]
    }
    included_ids = {activities[index].id for index in expected_included}
    excluded_ids = {activities[index].id for index in expected_excluded}
    assert returned_ids == included_ids
    assert returned_ids.isdisjoint(excluded_ids)


@pytest.mark.parametrize("parameter", ["start_date", "end_date"])
def test_activity_rejects_timezone_naive_dates(
    admin_management_client,
    db_session,
    parameter,
):
    reviewer = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = admin_management_client.get(
        "/api/admin/management/activity",
        headers=_auth_headers(reviewer),
        params={parameter: "2025-06-01T10:00:00"},
    )

    assert response.status_code == 422


def test_activity_rejects_invalid_date_range(
    admin_management_client,
    db_session,
):
    reviewer = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = admin_management_client.get(
        "/api/admin/management/activity",
        headers=_auth_headers(reviewer),
        params={
            "start_date": "2025-06-01T11:00:00+00:00",
            "end_date": "2025-06-01T10:00:00+00:00",
        },
    )

    assert response.status_code == 422


def test_activity_equal_dates_match_after_timezone_normalization(
    admin_management_client,
    db_session,
):
    reviewer = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    actor = _create_admin(db_session)
    target = _create_admin(db_session)
    instant = datetime(2025, 6, 1, 10, tzinfo=UTC)
    activity = _create_activity(
        db_session,
        actor_admin_id=actor.id,
        target_admin_id=target.id,
        created_at=instant,
    )
    equivalent_offset = "2025-06-01T15:30:00+05:30"

    response = admin_management_client.get(
        "/api/admin/management/activity",
        headers=_auth_headers(reviewer),
        params={
            "start_date": equivalent_offset,
            "end_date": equivalent_offset,
        },
    )

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [
        str(activity.id)
    ]


@pytest.mark.parametrize(
    ("params", "expected_status"),
    [
        ({"page": "0"}, 422),
        ({"page_size": "0"}, 422),
        ({"page_size": "101"}, 422),
        ({"sort_order": "sideways"}, 422),
        ({"action": "UNKNOWN"}, 422),
    ],
)
def test_activity_query_parameters_are_validated(
    admin_management_client,
    db_session,
    params,
    expected_status,
):
    reviewer = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = admin_management_client.get(
        "/api/admin/management/activity",
        headers=_auth_headers(reviewer),
        params=params,
    )

    assert response.status_code == expected_status


def test_activity_pagination_and_empty_results(
    admin_management_client,
    db_session,
):
    reviewer = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    actor = _create_admin(db_session)
    target = _create_admin(db_session)
    for _ in range(3):
        _create_activity(
            db_session,
            actor_admin_id=actor.id,
            target_admin_id=target.id,
        )

    second_page = admin_management_client.get(
        "/api/admin/management/activity",
        headers=_auth_headers(reviewer),
        params={"page": 2, "page_size": 1},
    )
    assert second_page.status_code == 200
    assert second_page.json()["total"] == 3
    assert second_page.json()["page"] == 2
    assert second_page.json()["page_size"] == 1
    assert len(second_page.json()["items"]) == 1

    empty = admin_management_client.get(
        "/api/admin/management/activity",
        headers=_auth_headers(reviewer),
        params={"actor_admin_id": str(uuid4())},
    )
    assert empty.status_code == 200
    assert empty.json()["items"] == []
    assert empty.json()["total"] == 0


def test_activity_sorting_is_stable_for_matching_timestamps(
    admin_management_client,
    db_session,
):
    reviewer = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    actor = _create_admin(db_session)
    target = _create_admin(db_session)
    early_time = datetime(2025, 7, 1, 10, tzinfo=UTC)
    late_time = datetime(2025, 7, 1, 11, tzinfo=UTC)
    tied_ids = sorted([uuid4(), uuid4()])
    _create_activity(
        db_session,
        actor_admin_id=actor.id,
        target_admin_id=target.id,
        activity_id=tied_ids[1],
        created_at=late_time,
    )
    _create_activity(
        db_session,
        actor_admin_id=actor.id,
        target_admin_id=target.id,
        activity_id=tied_ids[0],
        created_at=late_time,
    )
    early = _create_activity(
        db_session,
        actor_admin_id=actor.id,
        target_admin_id=target.id,
        created_at=early_time,
    )

    ascending = admin_management_client.get(
        "/api/admin/management/activity",
        headers=_auth_headers(reviewer),
        params={"sort_order": "asc"},
    )
    descending = admin_management_client.get(
        "/api/admin/management/activity",
        headers=_auth_headers(reviewer),
        params={"sort_order": "desc"},
    )

    assert ascending.status_code == 200
    assert descending.status_code == 200
    ascending_ids = [UUID(item["id"]) for item in ascending.json()["items"]]
    descending_ids = [
        UUID(item["id"]) for item in descending.json()["items"]
    ]
    assert ascending_ids == [early.id, *tied_ids]
    assert descending_ids == [*tied_ids, early.id]
