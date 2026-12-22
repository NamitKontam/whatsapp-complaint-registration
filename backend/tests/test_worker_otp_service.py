from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.models.department import Department
from app.models.worker import Worker
from app.models.worker_otp_challenge import (
    WorkerOtpChallenge,
    WorkerOtpDeliveryState,
    WorkerOtpPurpose,
)
from app.models.worker_otp_rate_limit import WorkerOtpRateLimitBucket
from app.services import worker_otp_service
from app.services.worker_otp_delivery import (
    DevelopmentConsoleWorkerOtpDeliveryProvider,
    WorkerOtpDeliveryError,
)

_DIGEST_SECRET = "worker-otp-test-secret-value-at-least-32-bytes"
_PHONE_NUMBER = "+12025550123"


class FakeOtpDeliveryProvider:
    def __init__(self, *, failure: Exception | None = None):
        self.calls = []
        self.failure = failure

    def deliver(self, *, phone_number: str, otp_code: str) -> None:
        if self.failure is not None:
            raise self.failure
        self.calls.append(
            {"phone_number": phone_number, "otp_code": otp_code}
        )


def _settings(**overrides) -> Settings:
    values = {
        "app_env": "test",
        "worker_otp_digest_secret": _DIGEST_SECRET,
        **overrides,
    }
    return Settings(_env_file=None, **values)


def _create_worker(
    db_session,
    *,
    phone_number=_PHONE_NUMBER,
    is_active=True,
):
    department = Department(name=f"OTP Department {uuid4()}")
    db_session.add(department)
    db_session.flush()
    worker = Worker(
        name=f"OTP Worker {uuid4()}",
        phone_number=phone_number,
        department_id=department.id,
        is_active=is_active,
    )
    db_session.add(worker)
    db_session.flush()
    return worker


def _latest_challenge(db_session, worker_id):
    return db_session.scalar(
        select(WorkerOtpChallenge)
        .where(WorkerOtpChallenge.worker_id == worker_id)
        .order_by(WorkerOtpChallenge.created_at.desc())
        .limit(1)
    )


def _request(
    db_session,
    provider,
    *,
    phone_number=_PHONE_NUMBER,
    client_ip="192.0.2.10",
    now=None,
):
    return worker_otp_service.request_worker_otp(
        db_session,
        phone_number=phone_number,
        client_ip=client_ip,
        delivery_provider=provider,
        now=now,
    )


def _verify(
    db_session,
    *,
    phone_number=_PHONE_NUMBER,
    otp_code,
    client_ip="192.0.2.10",
    now=None,
):
    return worker_otp_service.verify_worker_otp(
        db_session,
        phone_number=phone_number,
        otp_code=otp_code,
        client_ip=client_ip,
        now=now,
    )


def test_otp_generator_uses_cryptographic_six_digit_generation(monkeypatch):
    calls = []

    def fake_randbelow(upper_bound):
        calls.append(upper_bound)
        return 42

    monkeypatch.setattr(worker_otp_service.secrets, "randbelow", fake_randbelow)

    assert worker_otp_service.generate_worker_otp() == "000042"
    assert calls == [1_000_000]


def test_hmac_digest_is_keyed_and_bound_to_challenge():
    worker_id = uuid4()
    challenge_id = uuid4()
    digest = worker_otp_service._otp_digest(
        _DIGEST_SECRET.encode(),
        worker_id=worker_id,
        challenge_id=challenge_id,
        purpose=WorkerOtpPurpose.LOGIN,
        otp_code="001234",
    )

    assert len(digest) == 64
    assert digest != "001234"
    assert digest != worker_otp_service._otp_digest(
        b"different-secret-with-at-least-32-bytes",
        worker_id=worker_id,
        challenge_id=challenge_id,
        purpose=WorkerOtpPurpose.LOGIN,
        otp_code="001234",
    )
    assert digest != worker_otp_service._otp_digest(
        _DIGEST_SECRET.encode(),
        worker_id=worker_id,
        challenge_id=uuid4(),
        purpose=WorkerOtpPurpose.LOGIN,
        otp_code="001234",
    )


