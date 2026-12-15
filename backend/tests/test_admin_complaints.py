from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.dependencies import get_current_admin
from app.db.session import get_db
from app.main import app
from app.models.admin import Admin, AdminRole
from app.models.complaint import Complaint, ComplaintStatus, ConversationState
from app.models.complaint_message import ComplaintMessage, MessageType
from app.models.complaint_status_history import ComplaintStatusHistory
from app.models.outbound_whatsapp_message import OutboundWhatsAppMessage
from app.models.user import User
from app.services.admin_complaints_service import (
    get_complaint_detail,
    get_complaint_status_history,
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
    admin = Admin(
        name="Status Admin",
        email="status.admin@example.com",
        password_hash="test-hash",
        role=AdminRole.ADMIN,
    )
    db_session.add_all([user, admin])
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
        admin_id=admin.id,
    )
    assert updated.status == ComplaintStatus.UNDER_REVIEW


def test_complaint_detail_api_serializes_existing_and_interactive_message_fields(
    db_session,
):
    user = User(whatsapp_number="919876543219", name="Taylor")
    admin = Admin(
        name="Detail Admin",
        email="detail.admin@example.com",
        password_hash="test-hash",
        role=AdminRole.ADMIN,
    )
    db_session.add_all([user, admin])
    db_session.flush()

    complaint = Complaint(
        user_id=user.id,
        complaint_number="CMP-DETAIL-MESSAGES",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()

    db_session.add_all(
        [
            ComplaintMessage(
                complaint_id=complaint.id,
                whatsapp_message_id="wamid.detail-text",
                message_type=MessageType.TEXT,
                text_content="Water is leaking.",
                raw_type="text",
            ),
            ComplaintMessage(
                complaint_id=complaint.id,
                whatsapp_message_id="wamid.detail-yes",
                message_type=MessageType.OTHER,
                interactive_reply_type="BUTTON",
                interactive_reply_id="complaint_add_more",
                interactive_reply_title="Yes",
                raw_type="interactive",
            ),
            ComplaintMessage(
                complaint_id=complaint.id,
                whatsapp_message_id="wamid.detail-no",
                message_type=MessageType.OTHER,
                interactive_reply_type="BUTTON",
                interactive_reply_id="complaint_submit",
                interactive_reply_title="No",
                raw_type="interactive",
            ),
            ComplaintMessage(
                complaint_id=complaint.id,
                whatsapp_message_id="wamid.detail-unsupported",
                message_type=MessageType.OTHER,
                raw_type="sticker",
            ),
        ]
    )
    db_session.flush()

    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_admin] = lambda: admin
    try:
        response = TestClient(app).get(
            f"/api/admin/complaints/{complaint.id}"
        )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)

    assert response.status_code == 200
    messages = response.json()["messages"]
    text_message = next(item for item in messages if item["text_content"])
    yes_reply = next(
        item for item in messages if item["interactive_reply_title"] == "Yes"
    )
    no_reply = next(
        item for item in messages if item["interactive_reply_title"] == "No"
    )
    unsupported_message = next(
        item for item in messages if item["raw_type"] == "sticker"
    )
    assert text_message["text_content"] == "Water is leaking."
    assert text_message["message_type"] == "TEXT"
    assert text_message["raw_type"] == "text"
    assert yes_reply["interactive_reply_type"] == "BUTTON"
    assert yes_reply["interactive_reply_id"] == "complaint_add_more"
    assert no_reply["interactive_reply_type"] == "BUTTON"
    assert no_reply["interactive_reply_id"] == "complaint_submit"
    assert unsupported_message["text_content"] is None


