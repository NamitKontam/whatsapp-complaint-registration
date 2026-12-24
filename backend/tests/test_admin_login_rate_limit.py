import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier, Lock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.api.routes import admin_auth as admin_auth_route
from app.api.routes.admin_auth import router as admin_auth_router
from app.core.config import Settings
from app.core.security import hash_password
from app.db.session import get_db
from app.models.admin import Admin, AdminRole
from app.models.admin_login_rate_limit import AdminLoginRateLimitBucket
from app.models.worker_otp_rate_limit import WorkerOtpRateLimitBucket
from app.services import admin_auth_service

_RATE_LIMIT_SECRET = "admin-login-rate-limit-test-secret-32-bytes"
_PASSWORD = "Correct-admin-password-123!"
_ADMIN_ORIGIN = "https://admin.example.test"
_PERSISTENCE_IP = "198.51.100.15"
_CONCURRENT_IP = "198.51.100.16"


def _settings(
    *,
    pair_limit: int = 2,
    ip_limit: int = 5,
    window_seconds: int = 900,
) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        cors_allowed_origins=_ADMIN_ORIGIN,
        admin_login_rate_limit_secret=_RATE_LIMIT_SECRET,
        admin_login_account_ip_failure_limit=pair_limit,
        admin_login_ip_failure_limit=ip_limit,
        admin_login_rate_limit_window_seconds=window_seconds,
    )


def _create_admin(
    db: Session,
    *,
    email: str | None = None,
    password: str = _PASSWORD,
    is_active: bool = True,
) -> Admin:
    admin = Admin(
        name="Rate Limit Admin",
        email=email or f"rate-limit-{uuid4()}@example.com",
        password_hash=hash_password(password),
        role=AdminRole.ADMIN,
        is_active=is_active,
    )
    db.add(admin)
    db.flush()
    return admin


def _rate_limit_rows(db: Session) -> list[AdminLoginRateLimitBucket]:
    return list(
        db.scalars(
            select(AdminLoginRateLimitBucket).order_by(
                AdminLoginRateLimitBucket.scope,
            )
        )
    )


@pytest.fixture
def configured_rate_limiter(monkeypatch):
    monkeypatch.setattr(
        admin_auth_service,
        "get_settings",
        lambda: _settings(),
    )


@pytest.fixture
def committed_admin_factory(test_engine):
    created_admins = []

    def create(client_ip: str) -> tuple[UUID, str]:
        with Session(test_engine) as session:
            admin = _create_admin(session)
            admin_id, email = admin.id, admin.email
            session.commit()
        created_admins.append((admin_id, email, client_ip))
        return admin_id, email

    yield create

    with Session(test_engine) as cleanup:
        for admin_id, email, client_ip in created_admins:
            digests = [
                admin_auth_service._admin_login_key_digest(
                    _RATE_LIMIT_SECRET.encode(),
                    scope="ACCOUNT_IP",
                    value=f"{email}\0{client_ip}",
                ),
                admin_auth_service._admin_login_key_digest(
                    _RATE_LIMIT_SECRET.encode(),
                    scope="IP",
                    value=client_ip,
                ),
            ]
            cleanup.execute(
                delete(AdminLoginRateLimitBucket).where(
                    AdminLoginRateLimitBucket.key_digest.in_(digests)
                )
            )
            cleanup.execute(delete(Admin).where(Admin.id == admin_id))
        cleanup.commit()


def test_failed_admin_logins_throttle_account_ip_pair_and_ip(
    db_session,
    configured_rate_limiter,
    monkeypatch,
):
    admin = _create_admin(db_session)
    verification_calls = 0

    def reject_password(*_args):
        nonlocal verification_calls
        verification_calls += 1
        return False

    monkeypatch.setattr(admin_auth_service, "verify_password", reject_password)

    for _ in range(2):
        assert (
            admin_auth_service.authenticate_admin(
                db_session,
                email=admin.email,
                password="incorrect",
                client_ip="198.51.100.10",
            )
            is None
        )
    assert verification_calls == 2

    assert (
        admin_auth_service.authenticate_admin(
            db_session,
            email=admin.email,
            password="incorrect",
            client_ip="198.51.100.10",
        )
        is None
    )
    assert verification_calls == 2
    assert {row.scope: row.failure_count for row in _rate_limit_rows(db_session)} == {
        "ACCOUNT_IP": 2,
        "IP": 2,
    }