def test_request_stores_only_hmac_and_normalizes_phone(
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: _settings(),
    )
    worker = _create_worker(db_session)
    provider = FakeOtpDeliveryProvider()

    result = _request(
        db_session,
        provider,
        phone_number="(1) 202-555-0123",
    )

    challenge = _latest_challenge(db_session, worker.id)
    assert result.accepted is True
    assert len(provider.calls) == 1
    assert provider.calls[0]["phone_number"] == _PHONE_NUMBER
    assert len(provider.calls[0]["otp_code"]) == 6
    assert provider.calls[0]["otp_code"].isdigit()
    assert challenge.otp_digest != provider.calls[0]["otp_code"]
    assert challenge.delivery_state is WorkerOtpDeliveryState.DELIVERED
    assert challenge.purpose is WorkerOtpPurpose.LOGIN
    assert not hasattr(challenge, "otp_code")


def test_correct_otp_is_consumed_once_and_wrong_attempt_is_counted(
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: _settings(),
    )
    worker = _create_worker(db_session)
    provider = FakeOtpDeliveryProvider()
    _request(db_session, provider)
    code = provider.calls[0]["otp_code"]
    wrong_code = "000000" if code != "000000" else "000001"

    assert _verify(db_session, otp_code=wrong_code) is None
    challenge = _latest_challenge(db_session, worker.id)
    assert challenge.failed_attempt_count == 1

    authentication = _verify(db_session, otp_code=code)
    assert authentication.worker_id == worker.id
    assert authentication.token_version == worker.token_version
    with pytest.raises(FrozenInstanceError):
        authentication.token_version = authentication.token_version + 1
    assert _verify(db_session, otp_code=code) is None
    db_session.refresh(challenge)
    assert challenge.consumed_at is not None
    assert challenge.failed_attempt_count == 1


def test_expired_otp_is_rejected(db_session, monkeypatch):
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: _settings(),
    )
    worker = _create_worker(db_session)
    provider = FakeOtpDeliveryProvider()
    current_time = datetime.now(UTC)
    _request(
        db_session,
        provider,
        now=current_time - timedelta(minutes=10),
    )

    assert _verify(
        db_session,
        otp_code=provider.calls[0]["otp_code"],
        now=current_time,
    ) is None
    challenge = _latest_challenge(db_session, worker.id)
    assert challenge.consumed_at is None
    assert challenge.superseded_at is not None


def test_resend_cooldown_and_resend_supersede_previous_challenge(
    db_session,
    monkeypatch,
):
    settings = _settings()
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: settings,
    )
    worker = _create_worker(db_session)
    provider = FakeOtpDeliveryProvider()
    first_issue_time = datetime.now(UTC)

    _request(db_session, provider, now=first_issue_time)
    first_challenge = _latest_challenge(db_session, worker.id)
    first_code = provider.calls[0]["otp_code"]

    _request(
        db_session,
        provider,
        now=first_issue_time
        + timedelta(seconds=settings.worker_otp_resend_cooldown_seconds - 1),
    )
    assert len(provider.calls) == 1

    second_issue_time = first_issue_time + timedelta(
        seconds=settings.worker_otp_resend_cooldown_seconds + 1
    )
    _request(db_session, provider, now=second_issue_time)
    db_session.refresh(first_challenge)
    second_challenge = _latest_challenge(db_session, worker.id)

    assert len(provider.calls) == 2
    assert first_challenge.superseded_at is not None
    assert second_challenge.id != first_challenge.id
    assert _verify(
        db_session,
        otp_code=first_code,
        now=second_issue_time,
    ) is None
    assert _verify(
        db_session,
        otp_code=provider.calls[1]["otp_code"],
        now=second_issue_time,
    ).worker_id == worker.id


def test_maximum_failed_attempts_lock_the_challenge(
    db_session,
    monkeypatch,
):
    settings = _settings()
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: settings,
    )
    worker = _create_worker(db_session)
    provider = FakeOtpDeliveryProvider()
    _request(db_session, provider)

    for _ in range(settings.worker_otp_max_attempts):
        assert _verify(db_session, otp_code="999999") is None

    challenge = _latest_challenge(db_session, worker.id)
    assert challenge.failed_attempt_count == settings.worker_otp_max_attempts
    assert challenge.superseded_at is not None
    assert _verify(
        db_session,
        otp_code=provider.calls[0]["otp_code"],
    ) is None


