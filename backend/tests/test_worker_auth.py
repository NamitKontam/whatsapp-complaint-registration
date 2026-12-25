import asyncio
import base64
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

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
from app.models.complaint import Complaint, ComplaintStatus, ConversationState
from app.models.complaint_category import ComplaintCategory
from app.models.department import Department
from app.models.department_category import DepartmentCategory
from app.models.department_membership import DepartmentMembership
from app.models.outbound_whatsapp_message import OutboundWhatsAppMessage
from app.models.user import User
from app.models.worker import Worker
from app.models.worker_assignment import (
    WorkerAssignment,
    WorkerAssignmentStatus,
)
from app.models.worker_login_request import (
    WorkerLoginRequest,
    WorkerLoginRequestState,
)
from app.models.worker_otp_challenge import (
    WorkerOtpChallenge,
    WorkerOtpDeliveryState,
)
from app.schemas.whatsapp_message import IncomingWhatsAppMessage, MessageKind
from app.schemas.worker_auth import WorkerOtpVerifyRequest
from app.services import (
    whatsapp_outbox_service,
    worker_login_service,
    worker_otp_service,
)
from app.services.whatsapp_outbox_service import dispatch_outbound_message
from app.services.whatsapp_payload_service import NormalizedStatus
from app.services.whatsapp_status_service import process_whatsapp_status_callback
from app.services.worker_login_code import digest_worker_login_code
from app.services.worker_login_service import confirm_worker_login_request
from app.services.worker_otp_encryption import (
    decrypt_worker_otp_delivery_material,
)

_ADMIN_SECRET = "worker-auth-admin-secret-value-at-least-32-bytes"
_WORKER_SECRET = "worker-auth-signing-secret-value-at-least-32-bytes"
_OTP_SECRET = "worker-auth-otp-digest-secret-at-least-32-bytes"
_OTP_ENCRYPTION_KEY = base64.b64encode(b"a" * 32).decode()
_PHONE = "+12025550123"
_CLIENT_IP = "198.51.100.20"
_ORIGIN = "https://worker.example.test"


@pytest.fixture
def worker_auth_context(db_session, monkeypatch):
    settings = Settings(
        _env_file=None,
        app_env="test",
        cors_allowed_origins=_ORIGIN,
        jwt_secret_key=_ADMIN_SECRET,
        worker_jwt_secret_key=_WORKER_SECRET,
        worker_otp_digest_secret=_OTP_SECRET,
        worker_otp_encryption_key=_OTP_ENCRYPTION_KEY,
        worker_otp_delivery_mode="whatsapp_text",
        whatsapp_business_display_number="12025550999",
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
    monkeypatch.setattr(
        worker_login_service,
        "get_settings",
        lambda: settings,
    )
    monkeypatch.setattr(
        worker_auth_route,
        "get_settings",
        lambda: settings,
    )
    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        client = TestClient(
            app,
            client=(_CLIENT_IP, 54321),
            headers={"Origin": _ORIGIN},
        )
        yield SimpleNamespace(
            client=client,
            db=db_session,
            settings=settings,
            login_request_ids={},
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
        role=AdminRole.ADMIN,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _add_department_membership(db_session, admin, worker):
    membership = DepartmentMembership(
        department_id=worker.department_id,
        admin_id=admin.id,
        is_active=True,
    )
    db_session.add(membership)
    db_session.flush()
    return membership


def _worker_token(worker):
    return worker_jwt.create_worker_access_token(
        str(worker.id),
        worker.token_version,
    )


def _auth_header(token):
    return {"Authorization": f"Bearer {token}"}


def _request_otp(context, phone_number=_PHONE):
    response = context.client.post(
        "/api/worker/auth/request-otp",
        json={"phone_number": phone_number},
    )
    if response.status_code == 202:
        request = response.json()
        text = parse_qs(urlsplit(request["whatsapp_link"]).query)["text"][0]
        code = text.removeprefix("LOGIN ")
        context.login_request_ids[phone_number] = request["login_request_id"]
        confirm_worker_login_request(
            context.db,
            message=IncomingWhatsAppMessage(
                whatsapp_number=phone_number,
                whatsapp_message_id=f"wamid.test-{uuid4()}",
                timestamp=datetime.now(UTC),
                message_type=MessageKind.TEXT,
                text_content="[worker login command redacted]",
                is_worker_login_command=True,
                login_request_code_digest=digest_worker_login_code(
                    code,
                    context.settings,
                ),
            ),
        )
    return response


def _verify_otp(context, otp, phone_number=_PHONE):
    return context.client.post(
        "/api/worker/auth/verify-otp",
        json={
            "phone_number": phone_number,
            "otp": otp,
            "login_request_id": context.login_request_ids.get(
                phone_number,
                str(uuid4()),
            ),
        },
    )


def _challenge(context, worker):
    return context.db.query(WorkerOtpChallenge).filter_by(worker_id=worker.id).one()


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
    assert unknown.json()["message"] == inactive.json()["message"]
    assert unknown.json().keys() == inactive.json().keys()
    assert unknown.json()["whatsapp_link"].startswith("https://wa.me/12025550999?")
    assert context.db.query(WorkerOtpChallenge).count() == 0


def test_otp_request_never_returns_code_and_rate_limit_is_generic(
    worker_auth_context,
):
    context = worker_auth_context
    first_worker = _create_worker(context.db)
    rate_limited_worker = _create_worker(
        context.db,
        phone_number="+12025550124",
    )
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
    assert first.json()["message"] == limited.json()["message"]
    assert first.json().keys() == limited.json().keys()
    requests = context.db.query(WorkerLoginRequest).all()
    assert len(requests) == 1
    assert requests[0].worker_id == first_worker.id
    assert requests[0].worker_id != rate_limited_worker.id
    assert context.db.query(WorkerOtpChallenge).count() == 0
    assert "otp" not in first.json()
    assert "otp" not in limited.json()


def test_disabled_otp_request_returns_503_without_persisting_otp(
    worker_auth_context,
):
    context = worker_auth_context
    _create_worker(context.db)
    context.settings.worker_otp_delivery_mode = "disabled"

    response = context.client.post(
        "/api/worker/auth/request-otp",
        json={"phone_number": _PHONE},
    )

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Worker login is temporarily unavailable",
    }
    assert context.db.query(WorkerOtpChallenge).count() == 0
    assert context.db.query(OutboundWhatsAppMessage).count() == 0


def test_disabled_otp_verification_returns_503_without_issuing_token(
    worker_auth_context,
):
    context = worker_auth_context
    worker = _create_worker(context.db)
    assert _request_otp(context).status_code == 202
    challenge = _challenge(context, worker)
    otp = _otp_code(context, worker)
    _mark_api_accepted(context, challenge)
    context.settings.worker_otp_delivery_mode = "disabled"

    response = _verify_otp(context, otp)

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Worker login is temporarily unavailable",
    }
    context.db.refresh(challenge)
    assert challenge.consumed_at is None
    assert response.headers.get("authorization") is None


