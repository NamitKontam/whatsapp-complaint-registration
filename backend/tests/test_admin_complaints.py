import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.jwt import create_access_token
from app.db.session import get_db
from app.main import app
from app.models.admin import Admin, AdminRole
from app.models.complaint import Complaint, ComplaintStatus, ConversationState
from app.models.complaint_message import ComplaintMessage, MessageType
from app.models.complaint_status_history import ComplaintStatusHistory
from app.models.user import User
from app.services.admin_complaints_service import (
    get_complaint_detail,
    get_complaint_media_path,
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

    admin = Admin(
        name="Test Admin",
        email="admin@example.com",
        password_hash="test-hash",
        role=AdminRole.ADMIN,
    )
    db_session.add(admin)
    db_session.flush()

    updated = update_complaint_status(
        db_session,
        complaint_id=complaint.id,
        new_status=ComplaintStatus.UNDER_REVIEW,
        admin_id=admin.id,
    )
    assert updated.status == ComplaintStatus.UNDER_REVIEW

    history = (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint.id)
        .one()
    )

    assert history.old_status == ComplaintStatus.SUBMITTED.value
    assert history.new_status == ComplaintStatus.UNDER_REVIEW.value
    assert history.changed_by_admin_id == admin.id

@pytest.mark.parametrize(
    ("initial_status", "new_status"),
    [
        (ComplaintStatus.SUBMITTED, ComplaintStatus.RESOLVED),
        (ComplaintStatus.RESOLVED, ComplaintStatus.UNDER_REVIEW),
        (ComplaintStatus.DRAFT, ComplaintStatus.UNDER_REVIEW),
        (ComplaintStatus.ABANDONED, ComplaintStatus.SUBMITTED),
    ],
)
def test_invalid_status_transitions(
    db_session,
    initial_status,
    new_status,
):
    user = User(
        whatsapp_number="919876543212",
        name="Transition Test User",
    )
    db_session.add(user)
    db_session.flush()

    complaint = Complaint(
        user_id=user.id,
        complaint_number="CMP-INVALID-001",
        status=initial_status,
        conversation_state=ConversationState.COMPLETED,
    )
    admin = Admin(
        name="Test Admin",
        email="transition-admin@example.com",
        password_hash="test-hash",
        role=AdminRole.ADMIN,
    )

    db_session.add_all([complaint, admin])
    db_session.flush()

    with pytest.raises(HTTPException) as exc_info:
        update_complaint_status(
            db_session,
            complaint_id=complaint.id,
            new_status=new_status,
            admin_id=admin.id,
        )

    assert exc_info.value.status_code == 409

    db_session.refresh(complaint)
    assert complaint.status == initial_status

    history_count = (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint.id)
        .count()
    )
    assert history_count == 0

def test_list_complaints_excludes_hidden_statuses_and_counts_messages(
    db_session,
):
    user = User(
        whatsapp_number="919876543213",
        name="Listing Test User",
    )
    db_session.add(user)
    db_session.flush()

    base_time = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)

    complaints = [
        Complaint(
            user_id=user.id,
            complaint_number="CMP-LIST-001",
            status=ComplaintStatus.SUBMITTED,
            conversation_state=ConversationState.COMPLETED,
            created_at=base_time,
        ),
        Complaint(
            user_id=user.id,
            complaint_number="CMP-LIST-002",
            status=ComplaintStatus.UNDER_REVIEW,
            conversation_state=ConversationState.COMPLETED,
            created_at=base_time + timedelta(minutes=5),
        ),
        Complaint(
            user_id=user.id,
            complaint_number="CMP-LIST-003",
            status=ComplaintStatus.DRAFT,
            conversation_state=ConversationState.AWAITING_COMPLAINT,
            created_at=base_time + timedelta(minutes=10),
        ),
        Complaint(
            user_id=user.id,
            complaint_number="CMP-LIST-004",
            status=ComplaintStatus.ABANDONED,
            conversation_state=ConversationState.COMPLETED,
            created_at=base_time + timedelta(minutes=15),
        ),
    ]

    db_session.add_all(complaints)
    db_session.flush()

    messages = [
        ComplaintMessage(
            complaint_id=complaints[0].id,
            whatsapp_message_id="wamid.list-1",
            message_type=MessageType.TEXT,
            text_content="First message",
        ),
        ComplaintMessage(
            complaint_id=complaints[0].id,
            whatsapp_message_id="wamid.list-2",
            message_type=MessageType.TEXT,
            text_content="Second message",
        ),
        ComplaintMessage(
            complaint_id=complaints[1].id,
            whatsapp_message_id="wamid.list-3",
            message_type=MessageType.TEXT,
            text_content="Third message",
        ),
    ]

    db_session.add_all(messages)
    db_session.flush()

    result = list_complaints(db_session, page=1, page_size=10)

    assert result.total == 2
    assert len(result.items) == 2

    # Newest visible complaint should appear first.
    assert result.items[0].complaint_number == "CMP-LIST-002"
    assert result.items[1].complaint_number == "CMP-LIST-001"

    assert result.items[0].message_count == 1
    assert result.items[1].message_count == 2

    assert all(
        item.status not in {
            ComplaintStatus.DRAFT,
            ComplaintStatus.ABANDONED,
        }
        for item in result.items
    )

