import base64
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient

from app.api.routes import worker_auth as worker_auth_route
from app.core import jwt as admin_jwt
from app.core import worker_jwt
from app.core.config import Settings
from app.db.session import get_db
from app.main import app
from app.models.admin import Admin, AdminRole
from app.models.department import Department
from app.models.outbound_whatsapp_message import OutboundWhatsAppMessage
from app.models.worker import Worker
from app.models.worker_otp_challenge import (
    WorkerOtpChallenge,
    WorkerOtpDeliveryState,
)
from app.schemas.worker_auth import WorkerOtpVerifyRequest
from app.services import worker_otp_service
from app.services.worker_otp_encryption import (
    decrypt_worker_otp_delivery_material,
)

_ADMIN_SECRET = "worker-auth-admin-secret-value-at-least-32-bytes"
_WORKER_SECRET = "worker-auth-signing-secret-value-at-least-32-bytes"
_OTP_SECRET = "worker-auth-otp-digest-secret-at-least-32-bytes"
_OTP_ENCRYPTION_KEY = base64.b64encode(b"a" * 32).decode()
_PHONE = "+12025550123"
_CLIENT_IP = "198.51.100.20"


@pytest.fixture
def worker_auth_context(db_session, monkeypatch):
    settings = Settings(
        _env_file=None,
        app_env="test",
        jwt_secret_key=_ADMIN_SECRET,
        worker_jwt_secret_key=_WORKER_SECRET,
        worker_otp_digest_secret=_OTP_SECRET,
        worker_otp_encryption_key=_OTP_ENCRYPTION_KEY,
        worker_otp_delivery_mode="whatsapp_template",
        worker_otp_auth_template_name="worker_login_otp",
        worker_otp_auth_template_language_code="en_US",
        whatsapp_access_token="test-token",
        whatsapp_phone_number_id="test-phone-id",
        whatsapp_api_version="v99.0",
    )
    monkeypatch.setattr(admin_jwt, "get_settings", lambda: settings)
    monkeypatch.setattr(worker_jwt, "get_settings", lambda: settings)
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: settings,
    )
    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        client = TestClient(
            app,
            client=(_CLIENT_IP, 54321),
        )
        yield SimpleNamespace(
            client=client,
            db=db_session,
            settings=settings,
        )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)


def _create_worker(
    db_session,
    *,
    phone_number=_PHONE,
    is_active=True,
):
    department = Department(name=f"Worker Auth Department {uuid4()}")
    db_session.add(department)
    db_session.flush()
    worker = Worker(
        name=f"Worker Auth {uuid4()}",
        phone_number=phone_number,
        department_id=department.id,
        is_active=is_active,
    )
    db_session.add(worker)
    db_session.flush()
    return worker


