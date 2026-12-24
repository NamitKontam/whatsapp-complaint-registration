import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.dependencies import require_admin_role
from app.api.routes import admin_auth as admin_auth_route
from app.api.routes.admin_auth import (
    admin_auth_validation_exception_handler,
)
from app.api.routes.admin_auth import (
    router as admin_auth_router,
)
from app.core import jwt as jwt_module
from app.core.config import Settings
from app.core.jwt import create_access_token, decode_access_token
from app.core.security import hash_password, verify_password
from app.db.session import get_db
from app.models.admin import Admin, AdminRole
from app.models.admin_activity_log import (
    AdminActivityAction,
    AdminActivityLog,
    AdminActivitySource,
)
from app.schemas.admin_auth import (
    MAX_ADMIN_PASSWORD_LENGTH,
    AdminPasswordChangeRequest,
)
from app.services.admin_auth_service import change_admin_password

TEST_JWT_SECRET = "test-admin-authorization-secret-value-32-bytes"
ADMIN_ORIGIN = "https://admin.example.test"
_MISSING = object()


@pytest.mark.parametrize(
    "payload",
    [
        {
            "current_password": "c" * (MAX_ADMIN_PASSWORD_LENGTH + 1),
            "new_password": "ReplacementSecurePass456!",
        },
        {
            "current_password": "ExistingSecurePass123!",
            "new_password": "n" * (MAX_ADMIN_PASSWORD_LENGTH + 1),
        },
    ],
)
def test_password_change_schema_rejects_oversized_passwords(payload):
    with pytest.raises(ValidationError):
        AdminPasswordChangeRequest.model_validate(payload)


@pytest.fixture
def superadmin_guard_client(db_session, monkeypatch):
    settings = Settings(
        _env_file=None,
        app_env="test",
        cors_allowed_origins=ADMIN_ORIGIN,
        jwt_secret_key=TEST_JWT_SECRET,
        jwt_algorithm="HS256",
        access_token_expire_minutes=30,
        admin_login_rate_limit_secret=(
            "admin-authorization-rate-limit-secret-at-least-32-bytes"
        ),
    )
    monkeypatch.setattr(jwt_module, "get_settings", lambda: settings)
    monkeypatch.setattr(admin_auth_route, "get_settings", lambda: settings)

    test_app = FastAPI()
    test_app.add_exception_handler(
        RequestValidationError,
        admin_auth_validation_exception_handler,
    )
    test_app.include_router(admin_auth_router, prefix="/api/admin/auth")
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
    with TestClient(
        test_app,
        client=("127.0.0.1", 50000),
        headers={"Origin": ADMIN_ORIGIN},
    ) as client:
        yield client
    test_app.dependency_overrides.clear()