def _create_status_history_subject(
    db_session,
    *,
    status=ComplaintStatus.SUBMITTED,
):
    user = User(whatsapp_number="919876543212", name="Casey")
    first_admin = Admin(
        name="First Admin",
        email="first.admin@example.com",
        password_hash="test-hash",
        role=AdminRole.ADMIN,
    )
    second_admin = Admin(
        name="Second Admin",
        email="second.admin@example.com",
        password_hash="test-hash",
        role=AdminRole.ADMIN,
    )
    db_session.add_all([user, first_admin, second_admin])
    db_session.flush()
    complaint = Complaint(
        user_id=user.id,
        complaint_number="CMP-2026-HISTORY",
        status=status,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()
    return complaint, first_admin, second_admin


def test_get_complaint_status_history_orders_records_and_attributes_admins(
    db_session,
):
    complaint, first_admin, second_admin = _create_status_history_subject(
        db_session
    )
    first_time = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)
    later_time = datetime(2026, 12, 10, 11, 0, tzinfo=UTC)
    later_id = UUID(int=3)
    second_id = UUID(int=2)
    first_id = UUID(int=1)

    db_session.add_all(
        [
            ComplaintStatusHistory(
                id=later_id,
                complaint_id=complaint.id,
                old_status=ComplaintStatus.UNDER_REVIEW.value,
                new_status=ComplaintStatus.RESOLVED.value,
                changed_by_admin_id=first_admin.id,
                created_at=later_time,
            ),
            ComplaintStatusHistory(
                id=second_id,
                complaint_id=complaint.id,
                old_status=ComplaintStatus.SUBMITTED.value,
                new_status=ComplaintStatus.UNDER_REVIEW.value,
                changed_by_admin_id=second_admin.id,
                created_at=first_time,
            ),
            ComplaintStatusHistory(
                id=first_id,
                complaint_id=complaint.id,
                old_status=ComplaintStatus.SUBMITTED.value,
                new_status=ComplaintStatus.UNDER_REVIEW.value,
                changed_by_admin_id=first_admin.id,
                created_at=first_time,
            ),
        ]
    )
    db_session.flush()

    result = get_complaint_status_history(
        db_session,
        complaint_id=complaint.id,
    )

    assert [item.id for item in result.items] == [first_id, second_id, later_id]
    assert [item.changed_by_admin_name for item in result.items] == [
        "First Admin",
        "Second Admin",
        "First Admin",
    ]
    assert result.items[0].old_status == ComplaintStatus.SUBMITTED
    assert result.items[0].new_status == ComplaintStatus.UNDER_REVIEW
    assert result.items[2].new_status == ComplaintStatus.RESOLVED


def test_get_complaint_status_history_returns_empty_items(db_session):
    complaint, _, _ = _create_status_history_subject(db_session)

    result = get_complaint_status_history(
        db_session,
        complaint_id=complaint.id,
    )

    assert result.items == []


def test_get_complaint_status_history_raises_404_for_missing_complaint(
    db_session,
):
    with pytest.raises(HTTPException) as exc_info:
        get_complaint_status_history(
            db_session,
            complaint_id=uuid4(),
        )

    assert exc_info.value.status_code == 404


def test_submitted_to_under_review_records_admin_and_trimmed_remarks(db_session):
    complaint, admin, _ = _create_status_history_subject(db_session)

    updated = update_complaint_status(
        db_session,
        complaint_id=complaint.id,
        new_status=ComplaintStatus.UNDER_REVIEW,
        admin_id=admin.id,
        remarks="  Reviewing the details  ",
    )

    history = (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint.id)
        .one()
    )
    assert updated.status == ComplaintStatus.UNDER_REVIEW
    assert history.old_status == ComplaintStatus.SUBMITTED.value
    assert history.new_status == ComplaintStatus.UNDER_REVIEW.value
    assert history.changed_by_admin_id == admin.id
    assert history.remarks == "Reviewing the details"

    outbound = (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(complaint_id=complaint.id)
        .one()
    )
    assert outbound.complaint_status_history_id == history.id
    assert outbound.complaint_id == complaint.id
    assert outbound.recipient == "919876543212"
    assert outbound.body == (
        "Complaint CMP-2026-HISTORY status updated to UNDER_REVIEW."
    )
    assert outbound.inbound_message_id is None
    assert outbound.unsupported_inbound_message_id is None
    assert outbound.inbound_event_id is None


def test_under_review_to_resolved_records_history(db_session):
    complaint, _, admin = _create_status_history_subject(
        db_session,
        status=ComplaintStatus.UNDER_REVIEW,
    )

    updated = update_complaint_status(
        db_session,
        complaint_id=complaint.id,
        new_status=ComplaintStatus.RESOLVED,
        admin_id=admin.id,
    )

    history = (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint.id)
        .one()
    )
    assert updated.status == ComplaintStatus.RESOLVED
    assert history.old_status == ComplaintStatus.UNDER_REVIEW.value
    assert history.new_status == ComplaintStatus.RESOLVED.value
    assert history.changed_by_admin_id == admin.id


def test_under_review_to_rejected_records_history_and_null_blank_remarks(
    db_session,
):
    complaint, admin, _ = _create_status_history_subject(
        db_session,
        status=ComplaintStatus.UNDER_REVIEW,
    )

    updated = update_complaint_status(
        db_session,
        complaint_id=complaint.id,
        new_status=ComplaintStatus.REJECTED,
        admin_id=admin.id,
        remarks=" \t\n ",
    )

    history = (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint.id)
        .one()
    )
    assert updated.status == ComplaintStatus.REJECTED
    assert history.old_status == ComplaintStatus.UNDER_REVIEW.value
    assert history.new_status == ComplaintStatus.REJECTED.value
    assert history.changed_by_admin_id == admin.id
    assert history.remarks is None


