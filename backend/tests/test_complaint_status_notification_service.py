from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.models.complaint import Complaint, ComplaintStatus
from app.models.complaint_status_history import ComplaintStatusHistory
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundWhatsAppMessage,
)
from app.models.user import User
from app.services.complaint_status_notification_service import (
    enqueue_complaint_status_notification,
)


def make_status_notification_subject(
    *,
    complaint_number="CMP-2026-501",
    recipient="+919876543210",
    history_id=None,
):
    owner = User(
        id=uuid4(),
        whatsapp_number=recipient,
        name="Complaint Owner",
    )
    complaint = Complaint(
        id=uuid4(),
        user_id=owner.id,
        complaint_number=complaint_number,
    )
    complaint.user = owner
    history = ComplaintStatusHistory(
        id=history_id,
        complaint_id=complaint.id,
        old_status=ComplaintStatus.SUBMITTED.value,
        new_status=ComplaintStatus.UNDER_REVIEW.value,
        changed_by_admin_id=uuid4(),
    )
    return complaint, history


def test_enqueue_uses_owner_recipient_and_adds_status_outbox_message():
    db = MagicMock()
    complaint, history = make_status_notification_subject()

    enqueue_complaint_status_notification(db, complaint, history)

    db.add.assert_called_once()
    outbound = db.add.call_args.args[0]
    assert isinstance(outbound, OutboundWhatsAppMessage)
    assert outbound.recipient == "919876543210"
    assert "CMP-2026-501" in outbound.body
    assert "UNDER_REVIEW" in outbound.body
    assert outbound.complaint_status_history_id == history.id
    assert outbound.complaint_id == complaint.id
    assert outbound.inbound_message_id is None
    assert outbound.unsupported_inbound_message_id is None
    assert outbound.inbound_event_id is None
    assert outbound.status == OutboundMessageStatus.PENDING
    db.commit.assert_not_called()
    db.flush.assert_not_called()


def test_enqueue_uses_complaint_uuid_when_reference_is_missing():
    db = MagicMock()
    complaint, history = make_status_notification_subject(
        complaint_number=None,
        history_id=None,
    )

    enqueue_complaint_status_notification(db, complaint, history)

    outbound = db.add.call_args.args[0]
    assert str(complaint.id) in outbound.body
    assert history.id is not None
    assert outbound.complaint_status_history_id == history.id
    db.commit.assert_not_called()
    db.flush.assert_not_called()


@pytest.mark.parametrize(
    "recipient",
    [None, "", "  ", "123", "1234567890123456"],
)
def test_enqueue_rejects_missing_or_invalid_recipient(recipient):
    db = MagicMock()
    complaint, history = make_status_notification_subject(recipient=recipient)

    with pytest.raises(ValueError, match="no usable WhatsApp recipient"):
        enqueue_complaint_status_notification(db, complaint, history)

    db.add.assert_not_called()
    db.commit.assert_not_called()
    db.flush.assert_not_called()


def test_enqueue_rejects_complaint_without_owner():
    db = MagicMock()
    complaint, history = make_status_notification_subject()
    complaint.user = None

    with pytest.raises(ValueError, match="no usable WhatsApp recipient"):
        enqueue_complaint_status_notification(db, complaint, history)

    db.add.assert_not_called()
    db.commit.assert_not_called()
    db.flush.assert_not_called()
