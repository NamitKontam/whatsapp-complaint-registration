from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.models.admin import Admin, AdminRole
from app.models.complaint import Complaint, ComplaintStatus, ConversationState
from app.models.complaint_category import ComplaintCategory
from app.models.complaint_message import ComplaintMessage
from app.models.complaint_status_history import ComplaintStatusHistory
from app.models.department import Department
from app.models.department_category import DepartmentCategory
from app.models.department_membership import DepartmentMembership
from app.models.inbound_whatsapp_event import (
    InboundEventStatus,
    InboundWhatsAppEvent,
)
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundWhatsAppMessage,
)
from app.models.user import User
from app.services.admin_complaints_service import (
    update_complaint_status as _update_complaint_status,
)
from app.services.complaint_access_service import get_complaint_access_scope
from app.services.complaint_status_notification_service import (
    UnusableWhatsAppRecipientError,
)
from app.services.whatsapp_inbox_service import persist_webhook_events
from app.services.whatsapp_inbox_worker import process_one_inbound_event
from app.services.whatsapp_outbox_service import (
    dispatch_due_outbound_messages,
    dispatch_outbound_message,
)
from app.services.whatsapp_payload_service import (
    NormalizedStatus,
    ParsedWebhookPayload,
)
from app.services.whatsapp_sender_service import (
    WhatsAppRetryableSendError,
    WhatsAppSendError,
    WhatsAppUncertainSendError,
)


