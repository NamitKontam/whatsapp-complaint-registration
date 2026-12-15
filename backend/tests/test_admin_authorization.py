from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.api.dependencies import require_admin_role
from app.core import jwt as jwt_module
from app.core.jwt import create_access_token, decode_access_token
from app.db.session import get_db
from app.models.admin import Admin, AdminRole


@pytest.fixture
def superadmin_guard_client(db_session, monkeypatch):
    settings = SimpleNamespace(
        jwt_secret_key="test-admin-authorization-secret-value-32-bytes",
        jwt_algorithm="HS256",
        access_token_expire_minutes=30,
    )
    monkeypatch.setattr(jwt_module, "get_settings", lambda: settings)

    test_app = FastAPI()
    superadmin_guard = require_admin_role(AdminRole.SUPER_ADMIN)

    @test_app.get("/superadmin")
    def read_superadmin_resource(
        current_admin: Admin = Depends(superadmin_guard),
    ):
        return {
            "id": str(current_admin.id),
            "role": current_admin.role.value,
        }

    test_app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(test_app) as client:
        yield client
    test_app.dependency_overrides.clear()


def _create_admin(db_session, *, role, is_active=True):
    admin = Admin(
        name="Authorization Admin",
        email=f"authorization-{uuid4()}@example.com",
        password_hash="test-hash",
        role=role,
        is_active=is_active,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _authorization_headers(admin):
    return {
        "Authorization": f"Bearer {create_access_token(str(admin.id))}",
    }


def test_superadmin_role_guard_allows_active_superadmin(
    superadmin_guard_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)

    response = superadmin_guard_client.get(
        "/superadmin",
        headers=_authorization_headers(admin),
    )

    assert response.status_code == 200
    assert response.json() == {
        "id": str(admin.id),
        "role": AdminRole.SUPER_ADMIN.value,
    }


def test_superadmin_role_guard_rejects_active_admin(
    superadmin_guard_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)

    response = superadmin_guard_client.get(
        "/superadmin",
        headers=_authorization_headers(admin),
    )

    assert response.status_code == 403


def test_superadmin_role_guard_rejects_unauthenticated_request(
    superadmin_guard_client,
):
    response = superadmin_guard_client.get("/superadmin")

    assert response.status_code == 401


def test_superadmin_role_guard_rejects_inactive_admin(
    superadmin_guard_client,
    db_session,
):
    admin = _create_admin(
        db_session,
        role=AdminRole.SUPER_ADMIN,
        is_active=False,
    )

    response = superadmin_guard_client.get(
        "/superadmin",
        headers=_authorization_headers(admin),
    )

    assert response.status_code == 401


@pytest.mark.parametrize("role", [None, "UNSUPPORTED"])
def test_superadmin_role_guard_rejects_missing_or_unsupported_role(role):
    role_guard = require_admin_role(AdminRole.SUPER_ADMIN)

    with pytest.raises(HTTPException) as exc_info:
        role_guard(current_admin=SimpleNamespace(role=role))

    assert exc_info.value.status_code == 403


def test_database_role_change_and_deactivation_apply_to_existing_token(
    superadmin_guard_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    token = create_access_token(str(admin.id))
    headers = {"Authorization": f"Bearer {token}"}

    assert "role" not in decode_access_token(token)
    assert superadmin_guard_client.get(
        "/superadmin",
        headers=headers,
    ).status_code == 403

    db_session.execute(
        update(Admin)
        .where(Admin.id == admin.id)
        .values(role=AdminRole.SUPER_ADMIN)
        .execution_options(synchronize_session=False)
    )
    db_session.expire(admin, ["role"])

    promoted_response = superadmin_guard_client.get(
        "/superadmin",
        headers=headers,
    )
    assert promoted_response.status_code == 200

    db_session.execute(
        update(Admin)
        .where(Admin.id == admin.id)
        .values(is_active=False)
        .execution_options(synchronize_session=False)
    )
    db_session.expire(admin, ["is_active"])

    deactivated_response = superadmin_guard_client.get(
        "/superadmin",
        headers=headers,
    )
    assert deactivated_response.status_code == 401
