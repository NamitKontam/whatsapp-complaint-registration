import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.routes import worker_auth as worker_auth_route
from app.api.routes.worker_auth import router as worker_auth_router
from app.core import worker_jwt
from app.core.config import Settings
from app.db.session import get_db
from app.models.admin import Admin
from app.models.department import Department
from app.models.refresh_session import RefreshSession
from app.models.worker import Worker
from app.services.refresh_session_service import (
    create_refresh_session,
    revoke_refresh_session,
    rotate_refresh_session,
)
from app.services.worker_otp_service import WorkerOtpAuthenticationResult

_ORIGIN = "https://worker.example.test"
_WORKER_SECRET = "worker-refresh-test-secret-at-least-32-bytes"
_ADMIN_SECRET = "worker-refresh-admin-secret-at-least-32-bytes"
_PHONE = "+12025550123"


@pytest.fixture
def worker_refresh_context(db_session, monkeypatch):
    settings = Settings(
        _env_file=None,
        app_env="test",
        cors_allowed_origins=_ORIGIN,
        jwt_secret_key=_ADMIN_SECRET,
        worker_jwt_secret_key=_WORKER_SECRET,
    )
    monkeypatch.setattr(worker_auth_route, "get_settings", lambda: settings)
    monkeypatch.setattr(worker_jwt, "get_settings", lambda: settings)

    app = FastAPI()
    app.include_router(worker_auth_router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        yield client, db_session, settings
    app.dependency_overrides.clear()


def _create_worker(db_session, *, is_active=True):
    department = Department(name=f"Worker Refresh Department {uuid4()}")
    db_session.add(department)
    db_session.flush()
    worker = Worker(
        name="Worker Refresh Worker",
        phone_number=f"+1555{uuid4().int % 10**7:07d}",
        department_id=department.id,
        is_active=is_active,
    )
    db_session.add(worker)
    db_session.flush()
    return worker


def _create_admin(db_session):
    admin = Admin(
        name="Worker Refresh Admin",
        email=f"worker-refresh-admin-{uuid4()}@example.com",
        password_hash="unused-test-password-hash",
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _set_cookie(client, name, value):
    client.cookies.set(name, value, path="/api/worker/auth")


def _stored_session(db_session, refresh_token):
    token_hash = hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()
    return db_session.scalar(
        select(RefreshSession).where(RefreshSession.token_hash == token_hash)
    )


def test_successful_otp_verification_sets_worker_refresh_cookie(
    worker_refresh_context,
    monkeypatch,
):
    client, db_session, _ = worker_refresh_context
    worker = _create_worker(db_session)
    worker.phone_number = _PHONE
    db_session.commit()
    monkeypatch.setattr(
        worker_auth_route,
        "verify_worker_otp",
        lambda _db, **_kwargs: WorkerOtpAuthenticationResult(
            worker_id=worker.id,
            token_version=worker.token_version,
        ),
    )

    response = client.post(
        "/api/worker/auth/verify-otp",
        json={
            "phone_number": _PHONE,
            "otp": "123456",
            "login_request_id": str(uuid4()),
        },
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 200
    assert set(response.json()) == {"access_token", "token_type"}
    refresh_token = response.cookies.get("worker_refresh_token")
    assert refresh_token
    assert refresh_token not in response.text
    session = _stored_session(db_session, refresh_token)
    assert session is not None
    assert session.worker_id == worker.id
    assert session.admin_id is None

    cookie_header = response.headers["set-cookie"].lower()
    assert "httponly" in cookie_header
    assert "path=/api/worker/auth" in cookie_header
    assert "samesite=lax" in cookie_header
    assert "secure" not in cookie_header
    assert "domain=" not in cookie_header


def test_successful_worker_refresh_rotates_cookie_and_preserves_claims(
    worker_refresh_context,
):
    client, db_session, _ = worker_refresh_context
    worker = _create_worker(db_session)
    initial = create_refresh_session(db_session, worker_id=worker.id)
    _set_cookie(client, "worker_refresh_token", initial.refresh_token)

    response = client.post(
        "/api/worker/auth/refresh",
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 200
    assert set(response.json()) == {"access_token", "token_type"}
    rotated_token = response.cookies.get("worker_refresh_token")
    assert rotated_token
    assert rotated_token != initial.refresh_token
    assert rotated_token not in response.text

    payload = worker_jwt.decode_worker_access_token(
        response.json()["access_token"]
    )
    assert payload is not None
    assert payload["sub"] == str(worker.id)
    assert payload["aud"] == "worker"
    assert payload["token_type"] == "worker"
    assert payload["token_version"] == worker.token_version

    old_session = _stored_session(db_session, initial.refresh_token)
    new_session = _stored_session(db_session, rotated_token)
    assert old_session.revoked_at is not None
    assert old_session.replaced_by_id == new_session.id
    assert new_session.family_id == old_session.family_id


@pytest.mark.parametrize("failure", ["invalid", "expired", "revoked", "reused"])
def test_invalid_worker_refreshes_return_401_and_clear_cookie(
    worker_refresh_context,
    failure,
):
    client, db_session, _ = worker_refresh_context
    worker = _create_worker(db_session)
    refresh_token = "invalid-worker-refresh-token"

    if failure != "invalid":
        created = create_refresh_session(db_session, worker_id=worker.id)
        refresh_token = created.refresh_token
        if failure == "expired":
            session = _stored_session(db_session, refresh_token)
            session.idle_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            db_session.commit()
        elif failure == "revoked":
            revoke_refresh_session(
                db_session,
                refresh_token=refresh_token,
                expected_account_type="worker",
            )
        else:
            rotate_refresh_session(
                db_session,
                refresh_token=refresh_token,
                expected_account_type="worker",
            )

    _set_cookie(client, "worker_refresh_token", refresh_token)
    response = client.post(
        "/api/worker/auth/refresh",
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 401
    assert set(response.json()) == {"detail"}
    assert refresh_token not in response.text
    cookie_header = response.headers["set-cookie"].lower()
    assert "worker_refresh_token=" in cookie_header
    assert "max-age=0" in cookie_header
    assert "path=/api/worker/auth" in cookie_header
    assert "httponly" in cookie_header


def test_admin_refresh_token_is_rejected_without_consuming_admin_session(
    worker_refresh_context,
):
    client, db_session, _ = worker_refresh_context
    admin = _create_admin(db_session)
    admin_session = create_refresh_session(db_session, admin_id=admin.id)
    _set_cookie(client, "worker_refresh_token", admin_session.refresh_token)

    response = client.post(
        "/api/worker/auth/refresh",
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 401
    stored = _stored_session(db_session, admin_session.refresh_token)
    assert stored.admin_id == admin.id
    assert stored.worker_id is None
    assert stored.revoked_at is None
    assert stored.replaced_by_id is None


def test_worker_logout_revokes_only_worker_session(
    worker_refresh_context,
):
    client, db_session, _ = worker_refresh_context
    worker = _create_worker(db_session)
    worker_session = create_refresh_session(db_session, worker_id=worker.id)
    admin = _create_admin(db_session)
    admin_session = create_refresh_session(db_session, admin_id=admin.id)
    _set_cookie(client, "worker_refresh_token", worker_session.refresh_token)
    _set_cookie(client, "admin_refresh_token", admin_session.refresh_token)

    response = client.post(
        "/api/worker/auth/logout",
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 204
    assert _stored_session(db_session, worker_session.refresh_token).revoked_at
    assert (
        _stored_session(db_session, admin_session.refresh_token).revoked_at
        is None
    )
    cookie_header = response.headers["set-cookie"].lower()
    assert "worker_refresh_token=" in cookie_header
    assert "max-age=0" in cookie_header
    assert "path=/api/worker/auth" in cookie_header
    assert "httponly" in cookie_header
    assert "domain=" not in cookie_header


@pytest.mark.parametrize("cookie_value", [None, "invalid-worker-refresh-token"])
def test_worker_logout_is_idempotent(
    worker_refresh_context,
    cookie_value,
):
    client, _, _ = worker_refresh_context
    if cookie_value is not None:
        _set_cookie(client, "worker_refresh_token", cookie_value)

    response = client.post(
        "/api/worker/auth/logout",
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 204
    assert "worker_refresh_token=" in response.headers["set-cookie"]
    assert "path=/api/worker/auth" in response.headers["set-cookie"].lower()


@pytest.mark.parametrize(
    ("app_env", "same_site", "secure_expected"),
    [
        ("development", "lax", False),
        ("production", "none", True),
    ],
)
def test_worker_cookie_flags_match_environment(
    worker_refresh_context,
    app_env,
    same_site,
    secure_expected,
):
    client, db_session, settings = worker_refresh_context
    settings.app_env = app_env
    settings.worker_refresh_cookie_samesite = same_site
    worker = _create_worker(db_session)
    session = create_refresh_session(db_session, worker_id=worker.id)
    _set_cookie(client, "worker_refresh_token", session.refresh_token)

    response = client.post(
        "/api/worker/auth/logout",
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 204
    cookie_header = response.headers["set-cookie"].lower()
    assert "worker_refresh_token=" in cookie_header
    assert "path=/api/worker/auth" in cookie_header
    assert "httponly" in cookie_header
    assert f"samesite={same_site}" in cookie_header
    assert ("secure" in cookie_header) is secure_expected
    assert "domain=" not in cookie_header


@pytest.mark.parametrize(
    ("endpoint", "origin"),
    [
        ("verify-otp", None),
        ("verify-otp", "https://untrusted.example.test"),
        ("refresh", None),
        ("refresh", "https://untrusted.example.test"),
        ("logout", None),
        ("logout", "https://untrusted.example.test"),
    ],
)
def test_worker_cookie_auth_endpoints_reject_missing_or_untrusted_origin(
    worker_refresh_context,
    monkeypatch,
    endpoint,
    origin,
):
    client, db_session, _ = worker_refresh_context
    worker = _create_worker(db_session)
    if endpoint == "verify-otp":
        monkeypatch.setattr(
            worker_auth_route,
            "verify_worker_otp",
            lambda _db, **_kwargs: WorkerOtpAuthenticationResult(
                worker_id=worker.id,
                token_version=worker.token_version,
            ),
        )
        payload = {
            "phone_number": worker.phone_number,
            "otp": "123456",
            "login_request_id": str(uuid4()),
        }
        response = client.post(
            "/api/worker/auth/verify-otp",
            json=payload,
            headers={} if origin is None else {"Origin": origin},
        )
    else:
        session = create_refresh_session(db_session, worker_id=worker.id)
        _set_cookie(client, "worker_refresh_token", session.refresh_token)
        response = client.post(
            f"/api/worker/auth/{endpoint}",
            headers={} if origin is None else {"Origin": origin},
        )

    assert response.status_code == 403
