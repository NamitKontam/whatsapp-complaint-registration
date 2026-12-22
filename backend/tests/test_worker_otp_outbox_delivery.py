import asyncio
import base64
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update

from app.core.config import Settings
from app.models.department import Department
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundWhatsAppMessage,
)
from app.models.pending_whatsapp_status import PendingWhatsAppStatus
from app.models.worker import Worker
from app.models.worker_otp_challenge import (
    WorkerOtpChallenge,
    WorkerOtpDeliveryState,
)
from app.services import whatsapp_outbox_service, worker_otp_service
from app.services.whatsapp_outbox_service import (
    cleanup_expired_worker_otp_delivery_material,
    dispatch_due_outbound_messages,
    dispatch_outbound_message,
    enqueue_worker_otp_template_notification,
)
from app.services.whatsapp_payload_service import NormalizedStatus
from app.services.whatsapp_sender_service import (
    WhatsAppRetryableSendError,
    WhatsAppSendError,
    WhatsAppUncertainSendError,
)
from app.services.whatsapp_status_service import process_whatsapp_status_callback
from app.services.worker_otp_encryption import (
    decrypt_worker_otp_delivery_material,
)

_DIGEST_SECRET = "worker-otp-outbox-digest-secret-at-least-32-bytes"
_ENCRYPTION_KEY = base64.b64encode(b"o" * 32).decode()
_PHONE_NUMBER = "+12025550123"


def _settings(**overrides):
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
        "whatsapp_outbox_retry_base_seconds": 2,
        "whatsapp_outbox_retry_max_seconds": 30,
        "whatsapp_outbox_max_attempts": 3,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def _issue(db_session, monkeypatch, *, now=None, settings=None):
    settings = settings or _settings()
    monkeypatch.setattr(worker_otp_service, "get_settings", lambda: settings)
    monkeypatch.setattr(whatsapp_outbox_service, "get_settings", lambda: settings)
    department = Department(name=f"OTP Outbox Department {uuid4()}")
    db_session.add(department)
    db_session.flush()
    worker = Worker(
        name=f"OTP Outbox Worker {uuid4()}",
        phone_number=_PHONE_NUMBER,
        department_id=department.id,
    )
    db_session.add(worker)
    db_session.flush()

    issued_at = now or datetime.now(UTC)
    worker_otp_service.request_worker_otp(
        db_session,
        phone_number=_PHONE_NUMBER,
        client_ip="192.0.2.90",
        now=issued_at,
    )
    challenge = db_session.scalar(
        select(WorkerOtpChallenge).where(WorkerOtpChallenge.worker_id == worker.id)
    )
    outbound = db_session.scalar(
        select(OutboundWhatsAppMessage).where(
            OutboundWhatsAppMessage.worker_otp_challenge_id == challenge.id
        )
    )
    return worker, challenge, outbound, settings


def _code(challenge, settings):
    return decrypt_worker_otp_delivery_material(
        challenge.delivery_ciphertext,
        worker_id=challenge.worker_id,
        challenge_id=challenge.id,
        purpose=challenge.purpose,
        settings=settings,
    )


@pytest.mark.anyio
async def test_worker_otp_dispatch_sends_one_body_parameter_and_persists_acceptance(
    db_session,
    monkeypatch,
):
    _, challenge, outbound, settings = _issue(db_session, monkeypatch)
    otp_code = _code(challenge, settings)
    sent_parameters = []

    async def accept_template(**kwargs):
        assert outbound.status is OutboundMessageStatus.UNCERTAIN
        assert challenge.delivery_state is WorkerOtpDeliveryState.SENDING
        sent_parameters.append(kwargs["body_parameters"].copy())
        return {"messages": [{"id": "wamid.otp-accepted"}]}

    send = AsyncMock(side_effect=accept_template)
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        send,
    )

    sent = await dispatch_outbound_message(db_session, outbound.id)

    assert sent is True
    send.assert_awaited_once()
    assert sent_parameters == [[otp_code]]
    assert outbound.status is OutboundMessageStatus.SENT
    assert outbound.whatsapp_message_id == "wamid.otp-accepted"
    assert outbound.body is None
    assert outbound.interactive_buttons is None
    assert challenge.delivery_state is WorkerOtpDeliveryState.API_ACCEPTED
    assert challenge.delivery_ciphertext is None
    assert not hasattr(challenge, "otp_code")
    assert otp_code not in (outbound.body or "")


