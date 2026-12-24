import base64
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.models.department import Department
from app.models.outbound_whatsapp_message import OutboundWhatsAppMessage
from app.models.worker import Worker
from app.models.worker_login_request import (
    WorkerLoginRequest,
    WorkerLoginRequestState,
)
from app.models.worker_otp_challenge import (
    WorkerOtpChallenge,
    WorkerOtpDeliveryState,
    WorkerOtpPurpose,
)
from app.models.worker_otp_rate_limit import WorkerOtpRateLimitBucket
from app.services import worker_otp_service
from app.services.worker_otp_encryption import (
    decrypt_worker_otp_delivery_material,
)

_DIGEST_SECRET = "worker-otp-test-secret-value-at-least-32-bytes"
_ENCRYPTION_KEY = base64.b64encode(b"w" * 32).decode()
_PHONE_NUMBER = "+12025550123"


def _settings(**overrides) -> Settings:
    values = {
        "app_env": "test",
        "worker_otp_digest_secret": _DIGEST_SECRET,
        "worker_otp_encryption_key": _ENCRYPTION_KEY,
        "worker_otp_delivery_mode": "whatsapp_template",
        "worker_otp_auth_template_name": "worker_login_otp",
        "worker_otp_auth_template_language_code": "en_US",
        "whatsapp_access_token": "test-access-token",
        "whatsapp_phone_number_id": "test-phone-number-id",
        "whatsapp_api_version": "v99.0",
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
    *,
    phone_number=_PHONE_NUMBER,
    client_ip="192.0.2.10",
    now=None,
):
    return worker_otp_service.request_worker_otp(
        db_session,
        phone_number=phone_number,
        client_ip=client_ip,
        now=now,
    )


def _otp_code(challenge, settings=None):
    return decrypt_worker_otp_delivery_material(
        challenge.delivery_ciphertext,
        worker_id=challenge.worker_id,
        challenge_id=challenge.id,
        purpose=challenge.purpose,
        settings=settings or _settings(),
    )


def _mark_api_accepted(db_session, challenge):
    challenge.delivery_state = WorkerOtpDeliveryState.API_ACCEPTED
    challenge.delivery_ciphertext = None
    db_session.commit()


def _link_confirmed_login_request(db_session, worker, challenge):
    now = datetime.now(UTC)
    login_request = WorkerLoginRequest(
        worker_id=worker.id,
        request_code_digest=uuid4().hex + uuid4().hex,
        created_at=now,
        expires_at=now + timedelta(minutes=5),
        state=WorkerLoginRequestState.CONFIRMED,
        confirmed_at=now,
    )
    db_session.add(login_request)
    db_session.flush()
    challenge.login_request_id = login_request.id
    db_session.commit()
    return login_request.id


def _verify(
    db_session,
    *,
    phone_number=_PHONE_NUMBER,
    otp_code,
    client_ip="192.0.2.10",
    now=None,
    login_request_id=None,
):
    return worker_otp_service.verify_worker_otp(
        db_session,
        phone_number=phone_number,
        otp_code=otp_code,
        client_ip=client_ip,
        now=now,
        login_request_id=login_request_id,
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
    result = _request(db_session, phone_number="(1) 202-555-0123")

    challenge = _latest_challenge(db_session, worker.id)
    outbound = db_session.query(OutboundWhatsAppMessage).filter_by(
        worker_otp_challenge_id=challenge.id
    ).one()
    code = _otp_code(challenge)
    assert result.accepted is True
    assert challenge.delivery_state is WorkerOtpDeliveryState.QUEUED
    assert challenge.delivery_ciphertext is not None
    assert challenge.otp_digest != code
    assert outbound.recipient == _PHONE_NUMBER
    assert outbound.body is None
    assert outbound.interactive_buttons is None
    assert code not in str(outbound.body)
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
    _request(db_session)
    challenge = _latest_challenge(db_session, worker.id)
    code = _otp_code(challenge)
    login_request_id = _link_confirmed_login_request(
        db_session,
        worker,
        challenge,
    )
    assert _verify(
        db_session,
        otp_code=code,
        login_request_id=login_request_id,
    ) is None
    _mark_api_accepted(db_session, challenge)
    wrong_code = "000000" if code != "000000" else "000001"

    assert _verify(
        db_session,
        otp_code=wrong_code,
        login_request_id=login_request_id,
    ) is None
    challenge = _latest_challenge(db_session, worker.id)
    assert challenge.failed_attempt_count == 1

    authentication = _verify(
        db_session,
        otp_code=code,
        login_request_id=login_request_id,
    )
    assert authentication.worker_id == worker.id
    assert authentication.token_version == worker.token_version
    with pytest.raises(FrozenInstanceError):
        authentication.token_version = authentication.token_version + 1
    assert _verify(
        db_session,
        otp_code=code,
        login_request_id=login_request_id,
    ) is None
    db_session.refresh(challenge)
    assert challenge.consumed_at is not None
    assert challenge.failed_attempt_count == 1


def test_delivered_otp_can_be_verified(db_session, monkeypatch):
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: _settings(),
    )
    worker = _create_worker(db_session)
    _request(db_session)
    challenge = _latest_challenge(db_session, worker.id)
    code = _otp_code(challenge)
    challenge.delivery_state = WorkerOtpDeliveryState.DELIVERED
    challenge.delivery_ciphertext = None
    db_session.commit()

    login_request_id = _link_confirmed_login_request(
        db_session,
        worker,
        challenge,
    )
    authentication = _verify(
        db_session,
        otp_code=code,
        login_request_id=login_request_id,
    )

    assert authentication is not None
    assert authentication.worker_id == worker.id
    db_session.refresh(challenge)
    assert challenge.consumed_at is not None


