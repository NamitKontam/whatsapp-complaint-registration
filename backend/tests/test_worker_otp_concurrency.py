import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Lock
from uuid import uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.department import Department
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundWhatsAppMessage,
)
from app.models.worker import Worker
from app.models.worker_login_request import (
    WorkerLoginRequest,
    WorkerLoginRequestState,
)
from app.models.worker_otp_challenge import (
    WorkerOtpChallenge,
    WorkerOtpDeliveryState,
)
from app.models.worker_otp_rate_limit import WorkerOtpRateLimitBucket
from app.services import whatsapp_outbox_service, worker_otp_service
from app.services.worker_otp_encryption import (
    decrypt_worker_otp_delivery_material,
)

_DIGEST_SECRET = "worker-otp-concurrency-secret-value-32-bytes"
_PHONE_NUMBER = "+12025550123"
_CLIENT_IP = "192.0.2.50"


def _settings():
    return Settings(
        _env_file=None,
        app_env="test",
        worker_otp_digest_secret=_DIGEST_SECRET,
        worker_otp_encryption_key=base64.b64encode(b"c" * 32).decode(),
        worker_otp_delivery_mode="whatsapp_template",
        worker_otp_auth_template_name="worker_login_otp",
        worker_otp_auth_template_language_code="en_US",
        whatsapp_access_token="test-token",
        whatsapp_phone_number_id="test-phone-id",
        whatsapp_api_version="v99.0",
    )


def _create_worker(db_session):
    department = Department(name=f"Concurrent OTP Department {uuid4()}")
    db_session.add(department)
    db_session.flush()
    worker = Worker(
        name=f"Concurrent OTP Worker {uuid4()}",
        phone_number=_PHONE_NUMBER,
        department_id=department.id,
    )
    db_session.add(worker)
    db_session.flush()
    return worker, department


def _cleanup(
    test_engine,
    *,
    worker_id,
    department_id,
    include_verification,
):
    scopes = ["REQUEST_PHONE", "REQUEST_IP"]
    if include_verification:
        scopes.extend(["VERIFY_PHONE", "VERIFY_IP"])

    with Session(test_engine) as db_session:
        digests = [
            worker_otp_service._rate_limit_key_digest(
                _DIGEST_SECRET.encode(),
                scope=scope,
                value=(
                    _PHONE_NUMBER
                    if scope.endswith("_PHONE")
                    else _CLIENT_IP
                ),
            )
            for scope in scopes
        ]
        db_session.execute(
            delete(WorkerOtpRateLimitBucket).where(
                WorkerOtpRateLimitBucket.key_digest.in_(digests)
            )
        )
        db_session.execute(
            delete(OutboundWhatsAppMessage).where(
                OutboundWhatsAppMessage.worker_otp_challenge_id.in_(
                    select(WorkerOtpChallenge.id).where(
                        WorkerOtpChallenge.worker_id == worker_id
                    )
                )
            )
        )
        db_session.execute(
            delete(WorkerOtpChallenge).where(
                WorkerOtpChallenge.worker_id == worker_id
            )
        )
        db_session.execute(
            delete(WorkerLoginRequest).where(
                WorkerLoginRequest.worker_id == worker_id
            )
        )
        db_session.execute(delete(Worker).where(Worker.id == worker_id))
        db_session.execute(
            delete(Department).where(Department.id == department_id)
        )
        db_session.commit()


def test_concurrent_requests_for_one_worker_create_one_active_challenge(
    test_engine,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        _settings,
    )
    with Session(test_engine) as setup:
        worker, department = _create_worker(setup)
        setup.commit()
        worker_id = worker.id
        department_id = department.id

    barrier = Barrier(2)

    def request_code():
        with Session(test_engine) as db_session:
            barrier.wait(timeout=10)
            return worker_otp_service.request_worker_otp(
                db_session,
                phone_number=_PHONE_NUMBER,
                client_ip=_CLIENT_IP,
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: request_code(), range(2)))

        assert all(result.accepted for result in results)
        with Session(test_engine) as verify_session:
            assert verify_session.scalar(
                select(func.count(OutboundWhatsAppMessage.id)).where(
                    OutboundWhatsAppMessage.worker_otp_challenge_id.in_(
                        select(WorkerOtpChallenge.id).where(
                            WorkerOtpChallenge.worker_id == worker_id
                        )
                    )
                )
            ) == 1
            assert verify_session.scalar(
                select(func.count(WorkerOtpChallenge.id)).where(
                    WorkerOtpChallenge.worker_id == worker_id,
                    WorkerOtpChallenge.consumed_at.is_(None),
                    WorkerOtpChallenge.superseded_at.is_(None),
                )
            ) == 1
    finally:
        _cleanup(
            test_engine,
            worker_id=worker_id,
            department_id=department_id,
            include_verification=False,
        )


