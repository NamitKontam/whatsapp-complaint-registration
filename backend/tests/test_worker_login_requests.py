import asyncio
import base64
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.complaint import Complaint
from app.models.department import Department
from app.models.inbound_whatsapp_event import (
    InboundEventStatus,
    InboundWhatsAppEvent,
)
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundMessageType,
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
from app.schemas.whatsapp_message import IncomingWhatsAppMessage, MessageKind
from app.services import (
    whatsapp_inbox_service,
    whatsapp_inbox_worker,
    whatsapp_outbox_service,
    worker_login_service,
    worker_otp_service,
)
from app.services.whatsapp_inbox_service import persist_webhook_events
from app.services.whatsapp_inbox_worker import process_one_inbound_event
from app.services.whatsapp_payload_service import ParsedWebhookPayload
from app.services.whatsapp_sender_service import (
    WhatsAppRetryableSendError,
    WhatsAppUncertainSendError,
)
from app.services.worker_login_code import digest_worker_login_code
from app.services.worker_otp_encryption import (
    decrypt_worker_otp_delivery_material,
)

_DIGEST_SECRET = "worker-login-digest-secret-value-at-least-32-bytes"
_ENCRYPTION_KEY = base64.b64encode(b"l" * 32).decode()
_PHONE = "+12025550123"
_CLIENT_IP = "198.51.100.48"