def test_legacy_challenge_cannot_be_verified_even_with_confirmed_request(
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: _settings(),
    )
    worker = _create_worker(db_session)
    _request(db_session)
    challenge = _latest_challenge(db_session, worker.id)
    code = _otp_code(challenge)
    _mark_api_accepted(db_session, challenge)
    login_request_id = _link_confirmed_login_request(
        db_session,
        worker,
        challenge,
    )
    challenge.login_request_id = None
    db_session.commit()

    assert _verify(
        db_session,
        otp_code=code,
        login_request_id=login_request_id,
    ) is None
    db_session.refresh(challenge)
    assert challenge.consumed_at is None


def test_missing_or_invalid_login_request_id_is_rejected(
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: _settings(),
    )
    worker = _create_worker(db_session)
    _request(db_session)
    challenge = _latest_challenge(db_session, worker.id)
    code = _otp_code(challenge)
    _mark_api_accepted(db_session, challenge)
    login_request_id = _link_confirmed_login_request(
        db_session,
        worker,
        challenge,
    )
    challenge.login_request_id = login_request_id
    db_session.commit()

    assert _verify(db_session, otp_code=code) is None
    assert _verify(
        db_session,
        otp_code=code,
        login_request_id="not-a-uuid",
    ) is None
    db_session.refresh(challenge)
    assert challenge.consumed_at is None


def test_otp_cannot_be_verified_with_another_login_request(
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: _settings(),
    )
    worker = _create_worker(db_session)
    _request(db_session)
    challenge = _latest_challenge(db_session, worker.id)
    code = _otp_code(challenge)
    _mark_api_accepted(db_session, challenge)
    linked_request_id = _link_confirmed_login_request(
        db_session,
        worker,
        challenge,
    )
    now = datetime.now(UTC)
    other_request = WorkerLoginRequest(
        worker_id=worker.id,
        request_code_digest=uuid4().hex + uuid4().hex,
        created_at=now,
        expires_at=now + timedelta(minutes=5),
        state=WorkerLoginRequestState.CONFIRMED,
        confirmed_at=now,
    )
    db_session.add(other_request)
    db_session.commit()

    assert _verify(
        db_session,
        otp_code=code,
        login_request_id=other_request.id,
    ) is None
    authentication = _verify(
        db_session,
        otp_code=code,
        login_request_id=linked_request_id,
    )

    assert authentication is not None
    assert authentication.worker_id == worker.id


def test_failed_delivery_cannot_be_verified(db_session, monkeypatch):
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: _settings(),
    )
    worker = _create_worker(db_session)
    _request(db_session)
    challenge = _latest_challenge(db_session, worker.id)
    code = _otp_code(challenge)
    login_request_id = _link_confirmed_login_request(
        db_session,
        worker,
        challenge,
    )
    challenge.delivery_state = WorkerOtpDeliveryState.FAILED
    challenge.delivery_ciphertext = None
    db_session.commit()

    assert _verify(
        db_session,
        otp_code=code,
        login_request_id=login_request_id,
    ) is None