def test_concurrent_verification_consumes_challenge_exactly_once(
    test_engine,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        _settings,
    )
    with Session(test_engine) as setup:
        worker, department = _create_worker(setup)
        setup.commit()
        worker_id = worker.id
        department_id = department.id
        worker_otp_service.request_worker_otp(
            setup,
            phone_number=_PHONE_NUMBER,
            client_ip=_CLIENT_IP,
        )
        challenge = setup.scalar(
            select(WorkerOtpChallenge).where(
                WorkerOtpChallenge.worker_id == worker_id
            )
        )
        now = datetime.now(UTC)
        login_request = WorkerLoginRequest(
            worker_id=worker_id,
            request_code_digest=uuid4().hex + uuid4().hex,
            created_at=now,
            expires_at=now + timedelta(minutes=5),
            state=WorkerLoginRequestState.CONFIRMED,
            confirmed_at=now,
        )
        setup.add(login_request)
        setup.flush()
        challenge.login_request_id = login_request.id
        login_request_id = login_request.id
        code = decrypt_worker_otp_delivery_material(
            challenge.delivery_ciphertext,
            worker_id=challenge.worker_id,
            challenge_id=challenge.id,
            purpose=challenge.purpose,
            settings=_settings(),
        )
        challenge.delivery_state = WorkerOtpDeliveryState.API_ACCEPTED
        challenge.delivery_ciphertext = None
        setup.commit()

    barrier = Barrier(2)

    def verify_code():
        with Session(test_engine) as db_session:
            barrier.wait(timeout=10)
            return worker_otp_service.verify_worker_otp(
                db_session,
                phone_number=_PHONE_NUMBER,
                otp_code=code,
                client_ip=_CLIENT_IP,
                login_request_id=login_request_id,
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: verify_code(), range(2)))

        successful_results = [result for result in results if result]
        assert len(successful_results) == 1
        assert successful_results[0].worker_id == worker_id
        assert results.count(None) == 1
    finally:
        _cleanup(
            test_engine,
            worker_id=worker_id,
            department_id=department_id,
            include_verification=True,
        )


def test_concurrent_outbox_dispatch_sends_worker_otp_at_most_once(
    test_engine,
    monkeypatch,
):
    settings = _settings()
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: settings,
    )
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "get_settings",
        lambda: settings,
    )
    with Session(test_engine) as setup:
        worker, department = _create_worker(setup)
        setup.commit()
        worker_id = worker.id
        department_id = department.id
        worker_otp_service.request_worker_otp(
            setup,
            phone_number=_PHONE_NUMBER,
            client_ip=_CLIENT_IP,
        )
        outbound = setup.scalar(
            select(OutboundWhatsAppMessage).where(
                OutboundWhatsAppMessage.worker_otp_challenge_id.in_(
                    select(WorkerOtpChallenge.id).where(
                        WorkerOtpChallenge.worker_id == worker_id
                    )
                )
            )
        )
        outbound_id = outbound.id

    calls = []
    calls_lock = Lock()

    async def send_template(**_):
        with calls_lock:
            calls.append("sent")
        return {"messages": [{"id": "wamid.concurrent-otp"}]}

    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        send_template,
    )
    barrier = Barrier(2)

    def dispatch_once():
        with Session(test_engine) as db_session:
            barrier.wait(timeout=10)
            return asyncio.run(
                whatsapp_outbox_service.dispatch_outbound_message(
                    db_session,
                    outbound_id,
                )
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: dispatch_once(), range(2)))

        assert results.count(True) == 1
        assert calls == ["sent"]
        with Session(test_engine) as verify_session:
            persisted = verify_session.get(
                OutboundWhatsAppMessage,
                outbound_id,
            )
            challenge = verify_session.get(
                WorkerOtpChallenge,
                persisted.worker_otp_challenge_id,
            )
            assert persisted.status is OutboundMessageStatus.SENT
            assert challenge.delivery_state is (
                WorkerOtpDeliveryState.API_ACCEPTED
            )
            assert challenge.delivery_ciphertext is None
    finally:
        _cleanup(
            test_engine,
            worker_id=worker_id,
            department_id=department_id,
            include_verification=False,
        )