@pytest.mark.parametrize(
    ("old_status", "new_status"),
    [
        (ComplaintStatus.DRAFT, ComplaintStatus.SUBMITTED),
        (ComplaintStatus.SUBMITTED, ComplaintStatus.RESOLVED),
        (ComplaintStatus.RESOLVED, ComplaintStatus.REJECTED),
        (ComplaintStatus.REJECTED, ComplaintStatus.UNDER_REVIEW),
    ],
)
def test_invalid_status_transition_returns_409_without_history(
    db_session,
    old_status,
    new_status,
):
    complaint, admin, _ = _create_status_history_subject(
        db_session,
        status=old_status,
    )

    with pytest.raises(HTTPException) as exc_info:
        update_complaint_status(
            db_session,
            complaint_id=complaint.id,
            new_status=new_status,
            admin_id=admin.id,
        )

    assert exc_info.value.status_code == 409
    assert complaint.status == old_status
    assert (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint.id)
        .count()
        == 0
    )
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(complaint_id=complaint.id)
        .count()
        == 0
    )


@pytest.mark.parametrize(
    "current_status",
    [
        ComplaintStatus.SUBMITTED,
        ComplaintStatus.UNDER_REVIEW,
        ComplaintStatus.RESOLVED,
        ComplaintStatus.REJECTED,
    ],
)
def test_repeating_current_status_returns_409_without_history(
    db_session,
    current_status,
):
    complaint, admin, _ = _create_status_history_subject(
        db_session,
        status=current_status,
    )

    with pytest.raises(HTTPException) as exc_info:
        update_complaint_status(
            db_session,
            complaint_id=complaint.id,
            new_status=current_status,
            admin_id=admin.id,
        )

    assert exc_info.value.status_code == 409
    assert (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint.id)
        .count()
        == 0
    )
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(complaint_id=complaint.id)
        .count()
        == 0
    )


def test_missing_complaint_status_update_returns_404(db_session):
    with pytest.raises(HTTPException) as exc_info:
        update_complaint_status(
            db_session,
            complaint_id=uuid4(),
            new_status=ComplaintStatus.UNDER_REVIEW,
            admin_id=uuid4(),
        )

    assert exc_info.value.status_code == 404


def test_status_update_commit_failure_rolls_back_complaint_and_history(
    db_session,
    monkeypatch,
):
    complaint, admin, _ = _create_status_history_subject(db_session)
    complaint_id = complaint.id
    db_session.commit()

    def fail_commit_after_flush():
        db_session.flush()
        raise RuntimeError("simulated commit failure")

    monkeypatch.setattr(db_session, "commit", fail_commit_after_flush)

    with pytest.raises(RuntimeError, match="simulated commit failure"):
        update_complaint_status(
            db_session,
            complaint_id=complaint_id,
            new_status=ComplaintStatus.UNDER_REVIEW,
            admin_id=admin.id,
        )

    db_session.expire_all()
    persisted_complaint = db_session.get(Complaint, complaint_id)
    assert persisted_complaint.status == ComplaintStatus.SUBMITTED
    assert (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint_id)
        .count()
        == 0
    )
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(complaint_id=complaint_id)
        .count()
        == 0
    )


@pytest.mark.parametrize("recipient", ["", "123"])
def test_invalid_whatsapp_recipient_rolls_back_status_history_and_notification(
    db_session,
    recipient,
):
    complaint, admin, _ = _create_status_history_subject(db_session)
    complaint_id = complaint.id
    complaint.user.whatsapp_number = recipient
    db_session.commit()

    with pytest.raises(ValueError, match="no usable WhatsApp recipient"):
        update_complaint_status(
            db_session,
            complaint_id=complaint_id,
            new_status=ComplaintStatus.UNDER_REVIEW,
            admin_id=admin.id,
        )

    db_session.expire_all()
    persisted_complaint = db_session.get(Complaint, complaint_id)
    assert persisted_complaint.status == ComplaintStatus.SUBMITTED
    assert (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint_id)
        .count()
        == 0
    )
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(complaint_id=complaint_id)
        .count()
        == 0
    )


def test_status_update_api_returns_422_and_rolls_back_for_invalid_recipient(
    db_session,
):
    complaint, admin, _ = _create_status_history_subject(db_session)
    complaint_id = complaint.id
    complaint.user.whatsapp_number = "123"
    db_session.commit()

    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_admin] = lambda: admin
    try:
        response = TestClient(app).patch(
            f"/api/admin/complaints/{complaint_id}/status",
            json={"status": ComplaintStatus.UNDER_REVIEW.value},
        )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)

    assert response.status_code == 422
    assert response.json() == {
        "detail": "Complaint owner has no usable WhatsApp recipient"
    }

    db_session.expire_all()
    persisted_complaint = db_session.get(Complaint, complaint_id)
    assert persisted_complaint.status == ComplaintStatus.SUBMITTED
    assert (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint_id)
        .count()
        == 0
    )
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(complaint_id=complaint_id)
        .count()
        == 0
    )