def _settings(**overrides):
    values = {
        "app_env": "test",
        "worker_otp_digest_secret": _DIGEST_SECRET,
        "worker_otp_encryption_key": _ENCRYPTION_KEY,
        "worker_otp_delivery_mode": "whatsapp_text",
        "whatsapp_business_display_number": "12025550999",
        "whatsapp_access_token": "test-access-token",
        "whatsapp_phone_number_id": "test-phone-number-id",
        "whatsapp_api_version": "v99.0",
        "worker_login_request_expiry_seconds": 600,
        "whatsapp_outbox_retry_base_seconds": 2,
        "whatsapp_outbox_retry_max_seconds": 30,
        "whatsapp_outbox_max_attempts": 3,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.fixture
def login_context(db_session, monkeypatch):
    settings = _settings()
    monkeypatch.setattr(worker_login_service, "get_settings", lambda: settings)
    monkeypatch.setattr(worker_otp_service, "get_settings", lambda: settings)
    monkeypatch.setattr(whatsapp_outbox_service, "get_settings", lambda: settings)
    monkeypatch.setattr(whatsapp_inbox_service, "get_settings", lambda: settings)
    monkeypatch.setattr(whatsapp_inbox_worker, "get_settings", lambda: settings)
    return SimpleNamespace(db=db_session, settings=settings)


def _create_worker(db, *, phone_number=_PHONE, is_active=True):
    department = Department(name=f"Login department {uuid4()}")
    db.add(department)
    db.flush()
    worker = Worker(
        name=f"Login worker {uuid4()}",
        phone_number=phone_number,
        department_id=department.id,
        is_active=is_active,
    )
    db.add(worker)
    db.flush()
    return worker


def _request(db, *, phone_number=_PHONE, now=None, client_ip=_CLIENT_IP):
    return worker_login_service.create_worker_login_request(
        db,
        phone_number=phone_number,
        client_ip=client_ip,
        now=now,
    )


def _code(result):
    return parse_qs(urlsplit(result.whatsapp_link).query)["text"][0].removeprefix(
        "LOGIN "
    )


def _command(code, *, sender=_PHONE, message_id=None, settings=None):
    return IncomingWhatsAppMessage(
        whatsapp_number=sender,
        whatsapp_message_id=message_id or f"wamid.login-{uuid4()}",
        timestamp=datetime.now(UTC),
        message_type=MessageKind.TEXT,
        text_content="[worker login command redacted]",
        is_worker_login_command=True,
        login_request_code_digest=digest_worker_login_code(
            code,
            settings or _settings(),
        ),
    )


def _enqueue_raw_text(db, text, *, sender=_PHONE, message_id=None):
    message = IncomingWhatsAppMessage(
        whatsapp_number=sender,
        whatsapp_message_id=message_id or f"wamid.login-{uuid4()}",
        timestamp=datetime.now(UTC),
        message_type=MessageKind.TEXT,
        text_content=text,
        raw_type="text",
    )
    assert persist_webhook_events(
        db,
        ParsedWebhookPayload(messages=[message]),
    ) == 1
    event = db.scalar(
        select(InboundWhatsAppEvent).where(
            InboundWhatsAppEvent.whatsapp_message_id == message.whatsapp_message_id
        )
    )
    return message, event


def _enqueue_raw_command(db, code, *, sender=_PHONE, message_id=None):
    return _enqueue_raw_text(
        db,
        f"LOGIN {code}",
        sender=sender,
        message_id=message_id,
    )


def _latest_challenge(db, worker_id):
    return db.scalar(
        select(WorkerOtpChallenge)
        .where(WorkerOtpChallenge.worker_id == worker_id)
        .order_by(WorkerOtpChallenge.created_at.desc())
        .limit(1)
    )


def test_valid_sender_confirms_request_and_redacts_code_before_inbox_storage(
    login_context,
):
    worker = _create_worker(login_context.db)
    result = _request(login_context.db)
    code = _code(result)
    _, event = _enqueue_raw_command(login_context.db, code)

    assert code not in json.dumps(event.event_payload)
    assert event.event_payload["text_content"] == "[worker login command redacted]"
    assert event.event_payload["is_worker_login_command"] is True
    assert event.event_payload["login_request_code_digest"] == digest_worker_login_code(
        code,
        login_context.settings,
    )

    assert asyncio.run(
        process_one_inbound_event(login_context.db, worker_id="login-inbox-worker")
    )

    login_request = login_context.db.get(WorkerLoginRequest, result.login_request_id)
    challenge = _latest_challenge(login_context.db, worker.id)
    outbound = login_context.db.scalar(
        select(OutboundWhatsAppMessage).where(
            OutboundWhatsAppMessage.worker_otp_challenge_id == challenge.id
        )
    )
    assert login_request.state is WorkerLoginRequestState.CONFIRMED
    assert login_request.confirmed_at is not None
    assert challenge.login_request_id == login_request.id
    assert challenge.delivery_state is WorkerOtpDeliveryState.QUEUED
    assert outbound.message_type is OutboundMessageType.TEXT
    assert outbound.body == "Worker login verification code"
    assert login_context.db.query(Complaint).count() == 0
    login_context.db.refresh(event)
    assert event.status is InboundEventStatus.COMPLETED


@pytest.mark.parametrize(
    "command_kind",
    ["no-code", "invalid-code", "lowercase", "wrong-length"],
)
def test_malformed_login_commands_are_consumed_without_complaint_or_otp(
    login_context,
    command_kind,
):
    _create_worker(login_context.db)
    result = _request(login_context.db)
    code = _code(result)
    command_text = {
        "no-code": "LOGIN",
        "invalid-code": "LOGIN abc",
        "lowercase": f"login {code}",
        "wrong-length": f"LOGIN {code[:-1]}",
    }[command_kind]
    _, event = _enqueue_raw_text(login_context.db, command_text)

    assert event.event_payload["is_worker_login_command"] is True
    assert event.event_payload["text_content"] == (
        "[worker login command redacted]"
    )
    assert event.event_payload["login_request_code_digest"] is None
    assert command_text not in json.dumps(event.event_payload)
    assert asyncio.run(
        process_one_inbound_event(login_context.db, worker_id="login-inbox-worker")
    )

    login_context.db.refresh(event)
    login_request = login_context.db.get(
        WorkerLoginRequest,
        result.login_request_id,
    )
    assert event.status is InboundEventStatus.COMPLETED
    assert login_request.state is WorkerLoginRequestState.PENDING
    assert login_context.db.query(Complaint).count() == 0
    assert login_context.db.query(WorkerOtpChallenge).count() == 0


def test_wrong_sender_does_not_consume_request(login_context):
    worker = _create_worker(login_context.db)
    result = _request(login_context.db)

    assert worker_login_service.confirm_worker_login_request(
        login_context.db,
        message=_command(_code(result), sender="+12025550124"),
    )

    login_request = login_context.db.get(WorkerLoginRequest, result.login_request_id)
    assert login_request.state is WorkerLoginRequestState.PENDING
    assert login_context.db.query(WorkerOtpChallenge).filter_by(
        worker_id=worker.id
    ).count() == 0


def test_unknown_worker_gets_decoy_link_and_cannot_create_login_or_otp(
    login_context,
):
    result = _request(login_context.db, phone_number="+12025550124")

    assert result.whatsapp_link.startswith("https://wa.me/12025550999?")
    worker_login_service.confirm_worker_login_request(
        login_context.db,
        message=_command(_code(result), sender="+12025550124"),
    )
    assert login_context.db.query(WorkerLoginRequest).count() == 0
    assert login_context.db.query(WorkerOtpChallenge).count() == 0


def test_expired_request_is_marked_expired_without_otp(login_context):
    worker = _create_worker(login_context.db)
    created_at = datetime.now(UTC)
    result = _request(login_context.db, now=created_at)

    worker_login_service.confirm_worker_login_request(
        login_context.db,
        message=_command(_code(result)),
        now=created_at + timedelta(seconds=601),
    )

    login_request = login_context.db.get(WorkerLoginRequest, result.login_request_id)
    assert login_request.state is WorkerLoginRequestState.EXPIRED
    assert login_context.db.query(WorkerOtpChallenge).filter_by(
        worker_id=worker.id
    ).count() == 0


def test_superseded_request_code_cannot_confirm_or_issue_otp(login_context):
    worker = _create_worker(login_context.db)
    created_at = datetime.now(UTC)
    first = _request(login_context.db, now=created_at)
    second = _request(
        login_context.db,
        now=created_at + timedelta(seconds=1),
    )

    worker_login_service.confirm_worker_login_request(
        login_context.db,
        message=_command(_code(first)),
        now=created_at + timedelta(seconds=2),
    )

    assert login_context.db.get(
        WorkerLoginRequest,
        first.login_request_id,
    ).state is WorkerLoginRequestState.SUPERSEDED
    assert login_context.db.get(
        WorkerLoginRequest,
        second.login_request_id,
    ).state is WorkerLoginRequestState.PENDING
    assert login_context.db.query(WorkerOtpChallenge).filter_by(
        worker_id=worker.id
    ).count() == 0


def test_duplicate_whatsapp_delivery_and_request_code_replay_issue_one_otp(
    login_context,
):
    worker = _create_worker(login_context.db)
    result = _request(login_context.db)
    code = _code(result)
    message, first_event = _enqueue_raw_command(
        login_context.db,
        code,
        message_id="wamid.same-login-message",
    )
    assert persist_webhook_events(
        login_context.db,
        ParsedWebhookPayload(messages=[message]),
    ) == 0
    asyncio.run(
        process_one_inbound_event(login_context.db, worker_id="login-inbox-worker")
    )

    _, replay_event = _enqueue_raw_command(
        login_context.db,
        code,
        message_id="wamid.replayed-login-command",
    )
    asyncio.run(
        process_one_inbound_event(login_context.db, worker_id="login-inbox-worker")
    )

    assert replay_event.status is InboundEventStatus.COMPLETED
    assert first_event.status is InboundEventStatus.COMPLETED
    assert login_context.db.query(WorkerOtpChallenge).filter_by(
        worker_id=worker.id
    ).count() == 1


def test_concurrent_confirmation_consumes_request_once(test_engine, monkeypatch):
    settings = _settings()
    phone_number = f"+1555{uuid4().int % 10**7:07d}"
    client_ip = f"198.51.100.{int(uuid4().int % 200) + 1}"
    monkeypatch.setattr(worker_login_service, "get_settings", lambda: settings)
    monkeypatch.setattr(worker_otp_service, "get_settings", lambda: settings)

    with Session(test_engine) as db:
        worker = _create_worker(db, phone_number=phone_number)
        db.commit()
        worker_id = worker.id
        result = _request(
            db,
            phone_number=phone_number,
            now=datetime.now(UTC),
            client_ip=client_ip,
        )
        code = _code(result)
        db.commit()

    barrier = threading.Barrier(2)

    def confirm():
        with Session(test_engine) as db:
            barrier.wait(timeout=10)
            return worker_login_service.confirm_worker_login_request(
                db,
                message=_command(
                    code,
                    sender=phone_number,
                    settings=settings,
                ),
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: confirm(), range(2)))
        with Session(test_engine) as db:
            challenges = db.scalars(
                select(WorkerOtpChallenge).where(
                    WorkerOtpChallenge.worker_id == worker_id
                )
            ).all()
            assert results == [True, True]
            assert len(challenges) == 1
            assert challenges[0].login_request_id == result.login_request_id
    finally:
        with Session(test_engine) as db:
            challenge_ids = select(WorkerOtpChallenge.id).where(
                WorkerOtpChallenge.worker_id == worker_id
            )
            db.execute(
                delete(OutboundWhatsAppMessage).where(
                    OutboundWhatsAppMessage.worker_otp_challenge_id.in_(challenge_ids)
                )
            )
            db.execute(
                delete(WorkerOtpChallenge).where(
                    WorkerOtpChallenge.worker_id == worker_id
                )
            )
            db.execute(
                delete(WorkerLoginRequest).where(
                    WorkerLoginRequest.worker_id == worker_id
                )
            )
            department_id = db.scalar(
                select(Worker.department_id).where(Worker.id == worker_id)
            )
            db.execute(delete(Worker).where(Worker.id == worker_id))
            db.execute(delete(Department).where(Department.id == department_id))
            db.execute(
                delete(WorkerOtpRateLimitBucket).where(
                    WorkerOtpRateLimitBucket.key_digest.in_(
                        [
                            worker_otp_service._rate_limit_key_digest(
                                _DIGEST_SECRET.encode(),
                                scope="REQUEST_PHONE",
                                value=phone_number,
                            ),
                            worker_otp_service._rate_limit_key_digest(
                                _DIGEST_SECRET.encode(),
                                scope="REQUEST_IP",
                                value=client_ip,
                            ),
                        ]
                    )
                )
            )
            db.commit()


