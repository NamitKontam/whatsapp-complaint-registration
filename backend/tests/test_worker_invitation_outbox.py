from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.models.department import Department
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundMessageType,
    OutboundWhatsAppMessage,
)
from app.models.worker import Worker
from app.models.worker_invitation import WorkerInvitation
from app.models.worker_otp_challenge import WorkerOtpChallenge, WorkerOtpPurpose
from app.services import whatsapp_outbox_service
from app.services.whatsapp_outbox_service import (
    dispatch_due_outbound_messages,
    dispatch_outbound_message,
)
from app.services.whatsapp_payload_service import NormalizedStatus
from app.services.whatsapp_sender_service import WhatsAppUncertainSendError
from app.services.whatsapp_status_service import process_whatsapp_status_callback

_PORTAL_URL = "https://portal.example.test/worker/login"


def test_portal_entry_url_rejects_embedded_query_credentials():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            worker_portal_entry_url=(
                "https://portal.example.test/worker/login?access_token=secret"
            ),
        )


def _settings():
    return SimpleNamespace(
        worker_invitation_template_name="worker_invitation",
        worker_invitation_template_language_code="en_US",
        worker_portal_entry_url=_PORTAL_URL,
        whatsapp_outbox_max_attempts=3,
        whatsapp_outbox_retry_base_seconds=2,
        whatsapp_outbox_retry_max_seconds=30,
    )


def _create_invitation(db_session):
    now = datetime.now(UTC)
    department = Department(name=f"Invitation Department {uuid4()}")
    db_session.add(department)
    db_session.flush()
    worker = Worker(
        name="Sam Worker",
        phone_number="+12025550144",
        department_id=department.id,
        whatsapp_notification_consent=True,
        whatsapp_notification_consent_at=now,
        whatsapp_notification_consent_source="IN_PERSON",
    )
    db_session.add(worker)
    db_session.flush()
    invitation = WorkerInvitation(
        worker_id=worker.id,
        consent_granted_at=now,
        consent_source="IN_PERSON",
    )
    db_session.add(invitation)
    db_session.flush()
    outbound = OutboundWhatsAppMessage(
        worker_invitation_id=invitation.id,
        recipient=worker.phone_number,
        body=None,
        message_type=OutboundMessageType.TEMPLATE,
        template_name="worker_invitation",
        template_language_code="en_US",
        status=OutboundMessageStatus.PENDING,
        attempts=0,
    )
    db_session.add(outbound)
    db_session.flush()
    return worker, invitation, outbound


@pytest.mark.anyio
async def test_invitation_dispatch_uses_configured_template_and_parameters(
    db_session,
    monkeypatch,
):
    worker, invitation, outbound = _create_invitation(db_session)
    monkeypatch.setattr(whatsapp_outbox_service, "get_settings", _settings)
    sender = AsyncMock(return_value={"messages": [{"id": "wamid.invitation"}]})
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        sender,
    )

    assert await dispatch_outbound_message(db_session, outbound.id) is True

    sender.assert_awaited_once_with(
        recipient=worker.phone_number,
        template_name="worker_invitation",
        language_code="en_US",
        body_parameters=["Sam Worker", _PORTAL_URL],
    )
    assert outbound.status is OutboundMessageStatus.SENT
    assert outbound.whatsapp_message_id == "wamid.invitation"
    assert outbound.worker_invitation_id == invitation.id
    assert outbound.body is None


@pytest.mark.anyio
async def test_revoked_consent_before_dispatch_prevents_invitation(
    db_session,
    monkeypatch,
):
    worker, _, outbound = _create_invitation(db_session)
    worker.whatsapp_notification_consent = False
    worker.whatsapp_notification_consent_revoked_at = datetime.now(UTC)
    db_session.commit()
    monkeypatch.setattr(whatsapp_outbox_service, "get_settings", _settings)
    sender = AsyncMock()
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        sender,
    )

    assert await dispatch_outbound_message(db_session, outbound.id) is False

    assert outbound.status is OutboundMessageStatus.FAILED
    sender.assert_not_awaited()