def test_missing_otp_digest_secret_returns_generic_503(
    worker_auth_context,
):
    context = worker_auth_context
    context.settings.worker_otp_digest_secret = None

    response = _request_otp(context)

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Worker login is temporarily unavailable",
    }
    assert _OTP_SECRET not in response.text
    assert context.db.query(WorkerLoginRequest).count() == 0
    assert context.db.query(WorkerOtpChallenge).count() == 0
    assert context.db.query(OutboundWhatsAppMessage).count() == 0


def test_missing_authentication_template_configuration_does_not_block_text_flow(
    worker_auth_context,
):
    context = worker_auth_context
    context.settings.worker_otp_auth_template_name = None

    response = _verify_otp(context, "000042")

    assert response.status_code == 401
    assert context.db.query(WorkerOtpChallenge).count() == 0


def test_missing_otp_encryption_key_returns_503_without_persisting_otp(
    worker_auth_context,
):
    context = worker_auth_context
    _create_worker(context.db)
    context.settings.worker_otp_encryption_key = None

    response = _request_otp(context)

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Worker login is temporarily unavailable",
    }
    assert context.db.query(WorkerOtpChallenge).count() == 0
    assert context.db.query(OutboundWhatsAppMessage).count() == 0


def test_otp_request_remains_generic_while_delivery_is_queued(
    worker_auth_context,
):
    context = worker_auth_context
    worker = _create_worker(context.db)

    response = context.client.post(
        "/api/worker/auth/request-otp",
        json={"phone_number": _PHONE},
    )

    assert response.status_code == 202
    assert response.json()["message"] == (
        "If the phone number is registered and active, continue in WhatsApp to receive an OTP."
    )
    assert set(response.json()) == {
        "message",
        "whatsapp_link",
        "login_request_id",
    }
    assert context.db.query(WorkerOtpChallenge).count() == 0
    assert context.db.query(WorkerLoginRequest).filter_by(
        worker_id=worker.id,
        state=WorkerLoginRequestState.PENDING,
    ).count() == 1


def test_otp_schema_preserves_leading_zeroes():
    request = WorkerOtpVerifyRequest(
        phone_number=_PHONE,
        otp="000042",
        login_request_id=uuid4(),
    )

    assert request.otp == "000042"