def test_account_identifier_is_normalized_before_hmac_digest(
    db_session,
    configured_rate_limiter,
    monkeypatch,
):
    admin = _create_admin(db_session, email=f"normalized-{uuid4()}@example.com")
    monkeypatch.setattr(
        admin_auth_service,
        "verify_password",
        lambda *_args: False,
    )
    client_ip = "198.51.100.20"

    admin_auth_service.authenticate_admin(
        db_session,
        email=f"  {admin.email.upper()}  ",
        password="incorrect",
        client_ip=client_ip,
    )

    expected_digest = admin_auth_service._admin_login_key_digest(
        _RATE_LIMIT_SECRET.encode(),
        scope="ACCOUNT_IP",
        value=f"{admin.email}\0{client_ip}",
    )
    account_bucket = db_session.scalar(
        select(AdminLoginRateLimitBucket).where(
            AdminLoginRateLimitBucket.scope == "ACCOUNT_IP",
        )
    )
    assert account_bucket is not None
    assert account_bucket.key_digest == expected_digest


def test_account_pair_limit_does_not_create_global_account_lockout(
    db_session,
    configured_rate_limiter,
    monkeypatch,
):
    admin = _create_admin(db_session)
    verification_ips = []

    def reject_password(_password, _password_hash):
        verification_ips.append("called")
        return False

    monkeypatch.setattr(admin_auth_service, "verify_password", reject_password)
    for _ in range(2):
        admin_auth_service.authenticate_admin(
            db_session,
            email=admin.email,
            password="incorrect",
            client_ip="198.51.100.11",
        )

    admin_auth_service.authenticate_admin(
        db_session,
        email=admin.email,
        password="incorrect",
        client_ip="198.51.100.12",
    )

    assert len(verification_ips) == 3


def test_ip_limit_applies_across_different_account_identifiers(
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        admin_auth_service,
        "get_settings",
        lambda: _settings(pair_limit=5, ip_limit=2),
    )
    verification_calls = 0

    def reject_password(*_args):
        nonlocal verification_calls
        verification_calls += 1
        return False

    monkeypatch.setattr(admin_auth_service, "verify_password", reject_password)
    admins = [_create_admin(db_session) for _ in range(3)]
    for admin in admins:
        admin_auth_service.authenticate_admin(
            db_session,
            email=admin.email,
            password="incorrect",
            client_ip="198.51.100.18",
        )

    assert verification_calls == 2
    ip_bucket = db_session.scalar(
        select(AdminLoginRateLimitBucket).where(
            AdminLoginRateLimitBucket.scope == "IP",
        )
    )
    assert ip_bucket is not None
    assert ip_bucket.failure_count == 2


def test_rate_limit_window_expiration_allows_new_failures(
    db_session,
    configured_rate_limiter,
    monkeypatch,
):
    admin = _create_admin(db_session)
    verification_calls = 0

    def reject_password(*_args):
        nonlocal verification_calls
        verification_calls += 1
        return False

    monkeypatch.setattr(admin_auth_service, "verify_password", reject_password)
    for _ in range(2):
        admin_auth_service.authenticate_admin(
            db_session,
            email=admin.email,
            password="incorrect",
            client_ip="198.51.100.13",
        )

    db_session.execute(
        update(AdminLoginRateLimitBucket).values(
            window_expires_at=datetime(2000, 1, 1, tzinfo=UTC),
            window_started_at=datetime(1999, 12, 31, 23, 45, tzinfo=UTC),
        )
    )
    db_session.flush()

    admin_auth_service.authenticate_admin(
        db_session,
        email=admin.email,
        password="incorrect",
        client_ip="198.51.100.13",
    )

    assert verification_calls == 3
    assert {row.failure_count for row in _rate_limit_rows(db_session)} == {1}


def test_successful_login_does_not_count_as_failure(
    db_session,
    configured_rate_limiter,
):
    admin = _create_admin(db_session)

    authenticated = admin_auth_service.authenticate_admin(
        db_session,
        email=admin.email,
        password=_PASSWORD,
        client_ip="198.51.100.14",
    )

    assert authenticated is not None
    assert authenticated.id == admin.id
    assert _rate_limit_rows(db_session) == []