@pytest.mark.anyio
async def test_text_otp_dispatch_needs_no_authentication_template(login_context, monkeypatch):
    worker = _create_worker(login_context.db)
    result = _request(login_context.db)
    code = _code(result)
    worker_login_service.confirm_worker_login_request(
        login_context.db,
        message=_command(code, settings=login_context.settings),
    )
    challenge = _latest_challenge(login_context.db, worker.id)
    outbound = login_context.db.scalar(
        select(OutboundWhatsAppMessage).where(
            OutboundWhatsAppMessage.worker_otp_challenge_id == challenge.id
        )
    )
    otp = decrypt_worker_otp_delivery_material(
        challenge.delivery_ciphertext,
        worker_id=challenge.worker_id,
        challenge_id=challenge.id,
        purpose=challenge.purpose,
        settings=login_context.settings,
    )
    send_text = AsyncMock(return_value={"messages": [{"id": "wamid.text-otp"}]})
    send_template = AsyncMock()
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_text_message",
        send_text,
    )
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        send_template,
    )

    assert await whatsapp_outbox_service.dispatch_outbound_message(
        login_context.db,
        outbound.id,
    )

    send_text.assert_awaited_once_with(
        recipient=_PHONE,
        text=f"Your Worker login code is {otp}.",
    )
    send_template.assert_not_awaited()
    assert outbound.message_type is OutboundMessageType.TEXT
    assert otp not in outbound.body
    assert challenge.delivery_state is WorkerOtpDeliveryState.API_ACCEPTED
    assert challenge.delivery_ciphertext is None