def _create_status_subject(db_session, *, recipient=None):
    if recipient is None:
        recipient = f"+919{uuid4().int % 10**9:09d}"

    user = User(whatsapp_number=recipient)
    admin = Admin(
        name="Status Notification Admin",
        email=f"status-admin-{uuid4().hex}@example.com",
        password_hash="test-hash",
        role=AdminRole.ADMIN,
    )
    db_session.add_all([user, admin])
    db_session.flush()
    department = Department(
        name=f"Status Department {uuid4()}",
        is_active=True,
    )
    db_session.add(department)
    db_session.flush()
    db_session.add(
        DepartmentMembership(
            department_id=department.id,
            admin_id=admin.id,
            is_active=True,
        )
    )
    category = ComplaintCategory(
        name=f"Status Category {uuid4()}",
        slug=f"status-category-{uuid4()}",
        is_active=True,
    )
    db_session.add(category)
    db_session.flush()
    db_session.add(
        DepartmentCategory(
            department_id=department.id,
            category_id=category.id,
            is_active=True,
        )
    )
    db_session.flush()

    complaint = Complaint(
        user_id=user.id,
        department_id=department.id,
        category_id=category.id,
        complaint_number=f"CMP-E2E-{uuid4().hex[:12]}",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()
    return complaint, admin


def update_complaint_status(db_session, **kwargs):
    admin = db_session.get(Admin, kwargs["admin_id"])
    return _update_complaint_status(
        db_session,
        access_scope=get_complaint_access_scope(db_session, admin),
        actor_role=admin.role,
        **kwargs,
    )


def _make_status_callback(
    *,
    provider_message_id,
    recipient,
    status,
    timestamp,
):
    return ParsedWebhookPayload(
        statuses=[
            NormalizedStatus(
                status=status,
                whatsapp_message_id=provider_message_id,
                recipient_id=recipient,
                timestamp=str(timestamp),
            )
        ]
    )


async def _process_next_status_callback(db_session, monkeypatch):
    settings = SimpleNamespace(
        whatsapp_inbox_max_attempts=3,
        whatsapp_inbox_retry_base_seconds=10,
        whatsapp_inbox_retry_max_seconds=60,
        whatsapp_inbox_lease_seconds=300,
        whatsapp_inbox_poll_interval_seconds=1,
    )
    monkeypatch.setattr(
        "app.services.whatsapp_inbox_worker.get_settings",
        lambda: settings,
    )
    event = db_session.scalar(
        select(InboundWhatsAppEvent)
        .where(InboundWhatsAppEvent.status == InboundEventStatus.PENDING)
        .order_by(InboundWhatsAppEvent.created_at)
    )
    assert event is not None

    processed = await process_one_inbound_event(
        db_session,
        worker_id="status-notification-integration-worker",
        now=event.available_at + timedelta(seconds=1),
    )
    assert processed is True
    db_session.refresh(event)
    assert event.status == InboundEventStatus.COMPLETED


@pytest.mark.anyio
async def test_status_notification_complete_lifecycle_and_callback_idempotency(
    db_session,
    monkeypatch,
):
    complaint, admin = _create_status_subject(db_session)
    original_recipient = complaint.user.whatsapp_number

    result = update_complaint_status(
        db_session,
        complaint_id=complaint.id,
        new_status=ComplaintStatus.UNDER_REVIEW,
        admin_id=admin.id,
    )
    assert result.status == ComplaintStatus.UNDER_REVIEW

    history_rows = list(
        db_session.scalars(
            select(ComplaintStatusHistory).where(
                ComplaintStatusHistory.complaint_id == complaint.id
            )
        )
    )
    assert len(history_rows) == 1
    history = history_rows[0]

    outbox_rows = list(
        db_session.scalars(
            select(OutboundWhatsAppMessage).where(
                OutboundWhatsAppMessage.complaint_status_history_id == history.id
            )
        )
    )
    assert len(outbox_rows) == 1
    outbound = outbox_rows[0]
    assert outbound.status == OutboundMessageStatus.PENDING
    assert outbound.complaint_id == complaint.id
    assert outbound.complaint_status_history_id == history.id
    assert outbound.recipient == original_recipient.removeprefix("+")
    assert outbound.body == (
        f"Complaint {complaint.complaint_number} status updated to Under Review."
    )
    assert outbound.inbound_message_id is None
    assert outbound.unsupported_inbound_message_id is None
    assert outbound.inbound_event_id is None
    assert (
        db_session.scalar(
            select(ComplaintMessage.id).where(
                ComplaintMessage.complaint_id == complaint.id
            )
        )
        is None
    )
    assert db_session.scalar(select(InboundWhatsAppEvent.id)) is None

    with pytest.raises(HTTPException) as duplicate_update:
        update_complaint_status(
            db_session,
            complaint_id=complaint.id,
            new_status=ComplaintStatus.UNDER_REVIEW,
            admin_id=admin.id,
        )
    assert duplicate_update.value.status_code == 409
    assert (
        db_session.scalar(
            select(ComplaintStatusHistory.id).where(
                ComplaintStatusHistory.complaint_id == complaint.id
            )
        )
        == history.id
    )
    assert (
        db_session.scalar(
            select(OutboundWhatsAppMessage.id).where(
                OutboundWhatsAppMessage.complaint_status_history_id == history.id
            )
        )
        == outbound.id
    )

    provider_message_id = f"wamid.status-notification-{uuid4().hex}"
    monkeypatch.setattr(
        "app.services.whatsapp_outbox_service.get_settings",
        lambda: SimpleNamespace(
            whatsapp_outbox_max_attempts=5,
            whatsapp_outbox_retry_base_seconds=10,
            whatsapp_outbox_retry_max_seconds=60,
        ),
    )
    send_meta = AsyncMock(
        return_value={"messages": [{"id": provider_message_id}]}
    )
    monkeypatch.setattr(
        "app.services.whatsapp_outbox_service.send_whatsapp_text_message",
        send_meta,
    )

    dispatched = await dispatch_due_outbound_messages(
        db_session,
        now=datetime.now(UTC),
        limit=1,
    )
    assert dispatched == 1
    send_meta.assert_awaited_once_with(
        recipient=outbound.recipient,
        text=outbound.body,
    )
    db_session.refresh(outbound)
    assert outbound.whatsapp_message_id == provider_message_id
    assert outbound.status == OutboundMessageStatus.SENT
    assert outbound.attempts == 1

    delivered_callback = _make_status_callback(
        provider_message_id=provider_message_id,
        recipient=outbound.recipient,
        status="delivered",
        timestamp=1795694400,
    )
    assert persist_webhook_events(db_session, delivered_callback) == 1
    assert persist_webhook_events(db_session, delivered_callback) == 0
    await _process_next_status_callback(db_session, monkeypatch)
    db_session.refresh(outbound)
    assert outbound.provider_status == "delivered"

    read_callback = _make_status_callback(
        provider_message_id=provider_message_id,
        recipient=outbound.recipient,
        status="read",
        timestamp=1795694402,
    )
    assert persist_webhook_events(db_session, read_callback) == 1
    await _process_next_status_callback(db_session, monkeypatch)
    db_session.refresh(outbound)
    assert outbound.provider_status == "read"

    stale_delivery_callback = _make_status_callback(
        provider_message_id=provider_message_id,
        recipient=outbound.recipient,
        status="delivered",
        timestamp=1795694401,
    )
    assert persist_webhook_events(db_session, stale_delivery_callback) == 1
    await _process_next_status_callback(db_session, monkeypatch)
    db_session.refresh(outbound)
    assert outbound.provider_status == "read"
    assert outbound.status == OutboundMessageStatus.SENT
    assert (
        db_session.scalar(
            select(OutboundWhatsAppMessage.id).where(
                OutboundWhatsAppMessage.complaint_status_history_id == history.id
            )
        )
        == outbound.id
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("send_error", "expected_status"),
    [
        (
            WhatsAppSendError("Meta permanently rejected the request."),
            OutboundMessageStatus.FAILED,
        ),
        (
            WhatsAppRetryableSendError("Connection failed before sending."),
            OutboundMessageStatus.RETRY_SCHEDULED,
        ),
        (
            WhatsAppUncertainSendError(
                "The request timed out after transmission may have started."
            ),
            OutboundMessageStatus.UNCERTAIN,
        ),
    ],
)
async def test_status_notification_outbox_handles_send_failure_modes(
    db_session,
    monkeypatch,
    send_error,
    expected_status,
):
    complaint, admin = _create_status_subject(db_session)
    update_complaint_status(
        db_session,
        complaint_id=complaint.id,
        new_status=ComplaintStatus.UNDER_REVIEW,
        admin_id=admin.id,
    )
    outbound = db_session.scalar(
        select(OutboundWhatsAppMessage).where(
            OutboundWhatsAppMessage.complaint_id == complaint.id
        )
    )
    assert outbound is not None

    monkeypatch.setattr(
        "app.services.whatsapp_outbox_service.get_settings",
        lambda: SimpleNamespace(
            whatsapp_outbox_max_attempts=5,
            whatsapp_outbox_retry_base_seconds=10,
            whatsapp_outbox_retry_max_seconds=60,
        ),
    )
    send_meta = AsyncMock(side_effect=send_error)
    monkeypatch.setattr(
        "app.services.whatsapp_outbox_service.send_whatsapp_text_message",
        send_meta,
    )

    dispatched = await dispatch_outbound_message(
        db_session,
        outbound.id,
        now=datetime.now(UTC),
    )
    assert dispatched is False
    send_meta.assert_awaited_once_with(
        recipient=outbound.recipient,
        text=outbound.body,
    )
    db_session.refresh(outbound)
    assert outbound.status == expected_status
    assert outbound.attempts == 1
    assert outbound.whatsapp_message_id is None
    assert outbound.status != OutboundMessageStatus.SENT
    if expected_status == OutboundMessageStatus.RETRY_SCHEDULED:
        assert outbound.next_attempt_at is not None
    else:
        assert outbound.next_attempt_at is None


def test_invalid_recipient_rolls_back_status_history_and_outbox(
    db_session,
):
    complaint, admin = _create_status_subject(db_session, recipient="123")
    complaint_id = complaint.id
    admin_id = admin.id
    db_session.commit()

    with pytest.raises(UnusableWhatsAppRecipientError):
        update_complaint_status(
            db_session,
            complaint_id=complaint_id,
            new_status=ComplaintStatus.UNDER_REVIEW,
            admin_id=admin_id,
        )

    db_session.expire_all()
    persisted_complaint = db_session.get(Complaint, complaint_id)
    assert persisted_complaint.status == ComplaintStatus.SUBMITTED
    assert (
        db_session.scalar(
            select(ComplaintStatusHistory.id).where(
                ComplaintStatusHistory.complaint_id == complaint_id
            )
        )
        is None
    )
    assert (
        db_session.scalar(
            select(OutboundWhatsAppMessage.id).where(
                OutboundWhatsAppMessage.complaint_id == complaint_id
            )
        )
        is None
    )