def test_successful_login_clears_pair_failures_but_preserves_ip_history(
    db_session,
    configured_rate_limiter,
    monkeypatch,
):
    admin = _create_admin(db_session)
    monkeypatch.setattr(
        admin_auth_service,
        "verify_password",
        lambda candidate, stored_hash: (
            candidate == _PASSWORD and stored_hash == admin.password_hash
        ),
    )
    client_ip = "198.51.100.19"

    assert (
        admin_auth_service.authenticate_admin(
            db_session,
            email=admin.email,
            password="incorrect",
            client_ip=client_ip,
        )
        is None
    )
    assert admin_auth_service.authenticate_admin(
        db_session,
        email=admin.email,
        password=_PASSWORD,
        client_ip=client_ip,
    )

    rows = {row.scope: row for row in _rate_limit_rows(db_session)}
    assert set(rows) == {"IP"}
    assert rows["IP"].failure_count == 1
    assert admin.email not in rows["IP"].key_digest


def test_rate_limit_persists_across_database_sessions(
    test_engine,
    monkeypatch,
    committed_admin_factory,
):
    monkeypatch.setattr(
        admin_auth_service,
        "get_settings",
        lambda: _settings(pair_limit=1),
    )
    _, email = committed_admin_factory(_PERSISTENCE_IP)

    with Session(test_engine) as first_session:
        admin_auth_service.authenticate_admin(
            first_session,
            email=email,
            password="incorrect",
            client_ip=_PERSISTENCE_IP,
        )

    verification_calls = 0

    def reject_password(*_args):
        nonlocal verification_calls
        verification_calls += 1
        return False

    monkeypatch.setattr(admin_auth_service, "verify_password", reject_password)
    with Session(test_engine) as second_session:
        result = admin_auth_service.authenticate_admin(
            second_session,
            email=email,
            password="incorrect",
            client_ip=_PERSISTENCE_IP,
        )

    assert result is None
    assert verification_calls == 0


def test_concurrent_failed_logins_cannot_bypass_threshold(
    test_engine,
    monkeypatch,
    committed_admin_factory,
):
    settings = _settings(pair_limit=3, ip_limit=100)
    monkeypatch.setattr(
        admin_auth_service,
        "get_settings",
        lambda: settings,
    )
    _, email = committed_admin_factory(_CONCURRENT_IP)

    barrier = Barrier(8)
    verification_lock = Lock()
    verification_calls = 0

    def reject_password(*_args):
        nonlocal verification_calls
        with verification_lock:
            verification_calls += 1
        time.sleep(0.03)
        return False

    monkeypatch.setattr(admin_auth_service, "verify_password", reject_password)

    def attempt_login(_):
        with Session(test_engine) as session:
            barrier.wait(timeout=10)
            return admin_auth_service.authenticate_admin(
                session,
                email=email,
                password="incorrect",
                client_ip=_CONCURRENT_IP,
            )

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(attempt_login, range(8)))

    assert results == [None] * 8
    assert verification_calls == 3

    with Session(test_engine) as verification:
        digests = [
            admin_auth_service._admin_login_key_digest(
                _RATE_LIMIT_SECRET.encode(),
                scope="ACCOUNT_IP",
                value=f"{email}\0{_CONCURRENT_IP}",
            ),
            admin_auth_service._admin_login_key_digest(
                _RATE_LIMIT_SECRET.encode(),
                scope="IP",
                value=_CONCURRENT_IP,
            ),
        ]
        counts = {
            row.scope: row.failure_count
            for row in verification.scalars(
                select(AdminLoginRateLimitBucket).where(
                    AdminLoginRateLimitBucket.key_digest.in_(digests)
                )
            )
        }
        assert counts == {"ACCOUNT_IP": 3, "IP": 3}


