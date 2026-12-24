import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.routes import admin_auth as admin_auth_route
from app.api.routes.admin_auth import router as admin_auth_router
from app.core import jwt as jwt_module
from app.core.config import Settings
from app.core.security import hash_password
from app.db.session import get_db
from app.models.admin import Admin, AdminRole
from app.models.department import Department
from app.models.refresh_session import RefreshSession
from app.models.worker import Worker
from app.services import admin_auth_service
from app.services.refresh_session_service import (
    create_refresh_session,
    revoke_refresh_session,
    rotate_refresh_session,
)

_ORIGIN = "https://admin.example.test"
_JWT_SECRET = "admin-refresh-test-jwt-secret-at-least-32-bytes"
_RATE_LIMIT_SECRET = "admin-refresh-test-rate-secret-at-least-32-bytes"
_PASSWORD = "Correct-admin-password-123!"


@pytest.fixture
def admin_auth_context(db_session, monkeypatch):
    settings = Settings(
        _env_file=None,
        app_env="test",
        cors_allowed_origins=_ORIGIN,
        jwt_secret_key=_JWT_SECRET,
        admin_login_rate_limit_secret=_RATE_LIMIT_SECRET,
    )
    monkeypatch.setattr(admin_auth_route, "get_settings", lambda: settings)
    monkeypatch.setattr(jwt_module, "get_settings", lambda: settings)
    monkeypatch.setattr(admin_auth_service, "get_settings", lambda: settings)

    app = FastAPI()
    app.include_router(admin_auth_router, prefix="/api/admin/auth")
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        yield client, db_session, settings
    app.dependency_overrides.clear()


