from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError

from app.models.complaint import Complaint
from app.models.complaint_message import ComplaintMessage, MessageType
from app.models.department import Department
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundMessageType,
    OutboundWhatsAppMessage,
)
from app.models.user import User
from app.models.worker import Worker
from app.models.worker_otp_challenge import (
    WorkerOtpChallenge,
    WorkerOtpPurpose,
)
from app.services.whatsapp_outbox_service import (
    dispatch_due_outbound_messages,
    enqueue_worker_otp_template_notification,
)


def _create_challenge(db_session):
    department = Department(name=f"Template Outbox Department {uuid4()}")
    db_session.add(department)
    db_session.flush()

    worker = Worker(
        name=f"Template Outbox Worker {uuid4()}",
        phone_number=f"+1202555{uuid4().int % 10**4:04d}",
        department_id=department.id,
    )
    db_session.add(worker)
    db_session.flush()

    challenge = WorkerOtpChallenge(
        worker_id=worker.id,
        purpose=WorkerOtpPurpose.LOGIN,
        otp_digest="a" * 64,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
        max_attempts=5,
    )
    db_session.add(challenge)
    db_session.flush()
    return challenge


def _create_inbound_message(db_session):
    user = User(whatsapp_number=f"+1202555{uuid4().int % 10**4:04d}")
    db_session.add(user)
    db_session.flush()

    complaint = Complaint(user_id=user.id)
    db_session.add(complaint)
    db_session.flush()

    message = ComplaintMessage(
        complaint_id=complaint.id,
        whatsapp_message_id=f"wamid.template-source-{uuid4()}",
        message_type=MessageType.TEXT,
        text_content="A complaint message.",
    )
    db_session.add(message)
    db_session.flush()
    return message


def test_worker_otp_template_enqueue_is_idempotent_and_uses_caller_transaction(
    db_session,
):
    challenge = _create_challenge(db_session)
    commits = []
    after_commit = lambda _: commits.append("committed")
    event.listen(
        db_session,
        "after_commit",
        after_commit,
    )
    try:
        first = enqueue_worker_otp_template_notification(
            db_session,
            challenge=challenge,
            recipient="+12025550123",
            template_name="worker_otp",
            language_code="en_US",
        )
        repeated = enqueue_worker_otp_template_notification(
            db_session,
            challenge=challenge,
            recipient="+12025550123",
            template_name="worker_otp",
            language_code="en_US",
        )
    finally:
        event.remove(
            db_session,
            "after_commit",
            after_commit,
        )

    assert first.id == repeated.id
    assert first.worker_otp_challenge_id == challenge.id
    assert first.message_type is OutboundMessageType.TEMPLATE
    assert first.body is None
    assert first.interactive_buttons is None
    assert first.template_name == "worker_otp"
    assert first.template_language_code == "en_US"
    assert first.status is OutboundMessageStatus.PENDING
    assert commits == []
    assert db_session.scalar(
        select(func.count(OutboundWhatsAppMessage.id)).where(
            OutboundWhatsAppMessage.worker_otp_challenge_id == challenge.id
        )
    ) == 1


def test_worker_template_enqueue_rejects_conflicting_duplicate_metadata(
    db_session,
):
    challenge = _create_challenge(db_session)
    enqueue_worker_otp_template_notification(
        db_session,
        challenge=challenge,
        recipient="+12025550123",
        template_name="worker_otp",
        language_code="en_US",
    )

    with pytest.raises(ValueError, match="different outbox message"):
        enqueue_worker_otp_template_notification(
            db_session,
            challenge=challenge,
            recipient="+12025550123",
            template_name="different_template",
            language_code="en_US",
        )


@pytest.mark.parametrize(
    ("template_name", "language_code"),
    [
        ("invalid name", "en_US"),
        ("worker_otp", "english"),
        ("", "en_US"),
    ],
)
def test_worker_template_enqueue_validates_metadata_without_storing_a_row(
    db_session,
    template_name,
    language_code,
):
    challenge = _create_challenge(db_session)

    with pytest.raises(ValueError, match="Invalid Worker template"):
        enqueue_worker_otp_template_notification(
            db_session,
            challenge=challenge,
            recipient="+12025550123",
            template_name=template_name,
            language_code=language_code,
        )

    assert db_session.scalar(
        select(OutboundWhatsAppMessage.id).where(
            OutboundWhatsAppMessage.worker_otp_challenge_id == challenge.id
        )
    ) is None


def test_worker_otp_challenge_is_a_valid_outbox_source(db_session):
    challenge = _create_challenge(db_session)

    outbound = enqueue_worker_otp_template_notification(
        db_session,
        challenge=challenge,
        recipient="+12025550123",
        template_name="worker_otp",
        language_code="en_US",
    )
    db_session.flush()

    assert outbound.worker_otp_challenge is challenge
    assert outbound.worker_otp_challenge_id == challenge.id
    assert outbound.body is None


def test_worker_otp_outbox_source_requires_an_existing_challenge(db_session):
    outbound = OutboundWhatsAppMessage(
        worker_otp_challenge_id=uuid4(),
        recipient="+12025550123",
        body=None,
        message_type=OutboundMessageType.TEMPLATE,
        template_name="worker_otp",
        template_language_code="en_US",
    )

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(outbound)
        db_session.flush()


@pytest.mark.parametrize(
    ("include_inbound_source", "include_worker_source"),
    [(False, False), (True, True)],
)
def test_outbox_requires_exactly_one_source(
    db_session,
    include_inbound_source,
    include_worker_source,
):
    challenge = _create_challenge(db_session)
    inbound_message = (
        _create_inbound_message(db_session) if include_inbound_source else None
    )
    outbound = OutboundWhatsAppMessage(
        worker_otp_challenge_id=(
            challenge.id if include_worker_source else None
        ),
        inbound_message_id=(
            inbound_message.id if inbound_message is not None else None
        ),
        recipient="+12025550123",
        body="Legacy text",
    )

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(outbound)
        db_session.flush()


@pytest.mark.parametrize(
    ("template_name", "language_code"),
    [
        (None, "en_US"),
        ("invalid name", "en_US"),
        ("worker_otp", None),
        ("worker_otp", "english"),
    ],
)
def test_database_rejects_invalid_template_metadata(
    db_session,
    template_name,
    language_code,
):
    challenge = _create_challenge(db_session)
    outbound = OutboundWhatsAppMessage(
        worker_otp_challenge_id=challenge.id,
        recipient="+12025550123",
        body=None,
        message_type=OutboundMessageType.TEMPLATE,
        template_name=template_name,
        template_language_code=language_code,
    )

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(outbound)
        db_session.flush()


@pytest.mark.anyio
async def test_due_dispatcher_skips_worker_otp_templates(
    db_session,
    monkeypatch,
):
    challenge = _create_challenge(db_session)
    outbound = enqueue_worker_otp_template_notification(
        db_session,
        challenge=challenge,
        recipient="+12025550123",
        template_name="worker_otp",
        language_code="en_US",
    )
    send_mock = AsyncMock()
    monkeypatch.setattr(
        "app.services.whatsapp_outbox_service.send_whatsapp_template_message",
        send_mock,
    )
    dispatched = await dispatch_due_outbound_messages(
        db_session,
        now=datetime.now(UTC),
    )

    assert dispatched == 0
    assert outbound.status is OutboundMessageStatus.PENDING
    send_mock.assert_not_awaited()