@pytest.mark.anyio
async def test_early_delivery_callback_reconciles_after_dispatch_persists_id(
    db_session,
    monkeypatch,
):
    _, challenge, outbound, _ = _issue(db_session, monkeypatch)
    provider_id = "wamid.otp-delivered-early"
    callback = NormalizedStatus(
        status="delivered",
        whatsapp_message_id=provider_id,
        recipient_id="12025550123",
        timestamp=str(datetime.now(UTC).timestamp()),
    )
    assert process_whatsapp_status_callback(db_session, callback) is False
    assert db_session.scalar(select(PendingWhatsAppStatus)) is not None
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        AsyncMock(return_value={"messages": [{"id": provider_id}]}),
    )

    sent = await dispatch_outbound_message(db_session, outbound.id)

    db_session.refresh(challenge)
    assert sent is True
    assert outbound.whatsapp_message_id == provider_id
    assert outbound.provider_status == "delivered"
    assert challenge.delivery_state is WorkerOtpDeliveryState.DELIVERED
    assert db_session.scalar(select(PendingWhatsAppStatus)) is None


@pytest.mark.anyio
async def test_phone_change_after_sending_reservation_prevents_meta_send(
    db_session,
    monkeypatch,
):
    worker, challenge, outbound, settings = _issue(db_session, monkeypatch)
    otp_code = _code(challenge, settings)
    original_commit = db_session.commit
    phone_changed = False

    def commit_then_change_phone():
        nonlocal phone_changed
        original_commit()
        if not phone_changed:
            db_session.execute(
                update(Worker)
                .where(Worker.id == worker.id)
                .values(phone_number="+12025550199")
            )
            original_commit()
            phone_changed = True

    monkeypatch.setattr(db_session, "commit", commit_then_change_phone)
    send = AsyncMock()
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        send,
    )

    result = await dispatch_outbound_message(db_session, outbound.id)

    db_session.refresh(worker)
    assert phone_changed is True
    assert worker.phone_number == "+12025550199"
    assert result is False
    assert outbound.status is OutboundMessageStatus.FAILED
    assert challenge.delivery_state is WorkerOtpDeliveryState.FAILED
    assert challenge.superseded_at is not None
    assert challenge.delivery_ciphertext is None
    assert otp_code not in outbound.last_error
    assert _PHONE_NUMBER not in outbound.last_error
    assert worker.phone_number not in outbound.last_error
    send.assert_not_awaited()


@pytest.mark.anyio
async def test_due_outbox_dispatcher_includes_worker_otp_templates(
    db_session,
    monkeypatch,
):
    _, _, outbound, _ = _issue(db_session, monkeypatch)
    send = AsyncMock(return_value={"messages": [{"id": "wamid.due-otp"}]})
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        send,
    )

    dispatched = await dispatch_due_outbound_messages(
        db_session,
        now=datetime.now(UTC),
    )

    assert dispatched == 1
    assert outbound.status is OutboundMessageStatus.SENT
    send.assert_awaited_once()


@pytest.mark.anyio
async def test_known_pre_send_failure_preserves_material_only_for_scheduled_retry(
    db_session,
    monkeypatch,
):
    _, challenge, outbound, _ = _issue(db_session, monkeypatch)
    send = AsyncMock(
        side_effect=[
            WhatsAppRetryableSendError("pre-send", retry_after="2"),
            {"messages": [{"id": "wamid.retry-accepted"}]},
        ]
    )
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        send,
    )

    assert await dispatch_outbound_message(db_session, outbound.id) is False
    db_session.refresh(challenge)
    db_session.refresh(outbound)
    assert outbound.status is OutboundMessageStatus.RETRY_SCHEDULED
    assert challenge.delivery_state is WorkerOtpDeliveryState.QUEUED
    assert challenge.delivery_ciphertext is not None
    assert "pre-send" not in outbound.last_error

    retry_time = outbound.next_attempt_at + timedelta(microseconds=1)
    assert (
        await dispatch_outbound_message(
            db_session,
            outbound.id,
            now=retry_time,
        )
        is True
    )
    assert send.await_count == 2
    assert outbound.status is OutboundMessageStatus.SENT
    assert challenge.delivery_ciphertext is None


@pytest.mark.anyio
async def test_definite_provider_rejection_fails_and_erases_delivery_material(
    db_session,
    monkeypatch,
):
    _, challenge, outbound, _ = _issue(db_session, monkeypatch)
    send = AsyncMock(side_effect=WhatsAppSendError("rejected"))
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        send,
    )

    assert await dispatch_outbound_message(db_session, outbound.id) is False

    assert outbound.status is OutboundMessageStatus.FAILED
    assert challenge.delivery_state is WorkerOtpDeliveryState.FAILED
    assert challenge.superseded_at is not None
    assert challenge.delivery_ciphertext is None
    assert outbound.last_error == "Meta rejected the Worker OTP template."


@pytest.mark.anyio
async def test_ambiguous_send_is_uncertain_and_never_automatically_retried(
    db_session,
    monkeypatch,
):
    _, challenge, outbound, _ = _issue(db_session, monkeypatch)
    send = AsyncMock(side_effect=WhatsAppUncertainSendError("timeout"))
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        send,
    )

    assert await dispatch_outbound_message(db_session, outbound.id) is False
    db_session.refresh(challenge)
    db_session.refresh(outbound)
    assert outbound.status is OutboundMessageStatus.UNCERTAIN
    assert challenge.delivery_state is WorkerOtpDeliveryState.UNCERTAIN
    assert challenge.delivery_ciphertext is None

    assert (
        await dispatch_outbound_message(
            db_session,
            outbound.id,
            now=datetime.now(UTC) + timedelta(hours=1),
        )
        is False
    )
    send.assert_awaited_once()