def test_unknown_and_inactive_workers_receive_same_generic_result(
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: _settings(),
    )
    _create_worker(db_session, is_active=False)
    provider = FakeOtpDeliveryProvider()

    unknown_result = _request(
        db_session,
        provider,
        phone_number="+12025550124",
    )
    inactive_result = _request(db_session, provider)

    assert unknown_result == inactive_result
    assert unknown_result.accepted is True
    assert provider.calls == []
    assert db_session.scalar(
        select(func.count(WorkerOtpChallenge.id))
    ) == 0


def test_worker_deactivation_invalidates_an_issued_otp(
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: _settings(),
    )
    worker = _create_worker(db_session)
    provider = FakeOtpDeliveryProvider()
    _request(db_session, provider)
    worker.is_active = False
    db_session.commit()

    assert _verify(
        db_session,
        otp_code=provider.calls[0]["otp_code"],
    ) is None
    challenge = _latest_challenge(db_session, worker.id)
    assert challenge.consumed_at is None
    assert challenge.superseded_at is not None


def test_failed_delivery_invalidates_the_challenge(
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: _settings(),
    )
    worker = _create_worker(db_session)
    provider = FakeOtpDeliveryProvider(
        failure=WorkerOtpDeliveryError("private provider failure")
    )

    with pytest.raises(
        WorkerOtpDeliveryError,
        match="Worker OTP delivery failed",
    ):
        _request(db_session, provider)

    challenge = _latest_challenge(db_session, worker.id)
    assert challenge.delivery_state is WorkerOtpDeliveryState.FAILED
    assert challenge.superseded_at is not None
    assert _verify(db_session, otp_code="000000") is None


def test_request_limits_apply_to_phone_and_ip_without_disclosing_worker(
    db_session,
    monkeypatch,
):
    settings = _settings(
        worker_otp_request_phone_limit=1,
        worker_otp_request_ip_limit=1,
    )
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: settings,
    )
    _create_worker(db_session)
    _create_worker(db_session, phone_number="+12025550124")
    provider = FakeOtpDeliveryProvider()

    first = _request(db_session, provider, client_ip="192.0.2.10")
    phone_limited = _request(
        db_session,
        provider,
        client_ip="192.0.2.11",
    )
    ip_limited = _request(
        db_session,
        provider,
        phone_number="+12025550124",
        client_ip="192.0.2.10",
    )

    assert first == phone_limited == ip_limited
    assert len(provider.calls) == 1
    assert db_session.scalar(
        select(func.count(WorkerOtpRateLimitBucket.id))
    ) == 4


def test_verification_limits_apply_without_counting_a_blocked_attempt(
    db_session,
    monkeypatch,
):
    settings = _settings(
        worker_otp_verify_phone_limit=1,
        worker_otp_verify_ip_limit=1,
    )
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: settings,
    )
    worker = _create_worker(db_session)
    provider = FakeOtpDeliveryProvider()
    _request(db_session, provider)

    assert _verify(db_session, otp_code="999999") is None
    challenge = _latest_challenge(db_session, worker.id)
    assert challenge.failed_attempt_count == 1
    assert _verify(
        db_session,
        otp_code=provider.calls[0]["otp_code"],
        client_ip="192.0.2.11",
    ) is None
    db_session.refresh(challenge)
    assert challenge.failed_attempt_count == 1


def test_invalid_phone_and_missing_digest_secret_are_rejected(
    db_session,
    monkeypatch,
):
    settings = _settings()
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: settings,
    )
    with pytest.raises(ValueError, match="Invalid WhatsApp number"):
        _request(db_session, FakeOtpDeliveryProvider(), phone_number="123")

    settings_without_secret = _settings(worker_otp_digest_secret=None)
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: settings_without_secret,
    )
    with pytest.raises(
        worker_otp_service.WorkerOtpConfigurationError,
        match="digest secret is not configured",
    ):
        _request(db_session, FakeOtpDeliveryProvider())


def test_development_console_provider_masks_phone_and_is_not_a_logger(
    caplog,
    capsys,
):
    provider = DevelopmentConsoleWorkerOtpDeliveryProvider(
        app_env="development",
    )

    provider.deliver(
        phone_number=_PHONE_NUMBER,
        otp_code="123456",
    )

    output = capsys.readouterr().out
    assert "***0123" in output
    assert "123456" in output
    assert _PHONE_NUMBER not in output
    assert caplog.records == []