@pytest.mark.anyio
async def test_text_otp_retry_and_uncertain_delivery_safety(login_context, monkeypatch):
    worker = _create_worker(login_context.db)
    result = _request(login_context.db)
    worker_login_service.confirm_worker_login_request(
        login_context.db,
        message=_command(_code(result), settings=login_context.settings),
    )
    challenge = _latest_challenge(login_context.db, worker.id)
    outbound = login_context.db.scalar(
        select(OutboundWhatsAppMessage).where(
            OutboundWhatsAppMessage.worker_otp_challenge_id == challenge.id
        )
    )
    send_text = AsyncMock(
        side_effect=WhatsAppRetryableSendError("safe pre-send failure")
    )
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_text_message",
        send_text,
    )

    assert not await whatsapp_outbox_service.dispatch_outbound_message(
        login_context.db,
        outbound.id,
    )
    login_context.db.refresh(outbound)
    login_context.db.refresh(challenge)
    assert outbound.status is OutboundMessageStatus.RETRY_SCHEDULED
    assert challenge.delivery_state is WorkerOtpDeliveryState.QUEUED
    assert challenge.delivery_ciphertext is not None

    send_text.side_effect = WhatsAppUncertainSendError("timeout after transmission")
    assert not await whatsapp_outbox_service.dispatch_outbound_message(
        login_context.db,
        outbound.id,
        now=outbound.next_attempt_at + timedelta(seconds=1),
    )
    login_context.db.refresh(outbound)
    login_context.db.refresh(challenge)
    assert outbound.status is OutboundMessageStatus.UNCERTAIN
    assert challenge.delivery_state is WorkerOtpDeliveryState.UNCERTAIN
    assert challenge.delivery_ciphertext is None
    assert not await whatsapp_outbox_service.dispatch_outbound_message(
        login_context.db,
        outbound.id,
        now=datetime.now(UTC) + timedelta(hours=1),
    )
    assert send_text.await_count == 2