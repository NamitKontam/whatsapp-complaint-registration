from datetime import UTC, datetime

from app.models.complaint import Complaint, ComplaintStatus, ConversationState
from app.models.complaint_message import ComplaintMessage, MessageType
from app.models.user import User
from app.services.admin_complaints_service import (
    get_complaint_detail,
    list_complaints,
    update_complaint_status,
)


def test_list_complaints_search_filter_and_pagination(db_session):
    user = User(whatsapp_number="919876543210", name="Alice")
    db_session.add(user)
    db_session.flush()

    c1 = Complaint(
        user_id=user.id,
        complaint_number="CMP-2026-101",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
        created_at=datetime(2026, 12, 9, 10, 0, tzinfo=UTC),
    )
    c2 = Complaint(
        user_id=user.id,
        complaint_number="CMP-2026-102",
        status=ComplaintStatus.RESOLVED,
        conversation_state=ConversationState.COMPLETED,
        created_at=datetime(2026, 12, 9, 11, 0, tzinfo=UTC),
    )
    db_session.add_all([c1, c2])
    db_session.flush()

    all_res = list_complaints(db_session, page=1, page_size=10)
    assert all_res.total == 2
    assert all_res.items[0].complaint_number == "CMP-2026-102"

    filtered = list_complaints(
        db_session,
        q="101",
        status_filter=ComplaintStatus.SUBMITTED,
    )
    assert filtered.total == 1
    assert filtered.items[0].complaint_number == "CMP-2026-101"


def test_get_complaint_detail_and_update_status(db_session):
    user = User(whatsapp_number="919876543211", name="Bob")
    db_session.add(user)
    db_session.flush()

    complaint = Complaint(
        user_id=user.id,
        complaint_number="CMP-2026-103",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()

    msg = ComplaintMessage(
        complaint_id=complaint.id,
        whatsapp_message_id="wamid.detail-1",
        message_type=MessageType.TEXT,
        text_content="Streetlight is broken",
    )
    db_session.add(msg)
    db_session.flush()

    detail = get_complaint_detail(db_session, complaint_id=complaint.id)
    assert detail.complaint_number == "CMP-2026-103"
    assert len(detail.messages) == 1
    assert detail.messages[0].text_content == "Streetlight is broken"

    updated = update_complaint_status(
        db_session,
        complaint_id=complaint.id,
        new_status=ComplaintStatus.UNDER_REVIEW,
    )
    assert updated.status == ComplaintStatus.UNDER_REVIEW