@pytest.mark.anyio
async def test_dispatch_cancellation_records_uncertainty_and_erases_material(
    db_session,
    monkeypatch,
):
    _, challenge, outbound, _ = _issue(db_session, monkeypatch)
    send = AsyncMock(side_effect=asyncio.CancelledError())
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        send,
    )

    with pytest.raises(asyncio.CancelledError):
        await dispatch_outbound_message(db_session, outbound.id)

    assert outbound.status is OutboundMessageStatus.UNCERTAIN
    assert challenge.delivery_state is WorkerOtpDeliveryState.UNCERTAIN
    assert challenge.delivery_ciphertext is None


@pytest.mark.anyio
@pytest.mark.parametrize("invalid_reason", ["expired", "superseded", "missing_cipher"])
async def test_ineligible_challenge_is_not_sent(
    db_session,
    monkeypatch,
    invalid_reason,
):
    now = datetime.now(UTC)
    _, challenge, outbound, _ = _issue(
        db_session,
        monkeypatch,
        now=now,
    )
    if invalid_reason == "expired":
        challenge.created_at = now - timedelta(minutes=10)
        challenge.expires_at = now - timedelta(seconds=1)
    elif invalid_reason == "superseded":
        challenge.superseded_at = now
    else:
        challenge.delivery_ciphertext = None
    db_session.commit()
    send = AsyncMock()
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        send,
    )

    assert await dispatch_outbound_message(db_session, outbound.id, now=now) is False

    assert outbound.status is OutboundMessageStatus.FAILED
    assert challenge.delivery_ciphertext is None
    send.assert_not_awaited()


@pytest.mark.anyio
async def test_tampered_delivery_material_fails_closed_before_send(
    db_session,
    monkeypatch,
):
    _, challenge, outbound, _ = _issue(db_session, monkeypatch)
    damaged = bytearray(challenge.delivery_ciphertext)
    damaged[-1] ^= 1
    challenge.delivery_ciphertext = bytes(damaged)
    db_session.commit()
    send = AsyncMock()
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        send,
    )

    assert await dispatch_outbound_message(db_session, outbound.id) is False

    assert outbound.status is OutboundMessageStatus.FAILED
    assert challenge.delivery_state is WorkerOtpDeliveryState.FAILED
    assert challenge.delivery_ciphertext is None
    send.assert_not_awaited()


def test_request_rollback_removes_challenge_ciphertext_and_outbox(
    db_session,
    monkeypatch,
):
    settings = _settings()
    monkeypatch.setattr(worker_otp_service, "get_settings", lambda: settings)
    department = Department(name=f"OTP Rollback Department {uuid4()}")
    db_session.add(department)
    db_session.flush()
    worker = Worker(
        name=f"OTP Rollback Worker {uuid4()}",
        phone_number=_PHONE_NUMBER,
        department_id=department.id,
    )
    db_session.add(worker)
    db_session.commit()
    original_enqueue = enqueue_worker_otp_template_notification

    def enqueue_then_fail(*args, **kwargs):
        original_enqueue(*args, **kwargs)
        raise RuntimeError("simulated enqueue failure")

    monkeypatch.setattr(
        worker_otp_service,
        "enqueue_worker_otp_template_notification",
        enqueue_then_fail,
    )

    with pytest.raises(RuntimeError, match="simulated enqueue failure"):
        worker_otp_service.request_worker_otp(
            db_session,
            phone_number=_PHONE_NUMBER,
            client_ip="192.0.2.91",
        )

    assert (
        db_session.scalar(
            select(func.count(WorkerOtpChallenge.id)).where(
                WorkerOtpChallenge.worker_id == worker.id
            )
        )
        == 0
    )
    assert (
        db_session.scalar(
            select(func.count(OutboundWhatsAppMessage.id)).where(
                OutboundWhatsAppMessage.recipient == _PHONE_NUMBER
            )
        )
        == 0
    )


def test_expiry_cleanup_erases_ciphertext_and_retires_challenge(
    db_session,
    monkeypatch,
):
    now = datetime.now(UTC)
    _, challenge, outbound, _ = _issue(db_session, monkeypatch, now=now)
    challenge.created_at = now - timedelta(minutes=10)
    challenge.expires_at = now - timedelta(seconds=1)
    db_session.commit()

    cleaned = cleanup_expired_worker_otp_delivery_material(
        db_session,
        now=now,
    )

    db_session.refresh(challenge)
    assert cleaned >= 1
    assert challenge.delivery_ciphertext is None
    assert challenge.superseded_at == now
    assert outbound.status is OutboundMessageStatus.FAILED
