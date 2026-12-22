from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
from uuid import uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.department import Department
from app.models.worker import Worker
from app.models.worker_otp_challenge import WorkerOtpChallenge
from app.models.worker_otp_rate_limit import WorkerOtpRateLimitBucket
from app.services import worker_otp_service

_DIGEST_SECRET = "worker-otp-concurrency-secret-value-32-bytes"
_PHONE_NUMBER = "+12025550123"
_CLIENT_IP = "192.0.2.50"


class ThreadSafeFakeOtpProvider:
    def __init__(self):
        self.calls = []
        self.lock = Lock()

    def deliver(self, *, phone_number: str, otp_code: str) -> None:
        with self.lock:
            self.calls.append(
                {"phone_number": phone_number, "otp_code": otp_code}
            )


def _settings():
    return Settings(
        _env_file=None,
        app_env="test",
        worker_otp_digest_secret=_DIGEST_SECRET,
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
            delete(WorkerOtpChallenge).where(
                WorkerOtpChallenge.worker_id == worker_id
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

    provider = ThreadSafeFakeOtpProvider()
    barrier = Barrier(2)

    def request_code():
        with Session(test_engine) as db_session:
            barrier.wait(timeout=10)
            return worker_otp_service.request_worker_otp(
                db_session,
                phone_number=_PHONE_NUMBER,
                client_ip=_CLIENT_IP,
                delivery_provider=provider,
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: request_code(), range(2)))

        assert all(result.accepted for result in results)
        assert len(provider.calls) == 1
        with Session(test_engine) as verify_session:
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
    provider = ThreadSafeFakeOtpProvider()
    with Session(test_engine) as setup:
        worker, department = _create_worker(setup)
        setup.commit()
        worker_id = worker.id
        department_id = department.id
        worker_otp_service.request_worker_otp(
            setup,
            phone_number=_PHONE_NUMBER,
            client_ip=_CLIENT_IP,
            delivery_provider=provider,
        )

    code = provider.calls[0]["otp_code"]
    barrier = Barrier(2)

    def verify_code():
        with Session(test_engine) as db_session:
            barrier.wait(timeout=10)
            return worker_otp_service.verify_worker_otp(
                db_session,
                phone_number=_PHONE_NUMBER,
                otp_code=code,
                client_ip=_CLIENT_IP,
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