@pytest.mark.anyio
async def test_consent_revoked_after_reservation_prevents_provider_call(
    db_session,
    monkeypatch,
):
    worker, _, outbound = _create_invitation(db_session)
    monkeypatch.setattr(whatsapp_outbox_service, "get_settings", _settings)
    original_commit = db_session.commit
    consent_revoked = False

    def commit_then_revoke_consent():
        nonlocal consent_revoked
        original_commit()
        if not consent_revoked:
            db_session.execute(
                update(Worker)
                .where(Worker.id == worker.id)
                .values(
                    whatsapp_notification_consent=False,
                    whatsapp_notification_consent_revoked_at=datetime.now(UTC),
                )
            )
            original_commit()
            consent_revoked = True

    monkeypatch.setattr(db_session, "commit", commit_then_revoke_consent)
    sender = AsyncMock()
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        sender,
    )

    assert await dispatch_outbound_message(db_session, outbound.id) is False

    db_session.refresh(worker)
    assert consent_revoked is True
    assert worker.whatsapp_notification_consent is False
    assert outbound.status is OutboundMessageStatus.FAILED
    sender.assert_not_awaited()


@pytest.mark.anyio
async def test_uncertain_invitation_is_not_automatically_retried(
    db_session,
    monkeypatch,
):
    _, _, outbound = _create_invitation(db_session)
    monkeypatch.setattr(whatsapp_outbox_service, "get_settings", _settings)
    sender = AsyncMock(side_effect=WhatsAppUncertainSendError("timeout"))
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        sender,
    )

    assert await dispatch_outbound_message(db_session, outbound.id) is False
    assert outbound.status is OutboundMessageStatus.UNCERTAIN
    assert await dispatch_due_outbound_messages(db_session) == 0
    assert await dispatch_outbound_message(db_session, outbound.id) is False
    sender.assert_awaited_once()


@pytest.mark.anyio
async def test_invitation_delivery_callback_updates_correlated_outbox(
    db_session,
    monkeypatch,
):
    worker, invitation, outbound = _create_invitation(db_session)
    monkeypatch.setattr(whatsapp_outbox_service, "get_settings", _settings)
    monkeypatch.setattr(
        whatsapp_outbox_service,
        "send_whatsapp_template_message",
        AsyncMock(return_value={"messages": [{"id": "wamid.invitation-status"}]}),
    )
    assert await dispatch_outbound_message(db_session, outbound.id) is True

    callback = NormalizedStatus(
        status="delivered",
        whatsapp_message_id="wamid.invitation-status",
        recipient_id="12025550144",
        timestamp=str(datetime.now(UTC).timestamp()),
    )
    assert process_whatsapp_status_callback(db_session, callback) is True

    db_session.refresh(outbound)
    assert outbound.worker_invitation_id == invitation.id
    assert outbound.recipient == worker.phone_number
    assert outbound.provider_status == "delivered"


def test_outbox_rejects_an_invitation_and_otp_as_multiple_sources(db_session):
    worker, existing_invitation, _ = _create_invitation(db_session)
    now = existing_invitation.consent_granted_at + timedelta(seconds=1)
    invitation = WorkerInvitation(
        worker_id=worker.id,
        consent_granted_at=now,
        consent_source="IN_PERSON",
    )
    challenge = WorkerOtpChallenge(
        worker_id=worker.id,
        purpose=WorkerOtpPurpose.LOGIN,
        otp_digest="a" * 64,
        created_at=now,
        expires_at=now + timedelta(minutes=5),
        max_attempts=5,
    )
    db_session.add_all([invitation, challenge])
    db_session.flush()
    invalid_outbound = OutboundWhatsAppMessage(
        worker_invitation_id=invitation.id,
        worker_otp_challenge_id=challenge.id,
        recipient=worker.phone_number,
        body=None,
        message_type=OutboundMessageType.TEMPLATE,
        template_name="worker_invitation",
        template_language_code="en_US",
    )

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(invalid_outbound)
        db_session.flush()
