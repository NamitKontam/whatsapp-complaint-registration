from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.core import jwt as jwt_module
from app.core.jwt import create_access_token
from app.db.session import get_db
from app.main import app
from app.models.admin import Admin, AdminRole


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