def test_list_complaints_pagination(db_session):
    user = User(
        whatsapp_number="919876543214",
        name="Pagination Test User",
    )
    db_session.add(user)
    db_session.flush()

    base_time = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)

    complaints = [
        Complaint(
            user_id=user.id,
            complaint_number=f"CMP-PAGE-{index}",
            status=ComplaintStatus.SUBMITTED,
            conversation_state=ConversationState.COMPLETED,
            created_at=base_time + timedelta(minutes=index),
        )
        for index in range(1, 6)
    ]

    db_session.add_all(complaints)
    db_session.flush()

    first_page = list_complaints(db_session, page=1, page_size=2)
    second_page = list_complaints(db_session, page=2, page_size=2)
    third_page = list_complaints(db_session, page=3, page_size=2)

    assert first_page.total == 5
    assert first_page.page == 1
    assert first_page.page_size == 2
    assert len(first_page.items) == 2

    assert second_page.total == 5
    assert second_page.page == 2
    assert len(second_page.items) == 2

    assert third_page.total == 5
    assert third_page.page == 3
    assert len(third_page.items) == 1

    # Ensure pages don't contain duplicate complaints.
    all_ids = [
        item.id
        for page in (first_page, second_page, third_page)
        for item in page.items
    ]
    assert len(all_ids) == len(set(all_ids))