def _create_admin(
    db_session,
    *,
    role,
    name="Authorization Admin",
    email=None,
    password_hash="test-hash",
    is_active=True,
    token_version=0,
):
    admin = Admin(
        name=name,
        email=email or f"authorization-{uuid4()}@example.com",
        password_hash=password_hash,
        role=role,
        is_active=is_active,
        token_version=token_version,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _authorization_headers(admin):
    return {
        "Authorization": (
            f"Bearer {create_access_token(str(admin.id), admin.token_version)}"
        ),
    }


def _signed_token(admin_id, token_version=_MISSING):
    now = datetime.now(UTC)
    payload = {
        "sub": str(admin_id),
        "iat": now,
        "exp": now + timedelta(minutes=30),
    }
    if token_version is not _MISSING:
        payload["token_version"] = token_version
    return jwt.encode(payload, TEST_JWT_SECRET, algorithm="HS256")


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
    token = create_access_token(str(admin.id), admin.token_version)
    headers = {"Authorization": f"Bearer {token}"}

    assert "role" not in decode_access_token(token)
    assert decode_access_token(token)["token_version"] == admin.token_version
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


def test_login_issues_token_with_database_token_version(
    superadmin_guard_client,
    db_session,
):
    password = "A-valid-password-123"
    admin = Admin(
        name="Versioned Login Admin",
        email=f"versioned-login-{uuid4()}@example.com",
        password_hash=hash_password(password),
        role=AdminRole.ADMIN,
        is_active=True,
        token_version=7,
    )
    db_session.add(admin)
    db_session.flush()

    response = superadmin_guard_client.post(
        "/api/admin/auth/login",
        json={"email": admin.email, "password": password},
    )

    assert response.status_code == 200
    payload = decode_access_token(response.json()["access_token"])
    assert payload["sub"] == str(admin.id)
    assert payload["token_version"] == admin.token_version


@pytest.mark.parametrize(
    "token_version",
    ["0", 0.0, True, -1],
)
def test_superadmin_role_guard_rejects_malformed_token_version(
    superadmin_guard_client,
    db_session,
    token_version,
):
    admin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    token = _signed_token(admin.id, token_version)

    response = superadmin_guard_client.get(
        "/superadmin",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401


def test_superadmin_role_guard_rejects_missing_token_version(
    superadmin_guard_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    token = _signed_token(admin.id)

    response = superadmin_guard_client.get(
        "/superadmin",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401


def test_superadmin_role_guard_rejects_mismatched_token_version(
    superadmin_guard_client,
    db_session,
):
    admin = _create_admin(
        db_session,
        role=AdminRole.SUPER_ADMIN,
        token_version=4,
    )
    token = create_access_token(str(admin.id), admin.token_version - 1)

    response = superadmin_guard_client.get(
        "/superadmin",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401


def test_superadmin_role_guard_rejects_nonexistent_account(
    superadmin_guard_client,
):
    token = _signed_token(uuid4(), 0)

    response = superadmin_guard_client.get(
        "/superadmin",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401


def test_new_admin_records_default_to_token_version_zero(db_session):
    admin = Admin(
        name="Default Version Admin",
        email=f"default-version-{uuid4()}@example.com",
        password_hash="test-hash",
        role=AdminRole.ADMIN,
    )
    db_session.add(admin)
    db_session.flush()

    assert admin.token_version == 0


@pytest.mark.parametrize("role", [AdminRole.ADMIN, AdminRole.SUPER_ADMIN])
def test_get_me_returns_safe_typed_profile_for_each_role(
    superadmin_guard_client,
    db_session,
    role,
):
    admin = _create_admin(
        db_session,
        role=role,
        name="Current Admin",
        email="current.admin@example.com",
        token_version=3,
    )

    response = superadmin_guard_client.get(
        "/api/admin/auth/me",
        headers=_authorization_headers(admin),
    )

    assert response.status_code == 200
    assert response.json() == {
        "id": str(admin.id),
        "name": "Current Admin",
        "email": "current.admin@example.com",
        "role": role.value,
        "is_active": True,
    }
    assert "password_hash" not in response.json()
    assert "token_version" not in response.json()


@pytest.mark.parametrize(
    ("payload", "expected_name", "expected_email", "before_values", "after_values"),
    [
        (
            {"name": "  Updated Name "},
            "Updated Name",
            "before.profile@example.com",
            {"name": "Before Name"},
            {"name": "Updated Name"},
        ),
        (
            {"email": " New.Email@Example.COM "},
            "Before Name",
            "new.email@example.com",
            {"email": "before.profile@example.com"},
            {"email": "new.email@example.com"},
        ),
        (
            {
                "name": " New Name ",
                "email": " Another.Email@Example.COM ",
            },
            "New Name",
            "another.email@example.com",
            {
                "name": "Before Name",
                "email": "before.profile@example.com",
            },
            {
                "name": "New Name",
                "email": "another.email@example.com",
            },
        ),
    ],
)
def test_patch_me_updates_profile_and_audits_same_actor_and_target(
    superadmin_guard_client,
    db_session,
    payload,
    expected_name,
    expected_email,
    before_values,
    after_values,
):
    admin = _create_admin(
        db_session,
        role=AdminRole.ADMIN,
        name="Before Name",
        email="before.profile@example.com",
    )
    headers = _authorization_headers(admin)

    response = superadmin_guard_client.patch(
        "/api/admin/auth/me",
        headers=headers,
        json=payload,
    )

    assert response.status_code == 200
    assert response.json() == {
        "id": str(admin.id),
        "name": expected_name,
        "email": expected_email,
        "role": AdminRole.ADMIN.value,
        "is_active": True,
    }
    activity = db_session.scalar(
        select(AdminActivityLog).where(
            AdminActivityLog.target_admin_id == admin.id
        )
    )
    assert activity.actor_admin_id == admin.id
    assert activity.target_admin_id == admin.id
    assert activity.action is AdminActivityAction.PROFILE_UPDATED
    assert activity.source is AdminActivitySource.API
    assert activity.before_values == before_values
    assert activity.after_values == after_values
    assert superadmin_guard_client.get(
        "/api/admin/auth/me",
        headers=headers,
    ).status_code == 200


def test_patch_me_returns_conflict_for_duplicate_email(
    superadmin_guard_client,
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    _create_admin(
        db_session,
        role=AdminRole.ADMIN,
        email="already.used@example.com",
    )

    response = superadmin_guard_client.patch(
        "/api/admin/auth/me",
        headers=_authorization_headers(admin),
        json={"email": "already.used@example.com"},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "An Admin with this email already exists"
    assert admin.email != "already.used@example.com"


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "not-an-email"},
        {},
        {"name": None},
        {"email": None},
    ],
)
def test_patch_me_rejects_invalid_or_empty_profile_payloads(
    superadmin_guard_client,
    db_session,
    payload,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)

    response = superadmin_guard_client.patch(
        "/api/admin/auth/me",
        headers=_authorization_headers(admin),
        json=payload,
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("role", AdminRole.SUPER_ADMIN.value),
        ("is_active", False),
        ("password_hash", "not-allowed"),
        ("token_version", 99),
        ("admin_id", str(uuid4())),
    ],
)
def test_patch_me_rejects_protected_and_identity_fields(
    superadmin_guard_client,
    db_session,
    field,
    value,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)

    response = superadmin_guard_client.patch(
        "/api/admin/auth/me",
        headers=_authorization_headers(admin),
        json={"name": "Allowed Name", field: value},
    )

    assert response.status_code == 422


def test_patch_me_noop_does_not_create_activity(
    superadmin_guard_client,
    db_session,
):
    admin = _create_admin(
        db_session,
        role=AdminRole.ADMIN,
        name="Unchanged Name",
        email="unchanged@example.com",
    )

    response = superadmin_guard_client.patch(
        "/api/admin/auth/me",
        headers=_authorization_headers(admin),
        json={
            "name": "  Unchanged Name ",
            "email": " UNCHANGED@Example.com ",
        },
    )

    assert response.status_code == 200
    assert db_session.scalar(
        select(AdminActivityLog.id).where(
            AdminActivityLog.target_admin_id == admin.id
        )
    ) is None


@pytest.mark.parametrize(
    ("method", "payload"),
    [
        ("get", None),
        ("patch", {"name": "Updated"}),
    ],
)
def test_me_endpoints_reject_unauthenticated_requests(
    superadmin_guard_client,
    method,
    payload,
):
    request = getattr(superadmin_guard_client, method)
    if payload is None:
        response = request("/api/admin/auth/me")
    else:
        response = request("/api/admin/auth/me", json=payload)

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("method", "payload"),
    [
        ("get", None),
        ("patch", {"name": "Updated"}),
    ],
)
def test_me_endpoints_reject_inactive_admins(
    superadmin_guard_client,
    db_session,
    method,
    payload,
):
    admin = _create_admin(
        db_session,
        role=AdminRole.ADMIN,
        is_active=False,
    )
    request = getattr(superadmin_guard_client, method)
    response = (
        request(
            "/api/admin/auth/me",
            headers=_authorization_headers(admin),
            json=payload,
        )
        if payload is not None
        else request(
            "/api/admin/auth/me",
            headers=_authorization_headers(admin),
        )
    )

    assert response.status_code == 401


def test_password_change_updates_hash_and_invalidates_old_token(
    superadmin_guard_client,
    db_session,
):
    current_password = "ExistingSecurePass123!"
    new_password = "ReplacementSecurePass456!"
    admin = _create_admin(
        db_session,
        role=AdminRole.ADMIN,
        email="password-change@example.com",
        password_hash=hash_password(current_password),
        token_version=2,
    )
    old_hash = admin.password_hash
    headers = _authorization_headers(admin)

    response = superadmin_guard_client.patch(
        "/api/admin/auth/me/password",
        headers=headers,
        json={
            "current_password": current_password,
            "new_password": new_password,
        },
    )

    assert response.status_code == 204
    assert response.content == b""
    assert old_hash not in response.text
    assert current_password not in response.text
    assert new_password not in response.text
    assert admin.password_hash != old_hash
    assert admin.token_version == 3
    assert verify_password(new_password, admin.password_hash)
    assert not verify_password(current_password, admin.password_hash)
    assert superadmin_guard_client.get(
        "/api/admin/auth/me",
        headers=headers,
    ).status_code == 401

    assert db_session.scalar(
        select(AdminActivityLog.id).where(
            AdminActivityLog.target_admin_id == admin.id
        )
    ) is None

    old_login = superadmin_guard_client.post(
        "/api/admin/auth/login",
        json={"email": admin.email, "password": current_password},
    )
    assert old_login.status_code == 401
    new_login = superadmin_guard_client.post(
        "/api/admin/auth/login",
        json={"email": admin.email, "password": new_password},
    )
    assert new_login.status_code == 200
    assert current_password not in old_login.text
    assert new_password not in new_login.text
    assert old_hash not in new_login.text
    assert superadmin_guard_client.get(
        "/api/admin/auth/me",
        headers={
            "Authorization": f"Bearer {new_login.json()['access_token']}",
        },
    ).status_code == 200


def test_incorrect_current_password_preserves_password_and_session(
    superadmin_guard_client,
    db_session,
):
    current_password = "ExistingSecurePass123!"
    admin = _create_admin(
        db_session,
        role=AdminRole.ADMIN,
        password_hash=hash_password(current_password),
    )
    original_hash = admin.password_hash
    original_version = admin.token_version
    headers = _authorization_headers(admin)
    db_session.commit()

    response = superadmin_guard_client.patch(
        "/api/admin/auth/me/password",
        headers=headers,
        json={
            "current_password": "IncorrectCurrentPassword!",
            "new_password": "ReplacementSecurePass456!",
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Current password is incorrect"
    assert "IncorrectCurrentPassword!" not in response.text
    assert "ReplacementSecurePass456!" not in response.text
    assert admin.password_hash == original_hash
    assert admin.token_version == original_version
    assert verify_password(current_password, admin.password_hash)
    assert superadmin_guard_client.get(
        "/api/admin/auth/me",
        headers=headers,
    ).status_code == 200


@pytest.mark.parametrize(
    ("payload", "expected_status"),
    [
        (
            {
                "current_password": "ExistingSecurePass123!",
                "new_password": "short",
            },
            422,
        ),
        (
            {
                "current_password": "ExistingSecurePass123!",
                "new_password": "            ",
            },
            422,
        ),
        (
            {
                "current_password": "ExistingSecurePass123!",
                "new_password": "ExistingSecurePass123!",
            },
            422,
        ),
        ({"new_password": "ReplacementSecurePass456!"}, 422),
        ({"current_password": "ExistingSecurePass123!"}, 422),
        (
            {
                "current_password": "ExistingSecurePass123!",
                "new_password": "ReplacementSecurePass456!",
                "admin_id": str(uuid4()),
            },
            422,
        ),
    ],
)
def test_invalid_password_change_requests_do_not_mutate_account(
    superadmin_guard_client,
    db_session,
    payload,
    expected_status,
):
    current_password = "ExistingSecurePass123!"
    admin = _create_admin(
        db_session,
        role=AdminRole.ADMIN,
        password_hash=hash_password(current_password),
    )
    original_hash = admin.password_hash
    original_version = admin.token_version
    headers = _authorization_headers(admin)
    db_session.commit()

    response = superadmin_guard_client.patch(
        "/api/admin/auth/me/password",
        headers=headers,
        json=payload,
    )

    assert response.status_code == expected_status
    for password_field in ("current_password", "new_password"):
        password_value = payload.get(password_field)
        if password_value is not None:
            assert json.dumps(password_value) not in response.text
    assert original_hash not in response.text
    assert all(
        "input" not in error
        for error in response.json().get("detail", [])
    )
    assert admin.password_hash == original_hash
    assert admin.token_version == original_version
    assert verify_password(current_password, admin.password_hash)
    assert superadmin_guard_client.get(
        "/api/admin/auth/me",
        headers=headers,
    ).status_code == 200


def test_password_change_cannot_target_another_admin(
    superadmin_guard_client,
    db_session,
):
    current_password = "ExistingSecurePass123!"
    admin = _create_admin(
        db_session,
        role=AdminRole.ADMIN,
        password_hash=hash_password(current_password),
    )
    other_admin = _create_admin(
        db_session,
        role=AdminRole.ADMIN,
        password_hash=hash_password("OtherAdminsPassword123!"),
        token_version=8,
    )
    current_hash = admin.password_hash
    other_hash = other_admin.password_hash
    db_session.commit()

    response = superadmin_guard_client.patch(
        "/api/admin/auth/me/password",
        headers=_authorization_headers(admin),
        json={
            "current_password": current_password,
            "new_password": "ReplacementSecurePass456!",
            "admin_id": str(other_admin.id),
        },
    )

    assert response.status_code == 422
    assert current_password not in response.text
    assert "ReplacementSecurePass456!" not in response.text
    assert admin.password_hash == current_hash
    assert admin.token_version == 0
    assert other_admin.password_hash == other_hash
    assert other_admin.token_version == 8


@pytest.mark.parametrize(
    ("is_active", "authenticated"),
    [
        (True, False),
        (False, True),
    ],
)
def test_password_change_requires_an_active_authenticated_admin(
    superadmin_guard_client,
    db_session,
    is_active,
    authenticated,
):
    current_password = "ExistingSecurePass123!"
    admin = _create_admin(
        db_session,
        role=AdminRole.ADMIN,
        password_hash=hash_password(current_password),
        is_active=is_active,
    )
    original_hash = admin.password_hash
    original_version = admin.token_version
    request_headers = (
        _authorization_headers(admin)
        if authenticated
        else None
    )

    response = superadmin_guard_client.patch(
        "/api/admin/auth/me/password",
        headers=request_headers,
        json={
            "current_password": current_password,
            "new_password": "ReplacementSecurePass456!",
        },
    )

    assert response.status_code == 401
    assert admin.password_hash == original_hash
    assert admin.token_version == original_version


def test_password_change_rolls_back_hash_and_version_on_commit_failure(
    db_session,
    monkeypatch,
):
    current_password = "ExistingSecurePass123!"
    admin = _create_admin(
        db_session,
        role=AdminRole.ADMIN,
        password_hash=hash_password(current_password),
        token_version=4,
    )
    original_hash = admin.password_hash
    admin_id = admin.id
    db_session.commit()

    def fail_commit():
        raise RuntimeError("simulated password update failure")

    monkeypatch.setattr(db_session, "commit", fail_commit)
    with pytest.raises(RuntimeError, match="simulated password update failure"):
        change_admin_password(
            db_session,
            admin_id=admin_id,
            expected_token_version=4,
            current_password=current_password,
            new_password="ReplacementSecurePass456!",
        )

    db_session.expire_all()
    unchanged = db_session.scalar(select(Admin).where(Admin.id == admin_id))
    assert unchanged.password_hash == original_hash
    assert unchanged.token_version == 4
    assert verify_password(current_password, unchanged.password_hash)


def test_password_change_reloads_hash_for_concurrent_stale_request(test_engine):
    current_password = "ExistingSecurePass123!"
    first_new_password = "ReplacementSecurePass456!"
    second_new_password = "AnotherReplacement789!"
    admin_id = uuid4()
    admin = Admin(
        id=admin_id,
        name="Concurrent Password Admin",
        email=f"password-race-{admin_id}@example.com",
        password_hash=hash_password(current_password),
        role=AdminRole.ADMIN,
        is_active=True,
    )

    with Session(test_engine) as setup_session:
        setup_session.add(admin)
        setup_session.commit()

    try:
        with (
            Session(test_engine) as stale_session,
            Session(test_engine) as winning_session,
        ):
            stale_admin = stale_session.scalar(
                select(Admin).where(Admin.id == admin_id)
            )
            original_hash = stale_admin.password_hash

            change_admin_password(
                winning_session,
                admin_id=admin_id,
                expected_token_version=0,
                current_password=current_password,
                new_password=first_new_password,
            )

            assert stale_admin.password_hash == original_hash
            with pytest.raises(HTTPException) as exc_info:
                change_admin_password(
                    stale_session,
                    admin_id=admin_id,
                    expected_token_version=0,
                    current_password=current_password,
                    new_password=second_new_password,
                )
            assert exc_info.value.status_code == 400

            with pytest.raises(HTTPException) as stale_version_error:
                change_admin_password(
                    stale_session,
                    admin_id=admin_id,
                    expected_token_version=0,
                    current_password=first_new_password,
                    new_password=second_new_password,
                )
            assert stale_version_error.value.status_code == 401

        with Session(test_engine) as verification_session:
            updated_admin = verification_session.scalar(
                select(Admin).where(Admin.id == admin_id)
            )
            assert updated_admin.token_version == 1
            assert verify_password(
                first_new_password,
                updated_admin.password_hash,
            )
            assert not verify_password(
                second_new_password,
                updated_admin.password_hash,
            )
    finally:
        with Session(test_engine) as cleanup_session:
            persisted_admin = cleanup_session.get(Admin, admin_id)
            if persisted_admin is not None:
                cleanup_session.delete(persisted_admin)
                cleanup_session.commit()