def test_unknown_and_inactive_accounts_return_same_generic_login_error(
    db_session,
    monkeypatch,
):
    settings = _settings()
    monkeypatch.setattr(
        admin_auth_service,
        "get_settings",
        lambda: settings,
    )
    from app.core import jwt as jwt_module

    monkeypatch.setattr(
        jwt_module,
        "get_settings",
        lambda: Settings(
            _env_file=None,
            jwt_secret_key="test-admin-login-rate-limit-jwt-secret",
        ),
    )
    monkeypatch.setattr(
        admin_auth_route,
        "get_settings",
        lambda: settings,
    )
    inactive_admin = _create_admin(db_session, is_active=False)
    active_admin = _create_admin(db_session)

    app = FastAPI()
    app.include_router(admin_auth_router, prefix="/api/admin/auth")
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(
        app,
        client=("127.0.0.1", 50000),
        headers={"Origin": _ADMIN_ORIGIN},
    ) as client:
        unknown = client.post(
            "/api/admin/auth/login",
            json={"email": "unknown-account@example.com", "password": "bad"},
        )
        inactive = client.post(
            "/api/admin/auth/login",
            json={"email": inactive_admin.email, "password": _PASSWORD},
        )
        incorrect = client.post(
            "/api/admin/auth/login",
            json={"email": inactive_admin.email, "password": "bad"},
        )
        wrong_password = client.post(
            "/api/admin/auth/login",
            json={"email": active_admin.email, "password": "bad"},
        )

    assert (
        unknown.status_code
        == inactive.status_code
        == incorrect.status_code
        == wrong_password.status_code
        == 401
    )
    assert (
        unknown.json()
        == inactive.json()
        == incorrect.json()
        == wrong_password.json()
        == {"detail": "Invalid email or password"}
    )


def test_admin_login_failures_do_not_touch_worker_otp_rate_limit_buckets(
    db_session,
    configured_rate_limiter,
    monkeypatch,
):
    admin = _create_admin(db_session)
    worker_otp_bucket_count = db_session.scalar(
        select(func.count(WorkerOtpRateLimitBucket.id))
    )
    monkeypatch.setattr(
        admin_auth_service,
        "verify_password",
        lambda *_args: False,
    )

    admin_auth_service.authenticate_admin(
        db_session,
        email=admin.email,
        password="incorrect",
        client_ip="198.51.100.17",
    )

    assert db_session.scalar(
        select(func.count(WorkerOtpRateLimitBucket.id))
    ) == worker_otp_bucket_count
    assert len(_rate_limit_rows(db_session)) == 2


def test_production_requires_a_non_default_rate_limit_secret():
    with pytest.raises(ValueError, match="ADMIN_LOGIN_RATE_LIMIT_SECRET"):
        Settings(_env_file=None, app_env="production")


def test_admin_login_uses_resolved_ip_for_ip_and_account_ip_buckets(
    db_session,
    configured_rate_limiter,
    monkeypatch,
):
    admin = _create_admin(db_session)
    route_settings = _settings()
    route_settings.trusted_proxy_ips = "10.0.0.0/8"
    monkeypatch.setattr(
        admin_auth_route,
        "get_settings",
        lambda: route_settings,
    )
    monkeypatch.setattr(
        admin_auth_service,
        "verify_password",
        lambda *_args: False,
    )
    test_app = FastAPI()
    test_app.include_router(admin_auth_router, prefix="/api/admin/auth")
    test_app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(
        test_app,
        client=("10.0.0.2", 54321),
        headers={"Origin": _ADMIN_ORIGIN},
    )

    response = client.post(
        "/api/admin/auth/login",
        json={"email": admin.email, "password": "incorrect"},
        headers={"X-Forwarded-For": "203.0.113.10, 10.0.0.1"},
    )

    assert response.status_code == 401
    resolved_ip = "203.0.113.10"
    secret = _RATE_LIMIT_SECRET.encode()
    expected_digests = {
        (
            "ACCOUNT_IP",
            admin_auth_service._admin_login_key_digest(
                secret,
                scope="ACCOUNT_IP",
                value=(
                    f"{admin_auth_service.normalize_admin_email(admin.email)}"
                    f"\0{resolved_ip}"
                ),
            ),
        ),
        (
            "IP",
            admin_auth_service._admin_login_key_digest(
                secret,
                scope="IP",
                value=resolved_ip,
            ),
        ),
    }

    assert {
        (row.scope, row.key_digest) for row in _rate_limit_rows(db_session)
    } == expected_digests