def test_complaint_detail_does_not_expose_internal_media_fields(
    db_session,
):
    user = User(
        whatsapp_number="919876543215",
        name="Media Test User",
    )
    db_session.add(user)
    db_session.flush()

    complaint = Complaint(
        user_id=user.id,
        complaint_number="CMP-MEDIA-001",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()

    message = ComplaintMessage(
        complaint_id=complaint.id,
        whatsapp_message_id="wamid.media-1",
        message_type=MessageType.IMAGE,
        caption="Broken streetlight",
        media_id="meta-internal-media-id",
        media_mime_type="image/jpeg",
        media_storage_key="a" * 32 + ".jpg",
    )
    db_session.add(message)
    db_session.flush()

    detail = get_complaint_detail(
        db_session,
        complaint_id=complaint.id,
    )

    assert len(detail.messages) == 1

    image_message = detail.messages[0]

    assert image_message.message_type == MessageType.IMAGE
    assert image_message.caption == "Broken streetlight"
    assert image_message.media_mime_type == "image/jpeg"
    assert image_message.has_media is True

    serialized = detail.model_dump()

    assert "media_id" not in serialized["messages"][0]
    assert "media_storage_key" not in serialized["messages"][0]

def test_get_complaint_status_history(db_session):
    user = User(
        whatsapp_number="919876543216",
        name="History Test User",
    )
    db_session.add(user)
    db_session.flush()

    complaint = Complaint(
        user_id=user.id,
        complaint_number="CMP-HISTORY-001",
        status=ComplaintStatus.RESOLVED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)

    admin = Admin(
        name="Test Admin",
        email="history-admin@example.com",
        password_hash="test-hash",
        role=AdminRole.ADMIN,
        is_active=True,
    )
    db_session.add(admin)
    db_session.flush()

    first_timestamp = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    second_timestamp = datetime(2026, 11, 21, 10, 0, tzinfo=UTC)

    first_change = ComplaintStatusHistory(
        complaint_id=complaint.id,
        old_status=ComplaintStatus.SUBMITTED.value,
        new_status=ComplaintStatus.UNDER_REVIEW.value,
        changed_by_admin_id=admin.id,
        remarks="Started reviewing",
        created_at=first_timestamp,
    )

    second_change = ComplaintStatusHistory(
        complaint_id=complaint.id,
        old_status=ComplaintStatus.UNDER_REVIEW.value,
        new_status=ComplaintStatus.RESOLVED.value,
        changed_by_admin_id=admin.id,
        remarks="Issue resolved",
        created_at=second_timestamp,
    )

    db_session.add_all([second_change, first_change])
    db_session.flush()

    history = get_complaint_status_history(
        db_session,
        complaint_id=complaint.id,
    )

    assert len(history.items) == 2

    assert history.items[0].old_status == ComplaintStatus.SUBMITTED
    assert history.items[0].new_status == ComplaintStatus.UNDER_REVIEW
    assert history.items[0].changed_by_admin_name == "Test Admin"
    assert history.items[0].remarks == "Started reviewing"

    assert history.items[1].old_status == ComplaintStatus.UNDER_REVIEW
    assert history.items[1].new_status == ComplaintStatus.RESOLVED
    assert history.items[1].changed_by_admin_name == "Test Admin"
    assert history.items[1].remarks == "Issue resolved"

def test_get_complaint_status_history_not_found(db_session):
    with pytest.raises(HTTPException) as exc_info:
        get_complaint_status_history(
            db_session,
            complaint_id=uuid.uuid4(),
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "Complaint not found"

def create_complaint_with_media(
    db_session,
    *,
    whatsapp_number: str,
    complaint_number: str,
    storage_key: str | None,
) -> tuple[Complaint, ComplaintMessage]:
    user = User(
        whatsapp_number=whatsapp_number,
        name="Media Test User",
    )
    db_session.add(user)
    db_session.flush()

    complaint = Complaint(
        user_id=user.id,
        complaint_number=complaint_number,
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()

    message = ComplaintMessage(
        complaint_id=complaint.id,
        whatsapp_message_id=f"wamid.{complaint_number}",
        message_type=MessageType.IMAGE,
        media_mime_type="image/jpeg",
        media_storage_key=storage_key,
    )
    db_session.add(message)
    db_session.flush()

    return complaint, message

def test_get_complaint_media_path_success(
    db_session,
    tmp_path: Path,
    monkeypatch,
):
    storage_key = f"{'a' * 32}.jpg"
    media_file = tmp_path / storage_key
    media_file.write_bytes(b"fake-image-content")

    settings = get_settings()
    monkeypatch.setattr(settings, "media_storage_dir", tmp_path)

    complaint, message = create_complaint_with_media(
        db_session,
        whatsapp_number="919876543217",
        complaint_number="CMP-MEDIA-VALID",
        storage_key=storage_key,
    )

    path, mime_type = get_complaint_media_path(
        db_session,
        complaint_id=complaint.id,
        message_id=message.id,
    )

    assert path == media_file.resolve()
    assert mime_type == "image/jpeg"

def test_get_complaint_media_path_rejects_missing_media(
    db_session,
    tmp_path: Path,
    monkeypatch,
):
    settings = get_settings()
    monkeypatch.setattr(settings, "media_storage_dir", tmp_path)

    complaint, message = create_complaint_with_media(
        db_session,
        whatsapp_number="919876543218",
        complaint_number="CMP-MEDIA-MISSING",
        storage_key=None,
    )

    with pytest.raises(HTTPException) as exc_info:
        get_complaint_media_path(
            db_session,
            complaint_id=complaint.id,
            message_id=message.id,
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "Attachment not found"

def test_get_complaint_media_path_rejects_invalid_storage_key(
    db_session,
    tmp_path: Path,
    monkeypatch,
):
    settings = get_settings()
    monkeypatch.setattr(settings, "media_storage_dir", tmp_path)

    complaint, message = create_complaint_with_media(
        db_session,
        whatsapp_number="919876543219",
        complaint_number="CMP-MEDIA-INVALID",
        storage_key="../../outside.jpg",
    )

    with pytest.raises(HTTPException) as exc_info:
        get_complaint_media_path(
            db_session,
            complaint_id=complaint.id,
            message_id=message.id,
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "Attachment not found"

def test_get_complaint_media_path_rejects_missing_file(
    db_session,
    tmp_path: Path,
    monkeypatch,
):
    settings = get_settings()
    monkeypatch.setattr(settings, "media_storage_dir", tmp_path)

    complaint, message = create_complaint_with_media(
        db_session,
        whatsapp_number="919876543220",
        complaint_number="CMP-MEDIA-NO-FILE",
        storage_key=f"{'b' * 32}.jpg",
    )

    with pytest.raises(HTTPException) as exc_info:
        get_complaint_media_path(
            db_session,
            complaint_id=complaint.id,
            message_id=message.id,
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "Attachment file not found"

def test_get_complaint_media_path_rejects_cross_complaint_access(
    db_session,
    tmp_path: Path,
    monkeypatch,
):
    settings = get_settings()
    monkeypatch.setattr(settings, "media_storage_dir", tmp_path)

    storage_key = f"{'c' * 32}.jpg"
    media_file = tmp_path / storage_key
    media_file.write_bytes(b"fake-image-content")

    complaint_a, _ = create_complaint_with_media(
        db_session,
        whatsapp_number="919876543221",
        complaint_number="CMP-MEDIA-A",
        storage_key=None,
    )

    _, message_b = create_complaint_with_media(
        db_session,
        whatsapp_number="919876543222",
        complaint_number="CMP-MEDIA-B",
        storage_key=storage_key,
    )

    with pytest.raises(HTTPException) as exc_info:
        get_complaint_media_path(
            db_session,
            complaint_id=complaint_a.id,
            message_id=message_b.id,
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "Attachment not found"

def test_admin_can_download_complaint_attachment(
    authenticated_admin_client,
    db_session,
    tmp_path: Path,
    monkeypatch,
):
    client, _ = authenticated_admin_client

    settings = get_settings()
    monkeypatch.setattr(settings, "media_storage_dir", tmp_path)

    storage_key = f"{'d' * 32}.jpg"
    file_content = b"fake-image-content"

    media_file = tmp_path / storage_key
    media_file.write_bytes(file_content)

    complaint, message = create_complaint_with_media(
        db_session,
        whatsapp_number="919876543223",
        complaint_number="CMP-API-MEDIA-001",
        storage_key=storage_key,
    )

    response = client.get(
        f"/api/admin/complaints/{complaint.id}"
        f"/attachments/{message.id}"
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content == file_content

def test_unauthenticated_user_cannot_download_complaint_attachment(
    db_session,
    tmp_path: Path,
    monkeypatch,
):
    settings = get_settings()
    monkeypatch.setattr(settings, "media_storage_dir", tmp_path)

    storage_key = f"{'e' * 32}.jpg"
    media_file = tmp_path / storage_key
    media_file.write_bytes(b"fake-image-content")

    complaint, message = create_complaint_with_media(
        db_session,
        whatsapp_number="919876543224",
        complaint_number="CMP-API-UNAUTH-001",
        storage_key=storage_key,
    )

    client = TestClient(app)

    response = client.get(
        f"/api/admin/complaints/{complaint.id}"
        f"/attachments/{message.id}"
    )

    assert response.status_code == 401

def test_inactive_admin_cannot_download_complaint_attachment(
    db_session,
    tmp_path: Path,
    monkeypatch,
):
    settings = get_settings()
    monkeypatch.setattr(settings, "media_storage_dir", tmp_path)

    storage_key = f"{'f' * 32}.jpg"
    media_file = tmp_path / storage_key
    media_file.write_bytes(b"fake-image-content")

    complaint, message = create_complaint_with_media(
        db_session,
        whatsapp_number="919876543225",
        complaint_number="CMP-API-INACTIVE-001",
        storage_key=storage_key,
    )

    inactive_admin = Admin(
        name="Inactive Admin",
        email="inactive-api-admin@example.com",
        password_hash="test-password-hash",
        role=AdminRole.ADMIN,
        is_active=False,
    )
    db_session.add(inactive_admin)
    db_session.flush()

    app.dependency_overrides[get_db] = lambda: db_session

    try:
        token = create_access_token(str(inactive_admin.id))
        client = TestClient(app)
        client.headers.update(
            {"Authorization": f"Bearer {token}"}
        )

        response = client.get(
            f"/api/admin/complaints/{complaint.id}/attachments/{message.id}"
        )

        assert response.status_code == 401
    finally:
        app.dependency_overrides.pop(get_db, None)