def test_expired_otp_is_rejected(db_session, monkeypatch):
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: _settings(),
    )
    worker = _create_worker(db_session)
    current_time = datetime.now(UTC)
    _request(
        db_session,
        now=current_time - timedelta(minutes=10),
    )
    challenge = _latest_challenge(db_session, worker.id)
    code = _otp_code(challenge)
    login_request_id = _link_confirmed_login_request(
        db_session,
        worker,
        challenge,
    )

    assert _verify(
        db_session,
        otp_code=code,
        now=current_time,
        login_request_id=login_request_id,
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
    first_issue_time = datetime.now(UTC)

    _request(db_session, now=first_issue_time)
    first_challenge = _latest_challenge(db_session, worker.id)
    first_code = _otp_code(first_challenge)

    _request(
        db_session,
        now=first_issue_time
        + timedelta(seconds=settings.worker_otp_resend_cooldown_seconds - 1),
    )
    second_issue_time = first_issue_time + timedelta(
        seconds=settings.worker_otp_resend_cooldown_seconds + 1
    )
    _request(db_session, now=second_issue_time)
    db_session.refresh(first_challenge)
    second_challenge = _latest_challenge(db_session, worker.id)
    second_code = _otp_code(second_challenge)
    login_request_id = _link_confirmed_login_request(
        db_session,
        worker,
        second_challenge,
    )

    assert first_challenge.superseded_at is not None
    assert first_challenge.delivery_ciphertext is None
    assert second_challenge.id != first_challenge.id
    assert _verify(
        db_session,
        otp_code=first_code,
        now=second_issue_time,
        login_request_id=login_request_id,
    ) is None
    assert _verify(
        db_session,
        otp_code=second_code,
        now=second_issue_time,
        login_request_id=login_request_id,
    ) is None
    _mark_api_accepted(db_session, second_challenge)
    assert _verify(
        db_session,
        otp_code=second_code,
        now=second_issue_time,
        login_request_id=login_request_id,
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
    _request(db_session)
    challenge = _latest_challenge(db_session, worker.id)
    login_request_id = _link_confirmed_login_request(
        db_session,
        worker,
        challenge,
    )
    _mark_api_accepted(db_session, challenge)

    for _ in range(settings.worker_otp_max_attempts):
        assert _verify(
            db_session,
            otp_code="999999",
            login_request_id=login_request_id,
        ) is None

    challenge = _latest_challenge(db_session, worker.id)
    assert challenge.failed_attempt_count == settings.worker_otp_max_attempts
    assert challenge.superseded_at is not None
    assert _verify(
        db_session,
        otp_code=_otp_code(challenge) if challenge.delivery_ciphertext else "000000",
        login_request_id=login_request_id,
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
    unknown_result = _request(
        db_session,
        phone_number="+12025550124",
    )
    inactive_result = _request(db_session)

    assert unknown_result == inactive_result
    assert unknown_result.accepted is True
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
    _request(db_session)
    challenge = _latest_challenge(db_session, worker.id)
    login_request_id = _link_confirmed_login_request(
        db_session,
        worker,
        challenge,
    )
    code = _otp_code(challenge)
    worker.is_active = False
    db_session.commit()

    assert _verify(
        db_session,
        otp_code=code,
        login_request_id=login_request_id,
    ) is None
    challenge = _latest_challenge(db_session, worker.id)
    assert challenge.consumed_at is None
    assert challenge.superseded_at is not None


def test_request_queues_delivery_without_synchronous_side_effects(
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(
        worker_otp_service,
        "get_settings",
        lambda: _settings(),
    )
    worker = _create_worker(db_session)
    result = _request(db_session)

    challenge = _latest_challenge(db_session, worker.id)
    assert result.accepted is True
    assert challenge.delivery_state is WorkerOtpDeliveryState.QUEUED
    assert challenge.delivery_ciphertext is not None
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
    first = _request(db_session, client_ip="192.0.2.10")
    phone_limited = _request(
        db_session,
        client_ip="192.0.2.11",
    )
    ip_limited = _request(
        db_session,
        phone_number="+12025550124",
        client_ip="192.0.2.10",
    )

    assert first == phone_limited == ip_limited
    assert db_session.scalar(
        select(func.count(OutboundWhatsAppMessage.id))
    ) == 1
    expected_keys = [
        worker_otp_service._rate_limit_key_digest(
            _DIGEST_SECRET.encode(),
            scope=scope,
            value=value,
        )
        for scope, value in (
            ("REQUEST_PHONE", "+12025550123"),
            ("REQUEST_PHONE", "+12025550124"),
            ("REQUEST_IP", "192.0.2.10"),
            ("REQUEST_IP", "192.0.2.11"),
        )
    ]
    assert db_session.scalar(
        select(func.count(WorkerOtpRateLimitBucket.id)).where(
            WorkerOtpRateLimitBucket.key_digest.in_(expected_keys)
        )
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
    _request(db_session)
    challenge = _latest_challenge(db_session, worker.id)
    login_request_id = _link_confirmed_login_request(
        db_session,
        worker,
        challenge,
    )
    _mark_api_accepted(db_session, challenge)
    assert _verify(
        db_session,
        otp_code="999999",
        login_request_id=login_request_id,
    ) is None
    challenge = _latest_challenge(db_session, worker.id)
    assert challenge.failed_attempt_count == 1
    assert _verify(
        db_session,
        otp_code="999999",
        client_ip="192.0.2.11",
        login_request_id=login_request_id,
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
        _request(db_session, phone_number="123")

    settings_without_secret = _settings(
        worker_otp_digest_secret=None,
        worker_otp_delivery_mode="disabled",
    )
    with pytest.raises(
        worker_otp_service.WorkerOtpConfigurationError,
        match="digest secret is not configured",
    ):
        worker_otp_service._digest_secret(settings_without_secret)