def test_otp_verification_requires_login_request_id(worker_auth_context):
    response = worker_auth_context.client.post(
        "/api/worker/auth/verify-otp",
        json={"phone_number": _PHONE, "otp": "000042"},
    )

    assert response.status_code == 422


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


def test_worker_otp_delivery_callback_verification_and_assignment_access_flow(
    worker_auth_context,
    monkeypatch,
):
    context = worker_auth_context
    worker = _create_worker(context.db)
    department = context.db.get(Department, worker.department_id)
    category = ComplaintCategory(
        name=f"Worker auth category {uuid4()}",
        slug=f"worker-auth-{uuid4()}",
    )
    user = User(whatsapp_number=f"91{uuid4().int % 10**12:012d}")
    admin = _create_admin(context.db)
    context.db.add_all([category, user])
    context.db.flush()
    context.db.add(
        DepartmentCategory(
            department_id=department.id,
            category_id=category.id,
        )
    )
    context.db.flush()
    complaint = Complaint(
        user_id=user.id,
        complaint_number=f"CMP-WORKER-AUTH-{uuid4().hex[:12]}",
        department_id=department.id,
        category_id=category.id,
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    context.db.add(complaint)
    context.db.flush()
    assignment = WorkerAssignment(
        complaint_id=complaint.id,
        worker_id=worker.id,
        department_id=department.id,
        assigned_by_admin_id=admin.id,
        status=WorkerAssignmentStatus.ASSIGNED,
        is_current=True,
    )
    context.db.add(assignment)
    context.db.flush()

    requested = _request_otp(context)
    challenge = _challenge(context, worker)
    otp = _otp_code(context, worker)
    outbound = (
        context.db.query(OutboundWhatsAppMessage)
        .filter_by(worker_otp_challenge_id=challenge.id)
        .one()
    )
    assert requested.status_code == 202
    assert challenge.delivery_state is WorkerOtpDeliveryState.QUEUED
    assert outbound.body == "Worker login verification code"

    monkeypatch.setattr(
        whatsapp_outbox_service,
        "get_settings",
        lambda: context.settings,
    )
    sent_texts = []

    async def accept_text(**kwargs):
        sent_texts.append(kwargs.copy())
        return {"messages": [{"id": "wamid.worker-auth-flow"}]}

    send_text = AsyncMock(side_effect=accept_text)
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_text_message",
        send_text,
    )
    assert asyncio.run(dispatch_outbound_message(context.db, outbound.id)) is True
    send_text.assert_awaited_once()
    assert sent_texts == [
        {
            "recipient": _PHONE,
            "text": f"Your Worker login code is {otp}.",
        },
    ]
    assert challenge.delivery_state is WorkerOtpDeliveryState.API_ACCEPTED

    callback = NormalizedStatus(
        status="delivered",
        whatsapp_message_id="wamid.worker-auth-flow",
        recipient_id="12025550123",
        timestamp=str(datetime.now(UTC).timestamp()),
    )
    assert process_whatsapp_status_callback(context.db, callback) is True
    context.db.refresh(challenge)
    assert challenge.delivery_state is WorkerOtpDeliveryState.DELIVERED

    verified = _verify_otp(context, otp)
    assert verified.status_code == 200
    assert otp not in verified.text
    token = verified.json()["access_token"]
    assert worker_jwt.decode_worker_access_token(token)["sub"] == str(worker.id)
    headers = _auth_header(token)

    profile_response = context.client.get("/api/worker/me", headers=headers)
    assignments_response = context.client.get(
        "/api/worker/assignments",
        headers=headers,
    )
    assignment_response = context.client.get(
        f"/api/worker/assignments/{assignment.id}",
        headers=headers,
    )
    assert profile_response.status_code == 200
    assert assignments_response.status_code == 200
    assert assignments_response.json()["total"] == 1
    assert assignments_response.json()["items"][0]["id"] == str(assignment.id)
    assert assignment_response.status_code == 200
    assert assignment_response.json()["id"] == str(assignment.id)

    accepted_response = context.client.patch(
        f"/api/worker/assignments/{assignment.id}/accept",
        headers=headers,
    )
    assert accepted_response.status_code == 200
    assert accepted_response.json()["status"] == WorkerAssignmentStatus.ACCEPTED.value

    started_response = context.client.patch(
        f"/api/worker/assignments/{assignment.id}/start",
        headers=headers,
    )
    assert started_response.status_code == 200
    assert started_response.json()["status"] == WorkerAssignmentStatus.IN_PROGRESS.value

    completed_response = context.client.patch(
        f"/api/worker/assignments/{assignment.id}/complete",
        headers=headers,
    )
    assert completed_response.status_code == 200
    assert (
        completed_response.json()["status"]
        == WorkerAssignmentStatus.WORK_COMPLETED.value
    )

    context.db.refresh(assignment)
    context.db.refresh(complaint)
    assert assignment.status is WorkerAssignmentStatus.WORK_COMPLETED
    assert assignment.is_current is True
    assert complaint.status is ComplaintStatus.SUBMITTED
    assert challenge.delivery_ciphertext is None
    assert outbound.body == "Worker login verification code"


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
        assert (
            worker_otp_service.verify_worker_otp(
                context.db,
                phone_number=_PHONE,
                otp_code=otp,
                client_ip=_CLIENT_IP,
                login_request_id=UUID(context.login_request_ids[_PHONE]),
            ).worker_id
            == worker.id
        )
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
    worker = _create_worker(context.db)
    now = datetime.now(UTC)
    payload = {
        "sub": str(worker.id),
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
    monkeypatch.delenv("WORKER_JWT_SECRET_KEY", raising=False)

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
    _add_department_membership(context.db, admin, worker)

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
    assert (
        context.client.get(
            "/api/worker/me",
            headers=_auth_header(token),
        ).status_code
        == 401
    )


def test_noop_worker_updates_do_not_increment_token_version(
    worker_auth_context,
):
    context = worker_auth_context
    worker = _create_worker(context.db)
    admin = _create_admin(context.db)
    _add_department_membership(context.db, admin, worker)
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
    _add_department_membership(context.db, admin, worker)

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
    assert (
        context.client.get(
            "/api/worker/me",
            headers=_auth_header(token),
        ).status_code
        == 401
    )


def test_phone_change_invalidates_an_outstanding_otp(
    worker_auth_context,
):
    context = worker_auth_context
    worker = _create_worker(context.db)
    _request_otp(context)
    challenge = _challenge(context, worker)
    otp = _otp_code(context, worker)
    _mark_api_accepted(context, challenge)
    admin = _create_admin(context.db)
    _add_department_membership(context.db, admin, worker)

    changed = context.client.patch(
        f"/api/admin/workers/{worker.id}",
        json={"phone_number": "+1 (202) 555-0199"},
        headers=_auth_header(
            admin_jwt.create_access_token(
                str(admin.id),
                admin.token_version,
            )
        ),
    )
    verified = _verify_otp(context, otp, phone_number="+12025550199")

    context.db.refresh(challenge)
    assert changed.status_code == 200
    assert verified.status_code == 401
    assert challenge.superseded_at is not None
    assert challenge.delivery_ciphertext is None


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
    assert (
        context.client.get(
            "/api/worker/me",
            headers=_auth_header(token),
        ).status_code
        == 401
    )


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
    assert (
        context.client.get(
            "/api/worker/me",
            headers=_auth_header(token),
        ).status_code
        == 401
    )


def test_worker_otp_request_passes_resolved_proxy_ip_to_rate_limiter(
    worker_auth_context,
    monkeypatch,
):
    context = worker_auth_context
    context.settings.trusted_proxy_ips = "10.0.0.0/8"
    resolved_ips = []
    monkeypatch.setattr(
        worker_auth_route,
        "create_worker_login_request",
        lambda _db, **kwargs: (
            resolved_ips.append(kwargs["client_ip"])
            or SimpleNamespace(
                whatsapp_link="https://wa.me/12025550999?text=LOGIN%20decoy",
                login_request_id=uuid4(),
            )
        ),
    )
    trusted_proxy_client = TestClient(
        app,
        client=("10.0.0.2", 54322),
    )

    response = trusted_proxy_client.post(
        "/api/worker/auth/request-otp",
        json={"phone_number": _PHONE},
        headers={"X-Forwarded-For": "203.0.113.8, 10.0.0.1"},
    )

    assert response.status_code == 202
    assert resolved_ips == ["203.0.113.8"]


def test_worker_otp_verification_passes_resolved_proxy_ip_to_rate_limiter(
    worker_auth_context,
    monkeypatch,
):
    context = worker_auth_context
    context.settings.trusted_proxy_ips = "10.0.0.0/8"
    resolved_ips = []
    monkeypatch.setattr(
        worker_auth_route,
        "verify_worker_otp",
        lambda _db, **kwargs: resolved_ips.append(kwargs["client_ip"]),
    )
    trusted_proxy_client = TestClient(
        app,
        client=("10.0.0.2", 54323),
        headers={"Origin": _ORIGIN},
    )

    response = trusted_proxy_client.post(
        "/api/worker/auth/verify-otp",
        json={
            "phone_number": _PHONE,
            "otp": "123456",
            "login_request_id": str(uuid4()),
        },
        headers={"X-Forwarded-For": "203.0.113.9, 10.0.0.1"},
    )

    assert response.status_code == 401
    assert resolved_ips == ["203.0.113.9"]