def _create_admin(db_session):
    admin = Admin(
        name="Worker Auth Admin",
        email=f"worker-auth-{uuid4()}@example.com",
        password_hash="unused-test-password-hash",
        role=AdminRole.SUPER_ADMIN,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _worker_token(worker):
    return worker_jwt.create_worker_access_token(
        str(worker.id),
        worker.token_version,
    )


def _auth_header(token):
    return {"Authorization": f"Bearer {token}"}


def _request_otp(context, phone_number=_PHONE):
    return context.client.post(
        "/api/worker/auth/request-otp",
        json={"phone_number": phone_number},
    )


def _verify_otp(context, otp):
    return context.client.post(
        "/api/worker/auth/verify-otp",
        json={"phone_number": _PHONE, "otp": otp},
    )


def _challenge(context, worker):
    return (
        context.db.query(WorkerOtpChallenge)
        .filter_by(worker_id=worker.id)
        .one()
    )


def _otp_code(context, worker):
    challenge = _challenge(context, worker)
    return decrypt_worker_otp_delivery_material(
        challenge.delivery_ciphertext,
        worker_id=challenge.worker_id,
        challenge_id=challenge.id,
        purpose=challenge.purpose,
        settings=context.settings,
    )


def _mark_api_accepted(context, challenge):
    challenge.delivery_state = WorkerOtpDeliveryState.API_ACCEPTED
    challenge.delivery_ciphertext = None
    context.db.commit()


def test_unknown_and_inactive_workers_get_same_generic_otp_response(
    worker_auth_context,
):
    context = worker_auth_context
    _create_worker(context.db, is_active=False)

    unknown = _request_otp(context, "+12025550124")
    inactive = _request_otp(context)

    assert unknown.status_code == inactive.status_code == 202
    assert unknown.json() == inactive.json()
    assert context.db.query(WorkerOtpChallenge).count() == 0


def test_otp_request_never_returns_code_and_rate_limit_is_generic(
    worker_auth_context,
):
    context = worker_auth_context
    _create_worker(context.db)
    _create_worker(context.db, phone_number="+12025550124")
    context.settings.worker_otp_request_phone_limit = 10
    context.settings.worker_otp_request_ip_limit = 1

    first = context.client.post(
        "/api/worker/auth/request-otp",
        json={"phone_number": _PHONE},
        headers={"X-Forwarded-For": "203.0.113.1"},
    )
    limited = context.client.post(
        "/api/worker/auth/request-otp",
        json={"phone_number": "+12025550124"},
        headers={"X-Forwarded-For": "203.0.113.2"},
    )

    assert first.status_code == limited.status_code == 202
    assert first.json() == limited.json()
    worker = context.db.query(Worker).filter_by(phone_number=_PHONE).one()
    challenge = _challenge(context, worker)
    otp = _otp_code(context, worker)
    outbound = (
        context.db.query(OutboundWhatsAppMessage)
        .filter_by(worker_otp_challenge_id=challenge.id)
        .one()
    )
    assert otp not in first.text
    assert otp not in limited.text
    assert challenge.delivery_state is WorkerOtpDeliveryState.QUEUED
    assert outbound.body is None
    assert outbound.interactive_buttons is None


def test_otp_request_remains_generic_while_delivery_is_queued(
    worker_auth_context,
):
    context = worker_auth_context
    worker = _create_worker(context.db)

    response = _request_otp(context)

    assert response.status_code == 202
    assert response.json() == {
        "message": (
            "If the phone number is registered and active, "
            "an OTP will be sent."
        ),
    }
    assert _challenge(context, worker).delivery_state is WorkerOtpDeliveryState.QUEUED


def test_otp_schema_preserves_leading_zeroes():
    request = WorkerOtpVerifyRequest(
        phone_number=_PHONE,
        otp="000042",
    )

    assert request.otp == "000042"


def test_verification_issues_separate_worker_token_and_safe_profile(
    worker_auth_context,
):
    context = worker_auth_context
    worker = _create_worker(context.db)
    requested = _request_otp(context)
    otp = _otp_code(context, worker)
    _mark_api_accepted(context, _challenge(context, worker))

    assert requested.status_code == 202
    verified = _verify_otp(context, otp)

    assert verified.status_code == 200
    assert otp not in verified.text
    token = verified.json()["access_token"]
    claims = worker_jwt.decode_worker_access_token(token)
    assert claims["sub"] == str(worker.id)
    assert claims["aud"] == "worker"
    assert claims["token_type"] == "worker"
    assert claims["token_version"] == worker.token_version

    profile = context.client.get(
        "/api/worker/me",
        headers=_auth_header(token),
    )
    assert profile.status_code == 200
    assert profile.json() == {
        "id": str(worker.id),
        "name": worker.name,
        "phone_number": _PHONE,
        "department_id": str(worker.department_id),
        "department_name": worker.department.name,
        "is_active": True,
    }
    assert "token_version" not in profile.json()
    assert "otp" not in profile.text.lower()


@pytest.mark.parametrize(
    "failure",
    ["incorrect", "expired", "consumed"],
)
def test_invalid_or_unusable_otp_never_issues_a_token(
    worker_auth_context,
    failure,
):
    context = worker_auth_context
    worker = _create_worker(context.db)
    _request_otp(context)
    otp = _otp_code(context, worker)
    challenge = _challenge(context, worker)
    _mark_api_accepted(context, challenge)

    if failure == "expired":
        now = datetime.now(UTC)
        challenge.created_at = now - timedelta(hours=1)
        challenge.expires_at = now - timedelta(seconds=1)
        context.db.commit()
        submitted = otp
    elif failure == "consumed":
        assert worker_otp_service.verify_worker_otp(
            context.db,
            phone_number=_PHONE,
            otp_code=otp,
            client_ip=_CLIENT_IP,
        ).worker_id == worker.id
        submitted = otp
    else:
        submitted = "000000" if otp != "000000" else "000001"

    response = _verify_otp(context, submitted)

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid phone number or OTP"
    assert "access_token" not in response.json()
    assert otp not in response.text


@pytest.mark.parametrize(
    "delivery_state",
    [
        WorkerOtpDeliveryState.QUEUED,
        WorkerOtpDeliveryState.FAILED,
        WorkerOtpDeliveryState.UNCERTAIN,
    ],
)
def test_nonaccepted_delivery_states_cannot_authenticate(
    worker_auth_context,
    delivery_state,
):
    context = worker_auth_context
    worker = _create_worker(context.db)
    _request_otp(context)
    challenge = _challenge(context, worker)
    challenge.delivery_state = delivery_state
    if delivery_state is not WorkerOtpDeliveryState.QUEUED:
        challenge.delivery_ciphertext = None
    context.db.commit()

    response = _verify_otp(context, "123456")

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid phone number or OTP"


def test_malformed_otp_validation_does_not_echo_submitted_value(
    worker_auth_context,
):
    secret_value = "x12345"
    response = worker_auth_context.client.post(
        "/api/worker/auth/verify-otp",
        json={"phone_number": _PHONE, "otp": secret_value},
    )

    assert response.status_code == 422
    assert secret_value not in response.text


def test_unknown_worker_verification_uses_generic_authentication_error(
    worker_auth_context,
):
    response = _verify_otp(worker_auth_context, "123456")

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid phone number or OTP"


@pytest.mark.parametrize(
    "case",
    [
        "invalid_signature",
        "expired",
        "wrong_audience",
        "wrong_type",
        "missing_subject",
        "malformed_subject",
    ],
)
def test_worker_dependency_rejects_invalid_worker_jwts(
    worker_auth_context,
    case,
):
    context = worker_auth_context
    _create_worker(context.db)
    now = datetime.now(UTC)
    payload = {
        "sub": str(context.db.query(Worker).one().id),
        "aud": "worker",
        "token_type": "worker",
        "token_version": 0,
        "iat": now,
        "exp": now + timedelta(minutes=5),
    }
    signing_key = _WORKER_SECRET
    if case == "invalid_signature":
        signing_key = "different-worker-key-that-is-at-least-32-bytes"
    elif case == "expired":
        payload["exp"] = now - timedelta(seconds=1)
    elif case == "wrong_audience":
        payload["aud"] = "admin"
    elif case == "wrong_type":
        payload["token_type"] = "admin"
    elif case == "missing_subject":
        payload.pop("sub")
    elif case == "malformed_subject":
        payload["sub"] = "not-a-uuid"
    token = jwt.encode(payload, signing_key, algorithm="HS256")

    response = context.client.get(
        "/api/worker/me",
        headers=_auth_header(token),
    )

    assert response.status_code == 401


def test_worker_token_is_rejected_by_admin_and_admin_token_by_worker(
    worker_auth_context,
):
    context = worker_auth_context
    worker = _create_worker(context.db)
    admin = _create_admin(context.db)

    worker_on_admin_endpoint = context.client.get(
        "/api/admin/workers",
        headers=_auth_header(_worker_token(worker)),
    )
    admin_on_worker_endpoint = context.client.get(
        "/api/worker/me",
        headers=_auth_header(
            admin_jwt.create_access_token(
                str(admin.id),
                admin.token_version,
            )
        ),
    )

    assert worker_on_admin_endpoint.status_code == 401
    assert admin_on_worker_endpoint.status_code == 401


def test_admin_decoder_rejects_worker_claims_even_with_matching_signature(
    worker_auth_context,
):
    now = datetime.now(UTC)
    worker_shaped_token = jwt.encode(
        {
            "sub": str(uuid4()),
            "aud": "worker",
            "token_type": "worker",
            "token_version": 0,
            "iat": now,
            "exp": now + timedelta(minutes=5),
        },
        _ADMIN_SECRET,
        algorithm="HS256",
    )

    assert admin_jwt.decode_access_token(worker_shaped_token) is None


def test_worker_signing_fails_without_worker_key_instead_of_falling_back(
    worker_auth_context,
    monkeypatch,
):
    settings_without_worker_key = Settings(
        _env_file=None,
        jwt_secret_key=_ADMIN_SECRET,
    )
    monkeypatch.setattr(
        worker_jwt,
        "get_settings",
        lambda: settings_without_worker_key,
    )

    with pytest.raises(RuntimeError, match="WORKER_JWT_SECRET_KEY"):
        worker_jwt.create_worker_access_token(str(uuid4()), 0)


def test_worker_token_rejected_after_worker_deactivation(
    worker_auth_context,
):
    context = worker_auth_context
    worker = _create_worker(context.db)
    token = _worker_token(worker)
    admin = _create_admin(context.db)

    response = context.client.patch(
        f"/api/admin/workers/{worker.id}/status",
        json={"is_active": False},
        headers=_auth_header(
            admin_jwt.create_access_token(
                str(admin.id),
                admin.token_version,
            )
        ),
    )

    assert response.status_code == 200
    assert worker.token_version == 1
    assert context.client.get(
        "/api/worker/me",
        headers=_auth_header(token),
    ).status_code == 401


def test_noop_worker_updates_do_not_increment_token_version(
    worker_auth_context,
):
    context = worker_auth_context
    worker = _create_worker(context.db)
    admin = _create_admin(context.db)
    headers = _auth_header(
        admin_jwt.create_access_token(
            str(admin.id),
            admin.token_version,
        )
    )

    renamed = context.client.patch(
        f"/api/admin/workers/{worker.id}",
        json={"name": "Renamed"},
        headers=headers,
    )
    deactivated = context.client.patch(
        f"/api/admin/workers/{worker.id}/status",
        json={"is_active": False},
        headers=headers,
    )
    reactivated = context.client.patch(
        f"/api/admin/workers/{worker.id}/status",
        json={"is_active": True},
        headers=headers,
    )

    assert renamed.status_code == 200
    assert deactivated.status_code == reactivated.status_code == 200
    assert worker.token_version == 1


def test_phone_change_revokes_worker_token_transactionally(
    worker_auth_context,
):
    context = worker_auth_context
    worker = _create_worker(context.db)
    token = _worker_token(worker)
    admin = _create_admin(context.db)

    response = context.client.patch(
        f"/api/admin/workers/{worker.id}",
        json={"phone_number": "+1 (202) 555-0199"},
        headers=_auth_header(
            admin_jwt.create_access_token(
                str(admin.id),
                admin.token_version,
            )
        ),
    )

    assert response.status_code == 200
    assert response.json()["phone_number"] == "+12025550199"
    assert worker.token_version == 1
    assert context.client.get(
        "/api/worker/me",
        headers=_auth_header(token),
    ).status_code == 401


@pytest.mark.parametrize("race", ["phone_change", "deactivation"])
def test_token_issued_from_consumption_snapshot_is_rejected_after_race(
    worker_auth_context,
    monkeypatch,
    race,
):
    context = worker_auth_context
    worker = _create_worker(context.db)
    _request_otp(context)
    otp = _otp_code(context, worker)
    _mark_api_accepted(context, _challenge(context, worker))
    issue_token = worker_auth_route.create_worker_access_token

    def mutate_worker_then_issue(worker_id, token_version):
        current_worker = context.db.get(Worker, worker.id)
        if race == "phone_change":
            current_worker.phone_number = "+12025550199"
        else:
            current_worker.is_active = False
        current_worker.token_version += 1
        context.db.commit()
        return issue_token(worker_id, token_version)

    monkeypatch.setattr(
        worker_auth_route,
        "create_worker_access_token",
        mutate_worker_then_issue,
    )

    verified = _verify_otp(context, otp)

    assert verified.status_code == 200
    token = verified.json()["access_token"]
    assert worker_jwt.decode_worker_access_token(token)["token_version"] == 0
    assert worker.token_version == 1
    assert context.client.get(
        "/api/worker/me",
        headers=_auth_header(token),
    ).status_code == 401


def test_inactive_worker_cannot_authenticate_or_verify(
    worker_auth_context,
):
    context = worker_auth_context
    worker = _create_worker(context.db, is_active=False)
    token = _worker_token(worker)
    requested = _request_otp(context)
    verified = _verify_otp(context, "123456")

    assert requested.status_code == 202
    assert context.db.query(WorkerOtpChallenge).count() == 0
    assert verified.status_code == 401
    assert context.client.get(
        "/api/worker/me",
        headers=_auth_header(token),
    ).status_code == 401