def _create_admin(db_session, *, role=AdminRole.ADMIN):
    admin = Admin(
        name="Refresh Auth Admin",
        email=f"refresh-auth-{uuid4()}@example.com",
        password_hash=hash_password(_PASSWORD),
        role=role,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _create_worker(db_session):
    department = Department(name=f"Refresh Auth Department {uuid4()}")
    db_session.add(department)
    db_session.flush()
    worker = Worker(
        name="Refresh Auth Worker",
        phone_number=f"+1555{uuid4().int % 10**7:07d}",
        department_id=department.id,
    )
    db_session.add(worker)
    db_session.flush()
    return worker


def _login(client, admin):
    return client.post(
        "/api/admin/auth/login",
        json={"email": admin.email, "password": _PASSWORD},
        headers={"Origin": _ORIGIN},
    )


def _set_cookie(client, name, value):
    client.cookies.set(
        name,
        value,
        path="/api/admin/auth",
    )


def _refresh_session_for_token(db_session, refresh_token):
    token_hash = hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()
    return db_session.scalar(
        select(RefreshSession).where(RefreshSession.token_hash == token_hash)
    )


@pytest.mark.parametrize("role", [AdminRole.ADMIN, AdminRole.SUPER_ADMIN])
def test_admin_roles_login_and_receive_refresh_cookie(
    admin_auth_context,
    role,
):
    client, db_session, _ = admin_auth_context
    admin = _create_admin(db_session, role=role)

    response = _login(client, admin)

    assert response.status_code == 200
    assert set(response.json()) == {"access_token", "token_type"}
    refresh_token = response.cookies.get("admin_refresh_token")
    assert refresh_token
    assert refresh_token != response.json()["access_token"]
    assert refresh_token not in response.text
    session = _refresh_session_for_token(db_session, refresh_token)
    assert session is not None
    assert session.admin_id == admin.id
    assert session.worker_id is None

    cookie_header = response.headers["set-cookie"].lower()
    assert "httponly" in cookie_header
    assert "path=/api/admin/auth" in cookie_header
    assert "samesite=lax" in cookie_header
    assert "domain=" not in cookie_header
    assert "secure" not in cookie_header

    refresh_response = client.post(
        "/api/admin/auth/refresh",
        headers={"Origin": _ORIGIN},
    )
    assert refresh_response.status_code == 200
    assert refresh_response.cookies.get("admin_refresh_token")
    assert (
        jwt_module.decode_access_token(
            refresh_response.json()["access_token"]
        )["sub"]
        == str(admin.id)
    )


def test_successful_refresh_rotates_cookie_and_returns_new_access_token(
    admin_auth_context,
):
    client, db_session, _ = admin_auth_context
    admin = _create_admin(db_session)
    login_response = _login(client, admin)
    old_refresh_token = login_response.cookies.get("admin_refresh_token")

    response = client.post(
        "/api/admin/auth/refresh",
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 200
    assert set(response.json()) == {"access_token", "token_type"}
    new_refresh_token = response.cookies.get("admin_refresh_token")
    assert new_refresh_token
    assert new_refresh_token != old_refresh_token
    assert new_refresh_token not in response.text

    old_session = _refresh_session_for_token(db_session, old_refresh_token)
    new_session = _refresh_session_for_token(db_session, new_refresh_token)
    assert old_session.revoked_at is not None
    assert old_session.replaced_by_id == new_session.id
    assert new_session.admin_id == admin.id
    assert new_session.family_id == old_session.family_id

    payload = jwt_module.decode_access_token(response.json()["access_token"])
    assert payload["sub"] == str(admin.id)
    assert payload["token_version"] == admin.token_version


@pytest.mark.parametrize("failure", ["invalid", "expired", "revoked", "reused"])
def test_invalid_refreshes_return_401_and_clear_cookie(
    admin_auth_context,
    failure,
):
    client, db_session, _ = admin_auth_context
    admin = _create_admin(db_session)
    refresh_token = "invalid-refresh-token"

    if failure != "invalid":
        created = create_refresh_session(db_session, admin_id=admin.id)
        refresh_token = created.refresh_token
        if failure == "expired":
            session = _refresh_session_for_token(db_session, refresh_token)
            session.idle_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            db_session.commit()
        elif failure == "revoked":
            assert revoke_refresh_session(
                db_session,
                refresh_token=refresh_token,
                expected_account_type="admin",
            )
        else:
            rotate_refresh_session(
                db_session,
                refresh_token=refresh_token,
                expected_account_type="admin",
            )

    _set_cookie(client, "admin_refresh_token", refresh_token)
    response = client.post(
        "/api/admin/auth/refresh",
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 401
    assert set(response.json()) == {"detail"}
    assert refresh_token not in response.text
    cookie_header = response.headers["set-cookie"].lower()
    assert "admin_refresh_token=" in cookie_header
    assert "max-age=0" in cookie_header
    assert "path=/api/admin/auth" in cookie_header
    assert "httponly" in cookie_header


def test_worker_refresh_session_is_not_consumed_by_admin_refresh(
    admin_auth_context,
):
    client, db_session, _ = admin_auth_context
    worker = _create_worker(db_session)
    worker_session = create_refresh_session(db_session, worker_id=worker.id)
    _set_cookie(client, "admin_refresh_token", worker_session.refresh_token)

    response = client.post(
        "/api/admin/auth/refresh",
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 401
    stored = _refresh_session_for_token(
        db_session,
        worker_session.refresh_token,
    )
    assert stored is not None
    assert stored.worker_id == worker.id
    assert stored.revoked_at is None
    assert stored.replaced_by_id is None


def test_logout_revokes_only_admin_session_and_clears_admin_cookie(
    admin_auth_context,
):
    client, db_session, _ = admin_auth_context
    admin = _create_admin(db_session)
    admin_session = create_refresh_session(db_session, admin_id=admin.id)
    worker = _create_worker(db_session)
    worker_session = create_refresh_session(db_session, worker_id=worker.id)
    _set_cookie(client, "admin_refresh_token", admin_session.refresh_token)
    _set_cookie(client, "worker_refresh_token", worker_session.refresh_token)

    response = client.post(
        "/api/admin/auth/logout",
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 204
    assert response.content == b""
    assert _refresh_session_for_token(
        db_session,
        admin_session.refresh_token,
    ).revoked_at is not None
    assert _refresh_session_for_token(
        db_session,
        worker_session.refresh_token,
    ).revoked_at is None
    cookie_header = response.headers["set-cookie"].lower()
    assert "admin_refresh_token=" in cookie_header
    assert "max-age=0" in cookie_header
    assert "path=/api/admin/auth" in cookie_header
    assert "httponly" in cookie_header
    assert "samesite=lax" in cookie_header
    assert "domain=" not in cookie_header
    assert "secure" not in cookie_header


@pytest.mark.parametrize("cookie_value", [None, "invalid-refresh-token"])
def test_logout_succeeds_when_cookie_is_missing_or_invalid(
    admin_auth_context,
    cookie_value,
):
    client, _, _ = admin_auth_context
    if cookie_value is not None:
        _set_cookie(client, "admin_refresh_token", cookie_value)

    response = client.post(
        "/api/admin/auth/logout",
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 204
    assert "admin_refresh_token=" in response.headers["set-cookie"]
    assert "path=/api/admin/auth" in response.headers["set-cookie"].lower()


@pytest.mark.parametrize(
    ("app_env", "same_site", "secure_expected"),
    [
        ("development", "lax", False),
        ("production", "none", True),
    ],
)
def test_login_cookie_flags_match_environment(
    admin_auth_context,
    app_env,
    same_site,
    secure_expected,
):
    client, db_session, settings = admin_auth_context
    settings.app_env = app_env
    settings.admin_refresh_cookie_samesite = same_site
    admin = _create_admin(db_session)

    response = _login(client, admin)

    assert response.status_code == 200
    cookie_header = response.headers["set-cookie"].lower()
    assert "path=/api/admin/auth" in cookie_header
    assert "httponly" in cookie_header
    assert f"samesite={same_site}" in cookie_header
    assert ("secure" in cookie_header) is secure_expected
    assert "domain=" not in cookie_header

    logout_response = client.post(
        "/api/admin/auth/logout",
        headers={"Origin": _ORIGIN},
    )
    assert logout_response.status_code == 204
    cleared_cookie_header = logout_response.headers["set-cookie"].lower()
    assert "path=/api/admin/auth" in cleared_cookie_header
    assert "httponly" in cleared_cookie_header
    assert f"samesite={same_site}" in cleared_cookie_header
    assert ("secure" in cleared_cookie_header) is secure_expected
    assert "domain=" not in cleared_cookie_header


@pytest.mark.parametrize(
    ("endpoint", "origin"),
    [
        ("login", None),
        ("login", "https://untrusted.example.test"),
        ("refresh", None),
        ("refresh", "https://untrusted.example.test"),
        ("logout", None),
        ("logout", "https://untrusted.example.test"),
    ],
)
def test_cookie_auth_endpoints_reject_missing_or_untrusted_origin(
    admin_auth_context,
    endpoint,
    origin,
):
    client, db_session, _ = admin_auth_context
    admin = _create_admin(db_session)
    if endpoint != "login":
        session = create_refresh_session(db_session, admin_id=admin.id)
        _set_cookie(client, "admin_refresh_token", session.refresh_token)

    headers = {"Origin": origin} if origin is not None else {}
    if endpoint == "login":
        response = client.post(
            "/api/admin/auth/login",
            json={"email": admin.email, "password": _PASSWORD},
            headers=headers,
        )
    else:
        response = client.post(
            f"/api/admin/auth/{endpoint}",
            headers=headers,
        )

    assert response.status_code == 403
    if endpoint != "login":
        stored = _refresh_session_for_token(
            db_session,
            session.refresh_token,
        )
        assert stored.revoked_at is None
        assert stored.replaced_by_id is None


def test_login_origin_rejection_does_not_create_refresh_session(
    admin_auth_context,
):
    client, db_session, _ = admin_auth_context
    admin = _create_admin(db_session)

    response = client.post(
        "/api/admin/auth/login",
        json={"email": admin.email, "password": _PASSWORD},
        headers={"Origin": "https://untrusted.example.test"},
    )

    assert response.status_code == 403
    assert db_session.scalar(select(RefreshSession.id)) is None
