import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from sqlalchemy import text

from app.models.complaint import Complaint, ComplaintStatus, ConversationState
from app.models.complaint_message import ComplaintMessage, MessageType
from app.models.inbound_whatsapp_event import (
    InboundEventStatus,
    InboundEventType,
    InboundWhatsAppEvent,
)
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundWhatsAppMessage,
)
from app.models.unsupported_whatsapp_message import UnsupportedWhatsAppMessage
from app.models.user import User
from app.schemas.whatsapp_message import (
    IncomingWhatsAppMessage,
    InteractiveReply,
    InteractiveReplyType,
    MessageKind,
)
from app.services import complaint_processing_service as processing_service
from app.services import whatsapp_inbox_worker
from app.services.complaint_processing_service import (
    _build_duplicate_result,
    _classify_message_event,
    _get_locked_user,
    _map_message_type,
    _save_incoming_message,
    _try_submit_complaint,
    _update_conversation_state,
)
from app.services.complaint_processing_service import (
    process_incoming_message as async_process_incoming_message,
)
from app.services.complaint_service import (
    get_or_create_active_complaint,
    has_meaningful_complaint_message,
)
from app.services.conversation_service import ConversationEvent
from app.services.user_service import get_or_create_user
from app.services.whatsapp_inbox_service import persist_webhook_events
from app.services.whatsapp_inbox_worker import (
    process_one_inbound_event,
)
from app.services.whatsapp_media_service import (
    WhatsAppMediaDownload,
    WhatsAppMediaDownloadError,
)
from app.services.whatsapp_payload_service import ParsedWebhookPayload
from app.services.whatsapp_reply_service import (
    InteractiveWhatsAppListReply,
    InteractiveWhatsAppReply,
    get_whatsapp_reply,
)


@pytest.fixture(autouse=True)
def isolate_complaint_processing_database(request):
    if "db_session" in request.fixturenames:
        db_session = request.getfixturevalue("db_session")
        temporary_tables = (
            "inbound_whatsapp_events",
            "users",
            "complaints",
            "complaint_messages",
            "outbound_whatsapp_messages",
            "unsupported_whatsapp_messages",
        )
        try:
            for table_name in temporary_tables:
                db_session.execute(
                    text(
                        f'CREATE TEMPORARY TABLE "{table_name}" '
                        f'(LIKE public."{table_name}" INCLUDING ALL) '
                        "ON COMMIT PRESERVE ROWS"
                    )
                )
            db_session.commit()
            yield
        finally:
            db_session.rollback()
            for table_name in reversed(temporary_tables):
                db_session.execute(
                    text(f'DROP TABLE IF EXISTS pg_temp."{table_name}"')
                )
            db_session.commit()
        return

    yield


def process_incoming_message(**kwargs):
    return asyncio.run(async_process_incoming_message(**kwargs))


def _create_inbound_event(db, message):
    event = InboundWhatsAppEvent(
        event_key=f"test:{uuid.uuid4().hex}",
        event_type=InboundEventType.MESSAGE,
        status=InboundEventStatus.PENDING,
        whatsapp_message_id=message.whatsapp_message_id,
        sender_identifier=message.whatsapp_number,
        provider_timestamp=message.timestamp,
        event_payload=message.model_dump(mode="json"),
    )

    db.add(event)
    db.flush()
    return event


def _process_inbound_event_with_result(*, db, event, now=None):
    worker_id = "test-worker"
    results = []
    original_process = whatsapp_inbox_worker.process_incoming_message

    async def capture_result(**kwargs):
        if now is not None:
            kwargs["now"] = now
        result = await original_process(**kwargs)
        results.append(result)
        return result

    with patch.object(
        whatsapp_inbox_worker,
        "process_incoming_message",
        capture_result,
    ):
        processed = asyncio.run(
            process_one_inbound_event(
                db,
                worker_id=worker_id,
            )
        )

    assert processed is True

    db.refresh(event)
    assert event.status == InboundEventStatus.COMPLETED
    assert len(results) == 1

    return results[0], event


def process_incoming_message_with_inbox_event(*, db, message, now=None):
    event = _create_inbound_event(db, message)
    return _process_inbound_event_with_result(
        db=db,
        event=event,
        now=now,
    )

@pytest.mark.parametrize(
    ("incoming_type", "expected_type"),
    [
        (MessageKind.TEXT, MessageType.TEXT),
        (MessageKind.IMAGE, MessageType.IMAGE),
        (MessageKind.AUDIO, MessageType.AUDIO),
        (MessageKind.LOCATION, MessageType.LOCATION),
        (MessageKind.INTERACTIVE, MessageType.OTHER),
        (MessageKind.UNSUPPORTED, MessageType.OTHER),
    ],
)
def test_map_message_type(incoming_type, expected_type):
    assert _map_message_type(incoming_type) == expected_type


def create_incoming_message(
    message_type: MessageKind,
    **kwargs,
) -> IncomingWhatsAppMessage:

    return IncomingWhatsAppMessage(
        whatsapp_number=kwargs.pop(
            "whatsapp_number",
            "919876543210",
        ),
        whatsapp_message_id=kwargs.pop(
            "whatsapp_message_id",
            "wamid.test123",
        ),
        timestamp=kwargs.pop(
            "timestamp",
            datetime.now(UTC),
        ),
        message_type=message_type,
        **kwargs,
    )


def create_interactive_button_message(
    reply_id: str,
    whatsapp_message_id: str,
) -> IncomingWhatsAppMessage:
    return create_incoming_message(
        MessageKind.INTERACTIVE,
        whatsapp_message_id=whatsapp_message_id,
        interactive_reply=InteractiveReply(
            reply_type=InteractiveReplyType.BUTTON,
            reply_id=reply_id,
            title=reply_id,
        ),
    )


def create_interactive_list_message(
    reply_id: str,
    whatsapp_message_id: str,
) -> IncomingWhatsAppMessage:
    return create_incoming_message(
        MessageKind.INTERACTIVE,
        whatsapp_message_id=whatsapp_message_id,
        interactive_reply=InteractiveReply(
            reply_type=InteractiveReplyType.LIST,
            reply_id=reply_id,
            title="Selected complaint",
        ),
    )


def create_unsupported_message(
    whatsapp_message_id: str,
    whatsapp_number: str = "919876543210",
) -> IncomingWhatsAppMessage:
    return create_incoming_message(
        MessageKind.UNSUPPORTED,
        whatsapp_number=whatsapp_number,
        whatsapp_message_id=whatsapp_message_id,
        raw_type="sticker",
    )


@pytest.mark.parametrize(
    ("text", "expected_event"),
    [
        ("Yes", ConversationEvent.YES),
        ("yes", ConversationEvent.YES),
        ("Y", ConversationEvent.YES),
        ("No", ConversationEvent.NO),
        ("no", ConversationEvent.NO),
        ("N", ConversationEvent.NO),
        ("hi", ConversationEvent.MESSAGE_RECEIVED),
        ("hello", ConversationEvent.MESSAGE_RECEIVED),
        ("hey", ConversationEvent.MESSAGE_RECEIVED),
        ("My street has a water leak", ConversationEvent.MESSAGE_RECEIVED),
    ],
)
def test_classify_text_message(text, expected_event):
    message = create_incoming_message(
        MessageKind.TEXT,
        text_content=text,
    )

    assert _classify_message_event(message) == expected_event


@pytest.mark.parametrize(
    ("reply_id", "expected_event"),
    [
        ("complaint_add_more", ConversationEvent.YES),
        ("complaint_submit", ConversationEvent.NO),
        ("unknown_id", ConversationEvent.MESSAGE_RECEIVED),
    ],
)
def test_classify_interactive_message(reply_id, expected_event):
    message = create_incoming_message(
        MessageKind.INTERACTIVE,
        interactive_reply=InteractiveReply(
            reply_type=InteractiveReplyType.BUTTON,
            reply_id=reply_id,
            title="Some button",
        ),
    )

    assert _classify_message_event(message) == expected_event


@pytest.mark.parametrize(
    "conversation_state",
    [
        ConversationState.AWAITING_COMPLAINT,
        ConversationState.ASKING_FOR_MORE_INFO,
        ConversationState.AWAITING_ADDITIONAL_INFO,
    ],
)
def test_unsupported_message_preserves_active_draft_state(
    db_session,
    conversation_state,
):
    base_time = datetime(2026, 1, 1, tzinfo=UTC)
    user = get_or_create_user(db_session, "919876543210")
    complaint = get_or_create_active_complaint(db_session, user.id)
    complaint.created_at = base_time
    complaint.last_activity_at = base_time
    complaint.conversation_state = conversation_state
    db_session.flush()
    existing_message = None
    if conversation_state != ConversationState.AWAITING_COMPLAINT:
        existing_message = ComplaintMessage(
            complaint_id=complaint.id,
            whatsapp_message_id=f"wamid.unsupported-history-{conversation_state.value}",
            message_type=MessageType.TEXT,
            text_content="Previously reported issue.",
        )
        db_session.add(existing_message)
        db_session.flush()
    had_meaningful_details = has_meaningful_complaint_message(
        db_session,
        complaint.id,
    )

    result = process_incoming_message(
        db=db_session,
        message=create_unsupported_message("wamid.unsupported-active"),
        now=base_time + timedelta(hours=1),
    )

    assert result.complaint.id == complaint.id
    assert result.is_unsupported is True
    assert result.event is None
    assert result.submitted is False
    assert result.complaint.status == ComplaintStatus.DRAFT
    assert result.complaint.conversation_state == conversation_state
    assert result.complaint.last_activity_at == base_time
    assert result.message.message_type == MessageType.OTHER
    assert result.message.text_content is None
    assert result.message.media_id is None
    assert (
        has_meaningful_complaint_message(db_session, complaint.id)
        is had_meaningful_details
    )
    if existing_message is not None:
        assert db_session.get(ComplaintMessage, existing_message.id).text_content == (
            "Previously reported issue."
        )

    reply = get_whatsapp_reply(result)
    assert isinstance(reply, str)
    assert "text" in reply
    assert "photo/image" in reply
    assert "audio/voice" in reply
    assert "location" in reply
    assert db_session.query(Complaint).filter(Complaint.user_id == user.id).count() == 1
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(inbound_message_id=result.message.id)
        .count()
        == 1
    )


def test_unsupported_message_without_draft_uses_unlinked_outbox(db_session):
    message_id = "wamid.unsupported-no-draft"
    result = process_incoming_message(
        db=db_session,
        message=create_unsupported_message(message_id),
        now=datetime(2026, 1, 1, tzinfo=UTC),
    )

    unsupported_message = (
        db_session.query(UnsupportedWhatsAppMessage)
        .filter_by(whatsapp_message_id=message_id)
        .one()
    )
    outbound_message = (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(unsupported_inbound_message_id=unsupported_message.id)
        .one()
    )

    assert result.complaint is None
    assert result.message is None
    assert result.is_unsupported is True
    assert unsupported_message.user_id == result.user.id
    assert unsupported_message.raw_type == "sticker"
    assert outbound_message.inbound_message_id is None
    assert outbound_message.complaint_id is None
    assert outbound_message.unsupported_inbound_message_id == unsupported_message.id
    assert (
        db_session.query(Complaint)
        .filter(Complaint.user_id == result.user.id)
        .count()
        == 0
    )

    duplicate_result = process_incoming_message(
        db=db_session,
        message=create_unsupported_message(message_id),
        now=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(hours=1),
    )

    assert duplicate_result.is_duplicate is True
    assert duplicate_result.unsupported_inbound_message_id == unsupported_message.id
    assert get_whatsapp_reply(duplicate_result) is None
    assert (
        db_session.query(UnsupportedWhatsAppMessage)
        .filter(UnsupportedWhatsAppMessage.user_id == result.user.id)
        .count()
        == 1
    )
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(unsupported_inbound_message_id=unsupported_message.id)
        .count()
        == 1
    )
    assert (
        db_session.query(Complaint)
        .filter(Complaint.user_id == result.user.id)
        .count()
        == 0
    )


def test_new_user_receives_whatsapp_profile_name(db_session):
    result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="Streetlight is not working.",
            whatsapp_message_id="wamid.profile-new-user",
            whatsapp_profile_name="  WhatsApp Profile  ",
        ),
    )

    user = db_session.get(User, result.user.id)
    assert user is not None
    assert user.whatsapp_profile_name == "WhatsApp Profile"


def test_existing_user_profile_is_updated_without_changing_other_users(db_session):
    sender = "919876543210"
    other_sender = "919876543211"
    user = get_or_create_user(db_session, sender)
    user.whatsapp_profile_name = "Previous Profile"
    other_user = get_or_create_user(db_session, other_sender)
    other_user.whatsapp_profile_name = "Other Profile"
    db_session.flush()

    result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            whatsapp_number=sender,
            whatsapp_message_id="wamid.profile-update",
            text_content="A new complaint detail.",
            whatsapp_profile_name=" Updated Profile ",
        ),
    )

    db_session.refresh(user)
    db_session.refresh(other_user)
    assert result.user.id == user.id
    assert user.whatsapp_profile_name == "Updated Profile"
    assert other_user.whatsapp_profile_name == "Other Profile"


@pytest.mark.parametrize("profile_name", [None, "", "   "])
def test_missing_or_blank_profile_does_not_clear_existing_profile(
    db_session,
    profile_name,
):
    user = get_or_create_user(db_session, "919876543210")
    user.whatsapp_profile_name = "Stored Profile"
    db_session.flush()

    result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="Another complaint detail.",
            whatsapp_message_id=f"wamid.profile-empty-{uuid.uuid4()}",
            whatsapp_profile_name=profile_name,
        ),
    )

    db_session.refresh(user)
    assert result.user.id == user.id
    assert user.whatsapp_profile_name == "Stored Profile"


def test_worker_accepts_legacy_event_without_profile_name(db_session):
    message = create_incoming_message(
        MessageKind.TEXT,
        text_content="Legacy persisted message.",
        whatsapp_message_id="wamid.legacy-profile-event",
    )
    event = _create_inbound_event(db_session, message)
    event.event_payload.pop("whatsapp_profile_name", None)
    db_session.flush()

    result, completed_event = _process_inbound_event_with_result(
        db=db_session,
        event=event,
    )

    assert completed_event.status == InboundEventStatus.COMPLETED
    assert result.user.whatsapp_profile_name is None


def test_worker_processes_profile_name_from_persisted_event(db_session):
    message = create_incoming_message(
        MessageKind.TEXT,
        text_content="Profile event message.",
        whatsapp_message_id="wamid.profile-worker-event",
        whatsapp_profile_name="Worker Profile",
    )
    event = _create_inbound_event(db_session, message)

    result, completed_event = _process_inbound_event_with_result(
        db=db_session,
        event=event,
    )

    assert completed_event.status == InboundEventStatus.COMPLETED
    assert result.user.whatsapp_profile_name == "Worker Profile"


def test_unsupported_message_does_not_create_replacement_for_expired_draft(
    db_session,
):
    base_time = datetime(2026, 1, 1, tzinfo=UTC)
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="Water is leaking on my street.",
            whatsapp_message_id="wamid.unsupported-expiry-details",
        ),
        now=base_time,
    )
    first_result.complaint.created_at = base_time
    first_result.complaint.last_activity_at = base_time
    db_session.flush()

    unsupported_message_id = "wamid.unsupported-expiry"
    result = process_incoming_message(
        db=db_session,
        message=create_unsupported_message(unsupported_message_id),
        now=base_time + timedelta(hours=24),
    )

    assert result.complaint is None
    assert first_result.complaint.status == ComplaintStatus.ABANDONED
    assert (
        db_session.query(Complaint)
        .filter(Complaint.user_id == first_result.user.id)
        .count()
        == 1
    )
    assert (
        db_session.query(UnsupportedWhatsAppMessage)
        .filter_by(whatsapp_message_id=unsupported_message_id)
        .count()
        == 1
    )


def test_unsupported_duplicate_id_cannot_cross_users(db_session):
    message_id = "wamid.unsupported-cross-user"
    first_result = process_incoming_message(
        db=db_session,
        message=create_unsupported_message(
            message_id,
            "919876543210",
        ),
    )

    with pytest.raises(ValueError, match="another user"):
        process_incoming_message(
            db=db_session,
            message=create_unsupported_message(
                message_id,
                "919876543211",
            ),
        )

    assert (
        db_session.query(UnsupportedWhatsAppMessage)
        .filter_by(whatsapp_message_id=message_id)
        .count()
        == 1
    )
    assert (
        db_session.query(Complaint)
        .filter(Complaint.user_id == first_result.user.id)
        .count()
        == 0
    )


def test_image_caption_no_is_not_a_submission_command():
    message = create_incoming_message(
        MessageKind.IMAGE,
        media_id="media123",
        caption="No",
    )

    assert _classify_message_event(message) == ConversationEvent.MESSAGE_RECEIVED


def test_save_incoming_image_message_with_metadata(db_session):
    user = get_or_create_user(db_session, "919876543210")
    complaint = get_or_create_active_complaint(db_session, user.id)

    incoming_message = create_incoming_message(
        MessageKind.IMAGE,
        media_id="media123",
        media_mime_type="image/jpeg",
        caption="Large pothole near the main road",
        raw_type="image",
    )

    saved_message, is_new = _save_incoming_message(
        db_session,
        complaint,
        incoming_message,
    )

    assert is_new is True
    assert saved_message.complaint_id == complaint.id
    assert saved_message.whatsapp_message_id == "wamid.test123"
    assert saved_message.message_type == MessageType.IMAGE
    assert saved_message.media_id == "media123"
    assert saved_message.media_mime_type == "image/jpeg"
    assert saved_message.caption == "Large pothole near the main road"
    assert saved_message.raw_type == "image"

    stored_message = db_session.get(
        ComplaintMessage,
        saved_message.id,
    )

    assert stored_message is not None
    assert stored_message.media_id == "media123"


@pytest.mark.parametrize(
    ("message_type", "media_mime_type", "raw_type", "caption"),
    [
        (MessageKind.IMAGE, "image/jpeg", "image", "Pothole on Main Road"),
        (MessageKind.AUDIO, "audio/ogg; codecs=opus", "voice", None),
    ],
)
def test_process_media_message_persists_storage_key_and_metadata(
    db_session,
    monkeypatch,
    message_type,
    media_mime_type,
    raw_type,
    caption,
):
    downloads = []

    async def download_media(media_id, *, complaint_id=None, expected_mime_type):
        downloads.append((media_id, expected_mime_type))
        extension = ".jpg" if message_type == MessageKind.IMAGE else ".ogg"
        return WhatsAppMediaDownload(
            storage_key=f"whatsapp/{complaint_id}/{'a' * 32}{extension}",
            media_id=media_id,
            mime_type=media_mime_type.split(";")[0],
            size_bytes=128,
            sha256="a" * 64,
        )

    monkeypatch.setattr(
        processing_service,
        "download_whatsapp_media",
        download_media,
    )

    message = create_incoming_message(
        message_type,
        whatsapp_message_id=f"wamid.media-{raw_type}",
        media_id=f"media-{raw_type}",
        media_mime_type=media_mime_type,
        caption=caption,
        raw_type=raw_type,
    )
    activity_time = datetime(2026, 1, 1, tzinfo=UTC)
    result = process_incoming_message(
        db=db_session,
        message=message,
        now=activity_time,
    )
    stored_message = db_session.get(ComplaintMessage, result.message.id)

    assert downloads == [(message.media_id, media_mime_type)]
    assert result.message.whatsapp_message_id == message.whatsapp_message_id
    assert stored_message is not None
    expected_extension = ".jpg" if message_type == MessageKind.IMAGE else ".ogg"
    assert stored_message.media_storage_key.startswith("whatsapp/")
    assert stored_message.media_storage_key.endswith(expected_extension)
    assert stored_message.media_id == message.media_id
    assert stored_message.media_mime_type == media_mime_type
    assert stored_message.caption == caption
    assert stored_message.raw_type == raw_type
    assert stored_message.message_type == (
        MessageType.IMAGE if message_type == MessageKind.IMAGE else MessageType.AUDIO
    )
    assert result.complaint.last_activity_at == activity_time


def test_location_message_updates_draft_activity(db_session):
    activity_time = datetime(2026, 1, 1, tzinfo=UTC)

    result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.LOCATION,
            whatsapp_message_id="wamid.location-activity",
            latitude=Decimal("17.6599"),
            longitude=Decimal("75.9064"),
            location_name="Central Gate",
            location_address="Main Road",
        ),
        now=activity_time,
    )

    assert result.complaint.last_activity_at == activity_time


def test_duplicate_media_webhook_does_not_download_twice(
    db_session,
    monkeypatch,
):
    downloads = []

    async def download_media(media_id, *, complaint_id=None, expected_mime_type):
        downloads.append(media_id)
        return WhatsAppMediaDownload(
            storage_key=f"{'b' * 32}.png",
            media_id=media_id,
            mime_type="image/png",
            size_bytes=32,
            sha256="b" * 64,
        )

    monkeypatch.setattr(
        processing_service,
        "download_whatsapp_media",
        download_media,
    )
    message = create_incoming_message(
        MessageKind.IMAGE,
        whatsapp_message_id="wamid.duplicate-image",
        media_id="duplicate-media",
        media_mime_type="image/png",
    )

    first_result = process_incoming_message(db=db_session, message=message)
    duplicate_result = process_incoming_message(db=db_session, message=message)

    assert first_result.is_duplicate is False
    assert duplicate_result.is_duplicate is True
    assert duplicate_result.message.id == first_result.message.id
    assert downloads == ["duplicate-media"]
    assert (
        db_session.query(ComplaintMessage)
        .filter_by(whatsapp_message_id=message.whatsapp_message_id)
        .count()
        == 1
    )


@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_database_failure_after_supabase_upload_cleans_up(
    db_session,
    monkeypatch,
    cleanup_fails,
):
    cleanup_calls = []

    async def download_media(media_id, *, complaint_id=None, expected_mime_type):
        return WhatsAppMediaDownload(
            storage_key=f"whatsapp/{complaint_id}/cleanup.jpg",
            media_id=media_id,
            mime_type="image/jpeg",
            size_bytes=12,
            sha256="b" * 64,
        )

    async def remove_media(storage_key):
        cleanup_calls.append(storage_key)
        if cleanup_fails:
            raise WhatsAppMediaDownloadError("simulated cleanup failure")

    monkeypatch.setattr(
        processing_service,
        "download_whatsapp_media",
        download_media,
    )
    monkeypatch.setattr(
        processing_service,
        "remove_stored_whatsapp_media",
        remove_media,
    )

    def fail_database_save(*args, **kwargs):
        raise RuntimeError("simulated database save failure")

    monkeypatch.setattr(
        processing_service,
        "_save_incoming_message",
        fail_database_save,
    )

    message = create_incoming_message(
        MessageKind.IMAGE,
        whatsapp_message_id=f"wamid.cleanup-failure-{uuid.uuid4()}",
        media_id="cleanup-media",
        media_mime_type="image/jpeg",
    )

    with pytest.raises(RuntimeError, match="simulated database save failure"):
        process_incoming_message(db=db_session, message=message)

    assert len(cleanup_calls) == 1
    assert cleanup_calls[0].startswith("whatsapp/")


def test_successful_commit_persists_media_and_does_not_cleanup_object(
    db_session,
    monkeypatch,
):
    cleanup_calls = []

    async def download_media(media_id, *, complaint_id=None, expected_mime_type):
        return WhatsAppMediaDownload(
            storage_key=f"whatsapp/{complaint_id}/committed.jpg",
            media_id=media_id,
            mime_type="image/jpeg",
            size_bytes=12,
            sha256="c" * 64,
        )

    async def remove_media(storage_key):
        cleanup_calls.append(storage_key)

    monkeypatch.setattr(
        processing_service,
        "download_whatsapp_media",
        download_media,
    )
    monkeypatch.setattr(
        processing_service,
        "remove_stored_whatsapp_media",
        remove_media,
    )

    message = create_incoming_message(
        MessageKind.IMAGE,
        whatsapp_message_id=f"wamid.committed-media-{uuid.uuid4()}",
        media_id="committed-media",
        media_mime_type="image/jpeg",
    )

    result = process_incoming_message(db=db_session, message=message)

    assert cleanup_calls == []
    db_session.expire_all()
    stored_message = (
        db_session.query(ComplaintMessage)
        .filter_by(whatsapp_message_id=message.whatsapp_message_id)
        .first()
    )
    assert stored_message is not None
    assert stored_message.id == result.message.id
    assert stored_message.media_storage_key.startswith("whatsapp/")
    assert stored_message.media_storage_key.endswith("/committed.jpg")


def test_media_download_failure_preserves_existing_draft(
    db_session,
    monkeypatch,
):
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            whatsapp_message_id="wamid.preexisting-draft",
            text_content="Water is leaking on Main Road.",
        ),
    )

    async def fail_download(media_id, *, complaint_id=None, expected_mime_type):
        raise WhatsAppMediaDownloadError("Mock media download failure")

    monkeypatch.setattr(
        processing_service,
        "download_whatsapp_media",
        fail_download,
    )
    media_message = create_incoming_message(
        MessageKind.IMAGE,
        whatsapp_message_id="wamid.failed-image",
        media_id="failed-media",
        media_mime_type="image/jpeg",
    )

    with pytest.raises(
        WhatsAppMediaDownloadError,
        match="Mock media download failure",
    ):
        process_incoming_message(db=db_session, message=media_message)

    db_session.expire_all()
    existing_draft = db_session.get(Complaint, first_result.complaint.id)

    assert existing_draft is not None
    assert existing_draft.status == ComplaintStatus.DRAFT
    assert existing_draft.conversation_state == ConversationState.ASKING_FOR_MORE_INFO
    assert (
        db_session.query(ComplaintMessage)
        .filter_by(whatsapp_message_id=media_message.whatsapp_message_id)
        .count()
        == 0
    )
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter(OutboundWhatsAppMessage.inbound_message_id == first_result.message.id)
        .count()
        == 1
    )


def test_save_incoming_location_message(db_session):
    user = get_or_create_user(db_session, "919876543210")
    complaint = get_or_create_active_complaint(db_session, user.id)

    incoming_message = create_incoming_message(
        MessageKind.LOCATION,
        latitude=Decimal("17.6599"),
        longitude=Decimal("75.9064"),
        location_name="Solapur",
        location_address="Solapur, Maharashtra",
    )

    saved_message, is_new = _save_incoming_message(
        db_session,
        complaint,
        incoming_message,
    )

    assert is_new is True
    assert saved_message.message_type == MessageType.LOCATION
    assert saved_message.latitude == Decimal("17.6599")
    assert saved_message.longitude == Decimal("75.9064")
    assert saved_message.location_name == "Solapur"
    assert saved_message.location_address == "Solapur, Maharashtra"


def test_save_incoming_interactive_message(db_session):
    user = get_or_create_user(db_session, "919876543210")
    complaint = get_or_create_active_complaint(db_session, user.id)

    incoming_message = create_incoming_message(
        MessageKind.INTERACTIVE,
        interactive_reply=InteractiveReply(
            reply_type=InteractiveReplyType.BUTTON,
            reply_id="complaint_add_more",
            title="Yes",
        ),
    )

    saved_message, is_new = _save_incoming_message(
        db_session,
        complaint,
        incoming_message,
    )

    assert is_new is True
    assert saved_message.message_type == MessageType.OTHER
    assert saved_message.interactive_reply_type == "BUTTON"
    assert saved_message.interactive_reply_id == "complaint_add_more"
    assert saved_message.interactive_reply_title == "Yes"
    assert saved_message.text_content is None


def test_build_duplicate_result_returns_existing_complaint(db_session):
    user = get_or_create_user(db_session, "919876543210")
    complaint = get_or_create_active_complaint(db_session, user.id)

    saved_message, _ = _save_incoming_message(
        db_session,
        complaint,
        create_incoming_message(
            MessageKind.TEXT,
            text_content="Water supply is unavailable.",
        ),
    )

    result = _build_duplicate_result(
        db_session,
        saved_message,
        user,
    )

    assert result.user.id == user.id
    assert result.complaint.id == complaint.id
    assert result.message.id == saved_message.id
    assert result.event is None
    assert result.is_duplicate is True
    assert result.submitted is False
    assert result.needs_more_information is False


def test_build_duplicate_result_rejects_another_users_message(
    db_session,
):
    first_user = get_or_create_user(db_session, "919876543210")
    second_user = get_or_create_user(db_session, "919876543211")

    complaint = get_or_create_active_complaint(
        db_session,
        first_user.id,
    )

    saved_message, _ = _save_incoming_message(
        db_session,
        complaint,
        create_incoming_message(
            MessageKind.TEXT,
            text_content="Water supply is unavailable.",
        ),
    )

    with pytest.raises(
        ValueError,
        match="another user",
    ):
        _build_duplicate_result(
            db_session,
            saved_message,
            second_user,
        )


@pytest.mark.parametrize(
    ("initial_state", "event", "expected_state"),
    [
        (
            ConversationState.AWAITING_COMPLAINT,
            ConversationEvent.MESSAGE_RECEIVED,
            ConversationState.ASKING_FOR_MORE_INFO,
        ),
        (
            ConversationState.ASKING_FOR_MORE_INFO,
            ConversationEvent.YES,
            ConversationState.AWAITING_ADDITIONAL_INFO,
        ),
        (
            ConversationState.ASKING_FOR_MORE_INFO,
            ConversationEvent.NO,
            ConversationState.COMPLETED,
        ),
        (
            ConversationState.AWAITING_ADDITIONAL_INFO,
            ConversationEvent.MESSAGE_RECEIVED,
            ConversationState.ASKING_FOR_MORE_INFO,
        ),
    ],
)
def test_update_conversation_state(
    db_session,
    initial_state,
    event,
    expected_state,
):
    user = get_or_create_user(db_session, "919876543210")
    complaint = get_or_create_active_complaint(db_session, user.id)

    complaint.conversation_state = initial_state

    _update_conversation_state(complaint, event)

    assert complaint.conversation_state == expected_state


def test_try_submit_complaint_with_meaningful_message(db_session):
    user = get_or_create_user(db_session, "919876543210")
    complaint = get_or_create_active_complaint(db_session, user.id)

    _save_incoming_message(
        db_session,
        complaint,
        create_incoming_message(
            MessageKind.TEXT,
            text_content="There is a water leakage near my house.",
        ),
    )

    submitted = _try_submit_complaint(db_session, complaint)

    assert submitted is True
    assert complaint.status == ComplaintStatus.SUBMITTED
    assert complaint.conversation_state == ConversationState.COMPLETED
    assert complaint.complaint_number.startswith("CMP-")


def test_try_submit_complaint_without_meaningful_message(db_session):
    user = get_or_create_user(db_session, "919876543210")
    complaint = get_or_create_active_complaint(db_session, user.id)

    submitted = _try_submit_complaint(db_session, complaint)

    assert submitted is False
    assert complaint.status == ComplaintStatus.DRAFT
    assert complaint.conversation_state == ConversationState.ASKING_FOR_MORE_INFO
    assert complaint.complaint_number is None
    assert complaint.completed_at is None


def test_get_locked_user_creates_and_returns_user(db_session):
    user = _get_locked_user(
        db=db_session,
        whatsapp_number="919876543210",
    )

    assert user.id is not None
    assert user.whatsapp_number == "+919876543210"

    db_session.commit()

    persisted_user = db_session.get(User, user.id)
    assert persisted_user is not None


def test_process_incoming_message_creates_user_and_draft(
    db_session,
):
    message = create_incoming_message(
        message_type=MessageKind.TEXT,
        text_content="There is a water leak on my street",
    )

    result = process_incoming_message(
        db=db_session,
        message=message,
    )

    assert result.is_duplicate is False
    assert result.submitted is False
    assert result.needs_more_information is False
    assert result.event == ConversationEvent.MESSAGE_RECEIVED

    assert result.user.whatsapp_number == "+919876543210"

    assert result.complaint.status == ComplaintStatus.DRAFT
    assert result.complaint.conversation_state == ConversationState.ASKING_FOR_MORE_INFO

    assert result.message.text_content == ("There is a water leak on my street")

    assert result.message.complaint_id == result.complaint.id


def test_greeting_starts_new_conversation_without_complaint_details(
    db_session,
):
    message = create_incoming_message(
        message_type=MessageKind.TEXT,
        text_content="Hi",
        whatsapp_message_id="wamid.greeting-new",
    )
    result, event = process_incoming_message_with_inbox_event(
        db=db_session,
        message=message,
    )

    assert result.event == ConversationEvent.MESSAGE_RECEIVED
    assert result.is_greeting is True

    # A greeting must not create a complaint draft.
    assert result.complaint is None
    assert result.message is None
    assert (
        db_session.query(ComplaintMessage)
        .filter_by(whatsapp_message_id=message.whatsapp_message_id)
        .count()
        == 0
    )

    # The user should still be created or retrieved.
    user = (
        db_session.query(User)
        .filter_by(whatsapp_number=result.user.whatsapp_number)
        .one()
    )
    assert user is not None

    # Verify that the reply was queued against the inbox event.
    outbound_message = (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(inbound_event_id=event.id)
        .one()
    )

    assert outbound_message.recipient == "919876543210"
    assert outbound_message.status == OutboundMessageStatus.PENDING

    # The first-time user should receive the welcome menu.
    assert outbound_message.interactive_buttons == [
        {
            "id": "menu_register_complaint",
            "title": "Register a Complaint",
        }
    ]


@pytest.mark.parametrize(
    "visible_status",
    [ComplaintStatus.UNDER_REVIEW, ComplaintStatus.RESOLVED],
)
def test_visible_complaint_status_qualifies_for_returning_user_menu(
    db_session,
    visible_status,
):
    user = get_or_create_user(db_session, "919876543212")
    complaint = Complaint(
        user_id=user.id,
        complaint_number=f"CMP-{visible_status.value}",
        status=visible_status,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()

    greeting_result, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            whatsapp_number="919876543212",
            text_content="Hi",
            whatsapp_message_id=f"wamid.visible-{visible_status.value}-hi",
        ),
    )

    assert greeting_result.has_submitted_complaints is True
    greeting_reply = get_whatsapp_reply(greeting_result)
    assert isinstance(greeting_reply, InteractiveWhatsAppReply)
    assert {
        "id": "menu_view_status",
        "title": "View Status",
    } in greeting_reply.buttons

    status_result, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_interactive_button_message(
            "menu_view_status",
            f"wamid.visible-{visible_status.value}-status",
        ).model_copy(update={"whatsapp_number": "919876543212"}),
    )

    assert status_result.complaint_statuses == (
        processing_service.ComplaintStatusSummary(
            complaint_id=complaint.id,
            complaint_number=complaint.complaint_number,
            status=visible_status,
            created_at=complaint.created_at,
            description="No description provided",
        ),
    )

    list_reply = get_whatsapp_reply(status_result)
    assert isinstance(list_reply, InteractiveWhatsAppListReply)
    assert list_reply.rows[0]["id"] == str(complaint.id)


def test_status_list_contains_latest_five_with_original_descriptions(db_session):
    user = get_or_create_user(db_session, "919876543212")
    base_time = datetime(2026, 12, 1, tzinfo=UTC)
    complaints = []

    for index in range(6):
        created_at = base_time + timedelta(days=index)
        complaint = Complaint(
            user_id=user.id,
            complaint_number=f"CMP-LIST-{index}",
            status=ComplaintStatus.SUBMITTED,
            conversation_state=ConversationState.COMPLETED,
            created_at=created_at,
        )
        db_session.add(complaint)
        db_session.flush()
        db_session.add(
            ComplaintMessage(
                complaint_id=complaint.id,
                whatsapp_message_id=f"wamid.list-description-{index}",
                message_type=MessageType.TEXT,
                text_content=(
                    "  Original\tissue 5 — café & road "
                    if index == 5
                    else f"  Original   issue {index}\nnear the road "
                ),
                created_at=created_at + timedelta(minutes=1),
            )
        )
        complaints.append(complaint)
    db_session.flush()

    result, event = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_interactive_button_message(
            "menu_view_status",
            "wamid.status-list-five",
        ).model_copy(update={"whatsapp_number": "919876543212"}),
    )

    reply = get_whatsapp_reply(result)
    assert isinstance(reply, InteractiveWhatsAppListReply)
    assert [row["id"] for row in reply.rows] == [
        str(complaints[index].id) for index in range(5, 0, -1)
    ]
    assert [row["title"] for row in reply.rows] == [
        f"CMP-LIST-{index}" for index in range(5, 0, -1)
    ]
    assert len({row["id"] for row in reply.rows}) == len(reply.rows)
    assert all(len(row["title"]) <= 24 for row in reply.rows)
    assert all(len(row["description"]) <= 72 for row in reply.rows)
    assert reply.rows[0]["description"].startswith(
        "Original issue 5 — café & road"
    )

    assert len(reply.rows) == 5
    outbound = (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(inbound_event_id=event.id)
        .one()
    )
    assert outbound.interactive_buttons["type"] == "list"
    assert outbound.interactive_buttons["rows"] == list(reply.rows)
    assert outbound.complaint_id is None


def test_status_list_uses_safe_description_for_media_only_complaint(db_session):
    user = get_or_create_user(db_session, "919876543212")
    complaint = Complaint(
        user_id=user.id,
        complaint_number="CMP-MEDIA-ONLY",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()
    db_session.add(
        ComplaintMessage(
            complaint_id=complaint.id,
            whatsapp_message_id="wamid.media-only",
            message_type=MessageType.IMAGE,
            media_id="meta-media",
            caption=" \n\t ",
        )
    )
    db_session.flush()

    result, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_interactive_button_message(
            "menu_view_status",
            "wamid.status-media-only",
        ).model_copy(update={"whatsapp_number": "919876543212"}),
    )

    reply = get_whatsapp_reply(result)
    assert isinstance(reply, InteractiveWhatsAppListReply)
    assert reply.rows[0]["description"].startswith("Photo complaint ·")


def test_list_selection_is_scoped_to_sender_and_preserves_unrelated_draft(
    db_session,
):
    user = get_or_create_user(db_session, "919876543212")
    other_user = get_or_create_user(db_session, "919876543213")
    selected = Complaint(
        user_id=user.id,
        complaint_number="CMP-SELECTED",
        status=ComplaintStatus.UNDER_REVIEW,
        conversation_state=ConversationState.COMPLETED,
    )
    draft = Complaint(
        user_id=user.id,
        status=ComplaintStatus.DRAFT,
        conversation_state=ConversationState.ASKING_FOR_MORE_INFO,
    )
    foreign = Complaint(
        user_id=other_user.id,
        complaint_number="CMP-FOREIGN",
        status=ComplaintStatus.RESOLVED,
        conversation_state=ConversationState.COMPLETED,
    )
    ineligible = Complaint(
        user_id=user.id,
        status=ComplaintStatus.ABANDONED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add_all([selected, draft, foreign, ineligible])
    db_session.flush()
    db_session.add(
        ComplaintMessage(
            complaint_id=selected.id,
            whatsapp_message_id="wamid.selected-description",
            message_type=MessageType.TEXT,
            text_content="Road is damaged near the school",
        )
    )
    db_session.flush()
    original_draft_state = draft.conversation_state

    result, event = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_interactive_list_message(
            str(selected.id),
            "wamid.list-select-valid",
        ).model_copy(update={"whatsapp_number": "919876543212"}),
    )

    reply = get_whatsapp_reply(result)
    assert result.selected_status_complaint is not None
    assert result.selected_status_complaint.complaint_id == selected.id
    assert isinstance(reply, str)
    assert "CMP-SELECTED" in reply
    assert "Under Review" in reply
    assert "Road is damaged near the school" in reply
    assert draft.conversation_state == original_draft_state

    selected_outbound = (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(inbound_event_id=event.id)
        .one()
    )
    # Selection replies are linked to the selected complaint, never the active draft.
    assert selected_outbound.complaint_id == selected.id
    processing_service._enqueue_outbound_reply(
        db_session,
        result,
        "919876543212",
        inbox_event_id=event.id,
    )
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(inbound_event_id=event.id)
        .count()
        == 1
    )

    invalid_ids = (
        ("not-a-uuid", "malformed"),
        (str(uuid.uuid4()), "unknown"),
        (str(foreign.id), "foreign"),
        (str(ineligible.id), "ineligible"),
    )
    for selected_id, suffix in invalid_ids:
        invalid_result, event = process_incoming_message_with_inbox_event(
            db=db_session,
            message=create_interactive_list_message(
                selected_id,
                f"wamid.list-select-{suffix}",
            ).model_copy(update={"whatsapp_number": "919876543212"}),
        )
        invalid_reply = get_whatsapp_reply(invalid_result)
        assert invalid_result.selected_status_complaint is None
        assert invalid_result.status_selection is True
        assert "couldn't find that complaint" in invalid_reply
        assert "CMP-FOREIGN" not in invalid_reply
        outbound = (
            db_session.query(OutboundWhatsAppMessage)
            .filter_by(inbound_event_id=event.id)
            .one()
        )
        assert outbound.complaint_id is None

    assert (
        db_session.query(ComplaintMessage)
        .filter_by(complaint_id=selected.id)
        .count()
        == 1
    )


def test_greeting_preserves_active_draft_and_conversation_state(
    db_session,
):
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="There is a water leak on my street",
            whatsapp_message_id="wamid.greeting-active-details",
        ),
    )

    greeting_result, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="Hey!",
            whatsapp_message_id="wamid.greeting-active",
        ),
    )

    assert greeting_result.is_greeting is True
    assert greeting_result.complaint.id == first_result.complaint.id
    assert greeting_result.complaint.status == ComplaintStatus.DRAFT
    assert (
        greeting_result.complaint.conversation_state
        == ConversationState.ASKING_FOR_MORE_INFO
    )
    assert greeting_result.message.text_content == "Hey!"
    assert greeting_result.message.complaint_id == first_result.complaint.id
    assert (
        db_session.query(ComplaintMessage)
        .filter_by(whatsapp_message_id="wamid.greeting-active")
        .count()
        == 1
    )
    greeting_reply = get_whatsapp_reply(greeting_result)
    assert isinstance(greeting_reply, InteractiveWhatsAppReply)
    assert greeting_reply.body == (
        "You have an unfinished complaint. What would you like to do?"
    )
    assert greeting_reply.buttons == (
        {"id": "complaint_resume_old", "title": "Continue Previous"},
        {"id": "complaint_discard_old", "title": "Discard Previous"},
        {"id": "complaint_create_new", "title": "Register New"},
    )

    yes_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="Yes",
            whatsapp_message_id="wamid.greeting-active-yes",
        ),
    )
    additional_info_greeting, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="Hi",
            whatsapp_message_id="wamid.greeting-awaiting-additional",
        ),
        now=datetime.now(UTC) + timedelta(seconds=61),
    )

    assert (
        yes_result.complaint.conversation_state
        == ConversationState.AWAITING_ADDITIONAL_INFO
    )
    assert additional_info_greeting.complaint.id == first_result.complaint.id
    assert (
        additional_info_greeting.complaint.conversation_state
        == ConversationState.AWAITING_ADDITIONAL_INFO
    )
    assert additional_info_greeting.message.text_content == "Hi"
    additional_info_reply = get_whatsapp_reply(additional_info_greeting)
    assert isinstance(additional_info_reply, InteractiveWhatsAppReply)
    assert additional_info_reply.body == (
        "You have an unfinished complaint. What would you like to do?"
    )
    assert additional_info_reply.buttons == (
        {"id": "complaint_resume_old", "title": "Continue Previous"},
        {"id": "complaint_discard_old", "title": "Discard Previous"},
        {"id": "complaint_create_new", "title": "Register New"},
    )


def test_greeting_is_persisted_once_with_original_text_for_active_complaint(
    db_session,
):
    user = get_or_create_user(db_session, "919876543210")
    complaint = get_or_create_active_complaint(db_session, user.id)
    message = create_incoming_message(
        MessageKind.TEXT,
        text_content="Hi",
        whatsapp_message_id="wamid.greeting-persisted",
    )

    first_result = process_incoming_message(db=db_session, message=message)
    duplicate_result = process_incoming_message(db=db_session, message=message)

    assert first_result.is_greeting is True
    assert first_result.message.text_content == "Hi"
    assert first_result.message.complaint_id == complaint.id
    assert duplicate_result.is_duplicate is True
    assert (
        db_session.query(ComplaintMessage)
        .filter_by(whatsapp_message_id=message.whatsapp_message_id)
        .count()
        == 1
    )


def test_normal_text_message_persists_original_text(db_session):
    result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="Water is leaking on the street.",
            whatsapp_message_id="wamid.normal-text-persisted",
        ),
    )

    assert result.message.text_content == "Water is leaking on the street."


def test_greeting_after_submission_does_not_create_a_new_draft(
    db_session,
):
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="There is a water leak on my street",
            whatsapp_message_id="wamid.greeting-submitted-details",
        ),
    )

    submission_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="No",
            whatsapp_message_id="wamid.greeting-submitted-no",
        ),
    )

    greeting_result, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="Hello",
            whatsapp_message_id="wamid.greeting-after-submit",
        ),
    )

    assert submission_result.submitted is True
    assert submission_result.complaint.status == ComplaintStatus.SUBMITTED
    assert greeting_result.is_greeting is True
    assert greeting_result.complaint is None
    assert greeting_result.message is None
    assert (
        db_session.query(Complaint)
        .filter(
            Complaint.user_id == first_result.user.id,
            Complaint.status == ComplaintStatus.DRAFT,
        )
        .count()
        == 0
    )
    greeting_reply = get_whatsapp_reply(greeting_result)
    assert isinstance(greeting_reply, InteractiveWhatsAppReply)
    assert greeting_reply.body == "👋 Welcome! How can I help you today?"


def test_expired_draft_is_abandoned_and_history_is_retained(db_session):
    last_activity = datetime(2026, 1, 1, tzinfo=UTC)
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="There is a water leak on my street",
            whatsapp_message_id="wamid.expired-draft-original",
        ),
        now=last_activity,
    )
    original_message_id = first_result.message.id
    first_result.complaint.created_at = last_activity
    first_result.complaint.last_activity_at = last_activity
    db_session.flush()

    replacement_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="A new street light is broken",
            whatsapp_message_id="wamid.expired-draft-replacement",
        ),
        now=last_activity + timedelta(hours=24),
    )

    assert first_result.complaint.status == ComplaintStatus.ABANDONED
    assert replacement_result.complaint.id != first_result.complaint.id
    assert replacement_result.complaint.status == ComplaintStatus.DRAFT
    assert replacement_result.complaint.last_activity_at == (
        last_activity + timedelta(hours=24)
    )
    assert (
        db_session.get(ComplaintMessage, original_message_id).complaint_id
        == first_result.complaint.id
    )


def test_greeting_does_not_refresh_active_draft_activity(db_session):
    last_activity = datetime(2026, 1, 1, tzinfo=UTC)
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="There is a water leak on my street",
            whatsapp_message_id="wamid.greeting-expiry-original",
        ),
        now=last_activity,
    )
    first_result.complaint.created_at = last_activity
    first_result.complaint.last_activity_at = last_activity
    db_session.flush()

    greeting_result, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="Hi",
            whatsapp_message_id="wamid.greeting-before-expiry",
        ),
        now=last_activity + timedelta(hours=23),
    )

    assert greeting_result.complaint.id == first_result.complaint.id
    assert greeting_result.complaint.status == ComplaintStatus.DRAFT
    assert greeting_result.complaint.last_activity_at == last_activity
    assert greeting_result.message.text_content == "Hi"


def test_greeting_after_expiry_does_not_create_a_fresh_draft(db_session):
    last_activity = datetime(2026, 1, 1, tzinfo=UTC)
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="There is a water leak on my street",
            whatsapp_message_id="wamid.expired-greeting-original",
        ),
        now=last_activity,
    )
    first_result.complaint.created_at = last_activity
    first_result.complaint.last_activity_at = last_activity
    db_session.flush()

    greeting_result, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="Hello",
            whatsapp_message_id="wamid.expired-greeting-new",
        ),
        now=last_activity + timedelta(hours=24),
    )

    assert first_result.complaint.status == ComplaintStatus.ABANDONED
    assert greeting_result.complaint is None
    assert greeting_result.message is None
    assert (
        db_session.query(Complaint)
        .filter(
            Complaint.user_id == first_result.user.id,
            Complaint.status == ComplaintStatus.DRAFT,
        )
        .count()
        == 0
    )
    greeting_reply = get_whatsapp_reply(greeting_result)
    assert isinstance(greeting_reply, InteractiveWhatsAppReply)
    assert greeting_reply.body == "👋 Hello! Welcome. How can I help you today?"


def test_activity_timestamp_updates_only_for_meaningful_messages(db_session):
    first_activity = datetime(2026, 1, 1, tzinfo=UTC)
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="There is a water leak on my street",
            whatsapp_message_id="wamid.activity-original",
        ),
        now=first_activity,
    )
    first_result.complaint.created_at = first_activity
    db_session.flush()

    yes_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="Yes",
            whatsapp_message_id="wamid.activity-command",
        ),
        now=first_activity + timedelta(hours=1),
    )
    yes_activity = yes_result.complaint.last_activity_at
    greeting_result, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="Hey",
            whatsapp_message_id="wamid.activity-greeting",
        ),
        now=first_activity + timedelta(hours=2),
    )
    greeting_activity = greeting_result.complaint.last_activity_at
    details_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="The leak is beside the park entrance.",
            whatsapp_message_id="wamid.activity-details",
        ),
        now=first_activity + timedelta(hours=3),
    )

    assert yes_activity == first_activity
    assert greeting_activity == first_activity
    assert details_result.complaint.last_activity_at == (
        first_activity + timedelta(hours=3)
    )
    assert details_result.complaint.last_activity_at.tzinfo is not None
    assert details_result.complaint.last_activity_at.astimezone(
        UTC
    ).utcoffset() == timedelta(0)


def test_duplicate_webhook_does_not_refresh_activity_or_create_complaint(
    db_session,
):
    last_activity = datetime(2026, 1, 1, tzinfo=UTC)
    message = create_incoming_message(
        MessageKind.TEXT,
        text_content="There is a water leak on my street",
        whatsapp_message_id="wamid.activity-duplicate",
    )
    first_result = process_incoming_message(
        db=db_session,
        message=message,
        now=last_activity,
    )
    first_result.complaint.created_at = last_activity
    first_result.complaint.last_activity_at = last_activity
    db_session.flush()

    duplicate_result = process_incoming_message(
        db=db_session,
        message=message,
        now=last_activity + timedelta(hours=25),
    )

    assert duplicate_result.is_duplicate is True
    assert duplicate_result.complaint.id == first_result.complaint.id
    assert duplicate_result.complaint.status == ComplaintStatus.DRAFT
    assert duplicate_result.complaint.last_activity_at == last_activity
    assert (
        db_session.query(Complaint)
        .filter(Complaint.user_id == first_result.user.id)
        .count()
        == 1
    )


def test_expiry_for_one_user_does_not_affect_another_users_draft(db_session):
    last_activity = datetime(2026, 1, 1, tzinfo=UTC)
    first_user_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="Water is leaking on my street.",
            whatsapp_number="919876543210",
            whatsapp_message_id="wamid.user-one-original",
        ),
        now=last_activity,
    )
    second_user_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="The road has a pothole.",
            whatsapp_number="919876543211",
            whatsapp_message_id="wamid.user-two-original",
        ),
        now=last_activity,
    )
    for result in (first_user_result, second_user_result):
        result.complaint.created_at = last_activity
        result.complaint.last_activity_at = last_activity
    db_session.flush()

    replacement_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="A new issue for the first user.",
            whatsapp_number="919876543210",
            whatsapp_message_id="wamid.user-one-after-expiry",
        ),
        now=last_activity + timedelta(hours=24),
    )

    assert first_user_result.complaint.status == ComplaintStatus.ABANDONED
    assert second_user_result.complaint.status == ComplaintStatus.DRAFT
    assert replacement_result.complaint.user_id == first_user_result.user.id
    assert replacement_result.complaint.id != first_user_result.complaint.id


@pytest.mark.parametrize(
    ("reply_text", "expected_event", "expected_state", "submitted"),
    [
        (
            "Yeah",
            ConversationEvent.YES,
            ConversationState.AWAITING_ADDITIONAL_INFO,
            False,
        ),
        (
            "yep",
            ConversationEvent.YES,
            ConversationState.AWAITING_ADDITIONAL_INFO,
            False,
        ),
        (
            "Sure!",
            ConversationEvent.YES,
            ConversationState.AWAITING_ADDITIONAL_INFO,
            False,
        ),
        (
            "Nope",
            ConversationEvent.NO,
            ConversationState.COMPLETED,
            True,
        ),
    ],
)
def test_common_typed_replies_work_in_add_more_decision_state(
    db_session,
    reply_text,
    expected_event,
    expected_state,
    submitted,
):
    base_time = datetime(2026, 1, 1, tzinfo=UTC)
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="The streetlight is not working.",
            whatsapp_message_id=f"wamid.variant-details-{reply_text}",
        ),
        now=base_time,
    )
    reply_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content=reply_text,
            whatsapp_message_id=f"wamid.variant-reply-{reply_text}",
        ),
        now=base_time + timedelta(hours=1),
    )

    assert reply_result.event == expected_event
    assert reply_result.submitted is submitted
    assert reply_result.complaint.conversation_state == expected_state
    assert reply_result.complaint.last_activity_at == base_time
    assert reply_result.complaint.id == first_result.complaint.id


@pytest.mark.parametrize(
    "reply_text",
    ["Maybe", "Not sure!", " unsure ", "ok", "OK", "Okay", "okay"],
)
def test_ambiguous_short_reply_clarifies_without_changing_draft(
    db_session,
    reply_text,
):
    base_time = datetime(2026, 1, 1, tzinfo=UTC)
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="The streetlight is not working.",
            whatsapp_message_id=f"wamid.ambiguous-details-{reply_text}",
        ),
        now=base_time,
    )
    ambiguous_message = create_incoming_message(
        MessageKind.TEXT,
        text_content=reply_text,
        whatsapp_message_id=f"wamid.ambiguous-reply-{reply_text}",
    )
    result = process_incoming_message(
        db=db_session,
        message=ambiguous_message,
        now=base_time + timedelta(hours=1),
    )

    assert result.is_ambiguous_reply is True
    assert result.event == ConversationEvent.MESSAGE_RECEIVED
    assert result.submitted is False
    assert result.complaint.id == first_result.complaint.id
    assert result.complaint.status == ComplaintStatus.DRAFT
    assert result.complaint.conversation_state == ConversationState.ASKING_FOR_MORE_INFO
    assert result.complaint.last_activity_at == base_time
    assert result.message.message_type == MessageType.OTHER
    assert result.message.text_content == reply_text

    reply = get_whatsapp_reply(result)
    assert isinstance(reply, InteractiveWhatsAppReply)
    assert (
        "Would you like to add more details, or submit your complaint? "
        "Please choose one."
    ) in reply.body
    assert "add more details" in reply.body
    assert "submit your complaint" in reply.body
    assert reply.buttons == (
        {"id": "complaint_add_more", "title": "Yes, add details"},
        {"id": "complaint_submit", "title": "No, submit"},
    )

    duplicate_result = process_incoming_message(
        db=db_session,
        message=ambiguous_message,
        now=base_time + timedelta(hours=2),
    )

    assert duplicate_result.is_duplicate is True
    assert duplicate_result.complaint.last_activity_at == base_time
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter(OutboundWhatsAppMessage.complaint_id == first_result.complaint.id)
        .count()
        == 2
    )


def test_maybe_is_complaint_detail_when_not_awaiting_add_more_decision(db_session):
    base_time = datetime(2026, 1, 1, tzinfo=UTC)

    result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="Maybe the road is blocked.",
            whatsapp_message_id="wamid.maybe-complaint-detail",
        ),
        now=base_time,
    )

    assert result.is_ambiguous_reply is False
    assert result.event == ConversationEvent.MESSAGE_RECEIVED
    assert result.message.message_type == MessageType.TEXT
    assert result.message.text_content == "Maybe the road is blocked."
    assert result.complaint.conversation_state == ConversationState.ASKING_FOR_MORE_INFO
    assert result.complaint.last_activity_at == base_time


def test_ordinary_complaint_text_is_not_ambiguous_while_asking_for_more(
    db_session,
):
    base_time = datetime(2026, 1, 1, tzinfo=UTC)
    process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="Water is leaking on the main road.",
            whatsapp_message_id="wamid.ordinary-details-first",
        ),
        now=base_time,
    )

    result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="The streetlight is not working.",
            whatsapp_message_id="wamid.ordinary-details-second",
        ),
        now=base_time + timedelta(hours=1),
    )

    assert result.is_ambiguous_reply is False
    assert result.message.message_type == MessageType.TEXT
    assert result.message.text_content == "The streetlight is not working."
    assert result.complaint.last_activity_at == base_time + timedelta(hours=1)
    assert result.complaint.conversation_state == ConversationState.ASKING_FOR_MORE_INFO


@pytest.mark.parametrize(
    ("message_type", "expected_message_type"),
    [
        (MessageKind.TEXT, MessageType.TEXT),
        (MessageKind.IMAGE, MessageType.IMAGE),
        (MessageKind.AUDIO, MessageType.AUDIO),
        (MessageKind.LOCATION, MessageType.LOCATION),
    ],
)
def test_add_more_flow_still_accepts_supported_detail_types(
    db_session,
    monkeypatch,
    message_type,
    expected_message_type,
):
    base_time = datetime(2026, 1, 1, tzinfo=UTC)
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="Water is leaking on the main road.",
            whatsapp_message_id=f"wamid.add-more-first-{message_type.value}",
        ),
        now=base_time,
    )
    process_incoming_message(
        db=db_session,
        message=create_interactive_button_message(
            "complaint_add_more",
            f"wamid.add-more-button-{message_type.value}",
        ),
        now=base_time + timedelta(hours=1),
    )

    if message_type in {MessageKind.IMAGE, MessageKind.AUDIO}:

        async def download_media(media_id, *, complaint_id=None, expected_mime_type):
            return WhatsAppMediaDownload(
                storage_key=f"{'c' * 32}.media",
                media_id=media_id,
                mime_type=expected_mime_type,
                size_bytes=64,
                sha256="c" * 64,
            )

        monkeypatch.setattr(
            processing_service,
            "download_whatsapp_media",
            download_media,
        )

    details = {
        MessageKind.TEXT: {
            "text_content": "The leak is beside the park entrance.",
        },
        MessageKind.IMAGE: {
            "media_id": "add-more-image",
            "media_mime_type": "image/jpeg",
        },
        MessageKind.AUDIO: {
            "media_id": "add-more-audio",
            "media_mime_type": "audio/ogg",
        },
        MessageKind.LOCATION: {
            "latitude": Decimal("17.6599"),
            "longitude": Decimal("75.9064"),
        },
    }[message_type]
    result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type,
            whatsapp_message_id=f"wamid.add-more-detail-{message_type.value}",
            **details,
        ),
        now=base_time + timedelta(hours=2),
    )

    assert result.complaint.id == first_result.complaint.id
    assert result.complaint.conversation_state == ConversationState.ASKING_FOR_MORE_INFO
    assert result.message.message_type == expected_message_type
    assert result.complaint.last_activity_at == base_time + timedelta(hours=2)


def test_process_incoming_message_yes_asks_for_additional_info(
    db_session,
):
    first_message = create_incoming_message(
        message_type=MessageKind.TEXT,
        text_content="There is a water leak on my street",
        whatsapp_message_id="wamid.first-complaint",
    )

    first_result = process_incoming_message(
        db=db_session,
        message=first_message,
    )

    yes_message = create_incoming_message(
        message_type=MessageKind.TEXT,
        text_content="Yes",
        whatsapp_message_id="wamid.yes-reply",
    )

    yes_result = process_incoming_message(
        db=db_session,
        message=yes_message,
    )

    assert yes_result.is_duplicate is False
    assert yes_result.event == ConversationEvent.YES
    assert yes_result.submitted is False

    assert yes_result.user.id == first_result.user.id
    assert yes_result.complaint.id == first_result.complaint.id

    assert (
        yes_result.complaint.conversation_state
        == ConversationState.AWAITING_ADDITIONAL_INFO
    )

    assert yes_result.message.text_content == "Yes"


def test_process_incoming_message_saves_additional_information(
    db_session,
):
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="There is a water leak on my street",
            whatsapp_message_id="wamid.first",
        ),
    )

    yes_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="Yes",
            whatsapp_message_id="wamid.yes",
        ),
    )

    details_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="The leak is near the main road",
            whatsapp_message_id="wamid.details",
        ),
    )

    assert details_result.is_duplicate is False
    assert details_result.submitted is False
    assert details_result.needs_more_information is False
    assert details_result.event == ConversationEvent.MESSAGE_RECEIVED

    assert details_result.user.id == first_result.user.id
    assert details_result.complaint.id == first_result.complaint.id
    assert details_result.complaint.id == yes_result.complaint.id

    assert (
        details_result.complaint.conversation_state
        == ConversationState.ASKING_FOR_MORE_INFO
    )

    assert details_result.message.text_content == ("The leak is near the main road")


@pytest.mark.parametrize(
    ("message_type", "message_fields", "expected_message_type"),
    [
        (
            MessageKind.TEXT,
            {"text_content": "The leak is near the main road"},
            MessageType.TEXT,
        ),
        (
            MessageKind.IMAGE,
            {"media_id": "additional-image"},
            MessageType.IMAGE,
        ),
        (
            MessageKind.AUDIO,
            {"media_id": "additional-audio"},
            MessageType.AUDIO,
        ),
        (
            MessageKind.LOCATION,
            {
                "latitude": Decimal("17.6599"),
                "longitude": Decimal("75.9064"),
                "location_name": "Solapur",
                "location_address": "Solapur, Maharashtra",
            },
            MessageType.LOCATION,
        ),
    ],
)
def test_add_more_button_accepts_followup_details(
    db_session,
    monkeypatch,
    message_type,
    message_fields,
    expected_message_type,
):
    async def download_media(media_id, *, complaint_id=None, expected_mime_type):
        extension = ".jpg" if expected_mime_type == "image/jpeg" else ".ogg"
        return WhatsAppMediaDownload(
            storage_key=f"{'c' * 32}{extension}",
            media_id=media_id,
            mime_type=expected_mime_type or "audio/ogg",
            size_bytes=32,
            sha256="c" * 64,
        )

    monkeypatch.setattr(
        processing_service,
        "download_whatsapp_media",
        download_media,
    )

    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="There is a water leak on my street",
            whatsapp_message_id="wamid.button-first-details",
        ),
    )

    add_more_result = process_incoming_message(
        db=db_session,
        message=create_interactive_button_message(
            "complaint_add_more",
            "wamid.button-add-more",
        ),
    )

    assert add_more_result.event == ConversationEvent.YES
    assert add_more_result.stale_complaint_action is False
    assert add_more_result.complaint.id == first_result.complaint.id
    assert (
        add_more_result.complaint.conversation_state
        == ConversationState.AWAITING_ADDITIONAL_INFO
    )
    assert add_more_result.message.text_content is None
    assert add_more_result.message.message_type == MessageType.OTHER
    add_more_reply = get_whatsapp_reply(add_more_result)
    assert "Please send the additional information" in add_more_reply
    assert "location" in add_more_reply

    details_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type,
            whatsapp_message_id="wamid.button-additional-details",
            **message_fields,
        ),
    )

    assert details_result.event == ConversationEvent.MESSAGE_RECEIVED
    assert details_result.complaint.id == first_result.complaint.id
    assert details_result.message.message_type == expected_message_type
    assert (
        details_result.complaint.conversation_state
        == ConversationState.ASKING_FOR_MORE_INFO
    )
    if expected_message_type == MessageType.LOCATION:
        assert details_result.message.latitude == Decimal("17.6599")
        assert details_result.message.longitude == Decimal("75.9064")
        assert details_result.message.location_name == "Solapur"
        assert details_result.message.location_address == ("Solapur, Maharashtra")


def test_submit_button_submits_complaint_with_meaningful_details(
    db_session,
):
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="There is a water leak on my street",
            whatsapp_message_id="wamid.button-submit-details",
        ),
    )

    submit_result = process_incoming_message(
        db=db_session,
        message=create_interactive_button_message(
            "complaint_submit",
            "wamid.button-submit",
        ),
    )

    assert submit_result.event == ConversationEvent.NO
    assert submit_result.stale_complaint_action is False
    assert submit_result.submitted is True
    assert submit_result.complaint.id == first_result.complaint.id
    assert submit_result.complaint.status == ComplaintStatus.SUBMITTED
    assert submit_result.complaint.conversation_state == ConversationState.COMPLETED
    assert submit_result.message.text_content is None
    assert submit_result.message.message_type == MessageType.OTHER
    assert "registered successfully" in get_whatsapp_reply(submit_result)


def test_submit_button_without_meaningful_details_keeps_draft(
    db_session,
):
    empty_draft_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="No",
            whatsapp_message_id="wamid.button-empty-draft-no",
        ),
    )
    add_more_result = process_incoming_message(
        db=db_session,
        message=create_interactive_button_message(
            "complaint_add_more",
            "wamid.button-empty-add-more",
        ),
    )

    assert empty_draft_result.needs_more_information is True
    assert add_more_result.event == ConversationEvent.YES
    assert (
        add_more_result.complaint.conversation_state
        == ConversationState.AWAITING_ADDITIONAL_INFO
    )
    assert add_more_result.message.text_content is None

    result = process_incoming_message(
        db=db_session,
        message=create_interactive_button_message(
            "complaint_submit",
            "wamid.button-submit-empty",
        ),
    )

    assert result.event == ConversationEvent.NO
    assert result.submitted is False
    assert result.needs_more_information is True
    assert result.complaint.status == ComplaintStatus.DRAFT
    assert result.complaint.conversation_state == ConversationState.ASKING_FOR_MORE_INFO
    assert result.message.text_content is None
    assert result.message.message_type == MessageType.OTHER
    assert "more information" in get_whatsapp_reply(result)


@pytest.mark.parametrize(
    ("reply_id", "message_id"),
    [
        ("complaint_add_more", "wamid.stale-add-more"),
        ("complaint_submit", "wamid.stale-submit"),
    ],
)
def test_stale_complaint_action_without_active_draft(
    db_session,
    reply_id,
    message_id,
):
    result, event = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_interactive_button_message(reply_id, message_id),
    )

    assert event.status == InboundEventStatus.COMPLETED
    assert result.stale_complaint_action is True
    assert result.event is None
    assert result.complaint is None
    assert result.message is None
    assert result.submitted is False
    assert result.needs_more_information is False
    assert result.created_new_complaint is False
    assert (
        db_session.query(Complaint)
        .filter(Complaint.user_id == result.user.id)
        .count()
        == 0
    )
    assert (
        db_session.query(ComplaintMessage)
        .filter_by(whatsapp_message_id=message_id)
        .count()
        == 0
    )


def test_process_incoming_message_no_submits_complaint(
    db_session,
):
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="There is a water leak on my street",
            whatsapp_message_id="wamid.submission-details",
        ),
    )

    no_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="No",
            whatsapp_message_id="wamid.submission-no",
        ),
    )

    assert no_result.is_duplicate is False
    assert no_result.event == ConversationEvent.NO
    assert no_result.submitted is True
    assert no_result.needs_more_information is False

    assert no_result.user.id == first_result.user.id
    assert no_result.complaint.id == first_result.complaint.id

    assert no_result.complaint.status == ComplaintStatus.SUBMITTED
    assert no_result.complaint.conversation_state == ConversationState.COMPLETED

    assert no_result.complaint.complaint_number is not None


def test_process_incoming_message_no_without_meaningful_information(
    db_session,
):
    result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="No",
            whatsapp_message_id="wamid.empty-submission-no",
        ),
    )

    assert result.is_duplicate is False
    assert result.event == ConversationEvent.NO
    assert result.submitted is False
    assert result.needs_more_information is True

    assert result.complaint.status == ComplaintStatus.DRAFT
    assert result.complaint.conversation_state == ConversationState.ASKING_FOR_MORE_INFO
    assert result.complaint.complaint_number is None


def test_process_incoming_message_duplicate_webhook(
    db_session,
):
    message = create_incoming_message(
        message_type=MessageKind.TEXT,
        text_content="There is a water leak on my street",
        whatsapp_message_id="wamid.duplicate-webhook",
    )

    # First delivery: process and save the message.
    first_result = process_incoming_message(
        db=db_session,
        message=message,
    )

    # Second delivery: Meta retries the same webhook.
    duplicate_result = process_incoming_message(
        db=db_session,
        message=message,
    )

    assert first_result.is_duplicate is False

    assert duplicate_result.is_duplicate is True
    assert duplicate_result.user.id == first_result.user.id
    assert duplicate_result.complaint.id == first_result.complaint.id
    assert duplicate_result.message.id == first_result.message.id

    # The message must exist only once in the database.
    message_count = (
        db_session.query(ComplaintMessage)
        .filter(ComplaintMessage.whatsapp_message_id == "wamid.duplicate-webhook")
        .count()
    )

    assert message_count == 1


def test_duplicate_no_webhook_does_not_create_new_draft(
    db_session,
):
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="There is a water leak on my street",
            whatsapp_message_id="wamid.duplicate-no-details",
        ),
    )

    no_message = create_incoming_message(
        message_type=MessageKind.TEXT,
        text_content="No",
        whatsapp_message_id="wamid.duplicate-no-submit",
    )

    # First delivery of No: submit the complaint.
    no_result = process_incoming_message(
        db=db_session,
        message=no_message,
    )

    # Meta retries the exact same No message.
    duplicate_result = process_incoming_message(
        db=db_session,
        message=no_message,
    )

    assert no_result.submitted is True
    assert no_result.complaint.status == ComplaintStatus.SUBMITTED

    assert duplicate_result.is_duplicate is True
    assert duplicate_result.submitted is True
    assert duplicate_result.user.id == first_result.user.id
    assert duplicate_result.complaint.id == no_result.complaint.id
    assert duplicate_result.message.id == no_result.message.id

    # The retry must not create another complaint for this user.
    complaint_count = (
        db_session.query(Complaint)
        .filter(Complaint.user_id == first_result.user.id)
        .count()
    )

    assert complaint_count == 1


def test_duplicate_submit_button_webhook_does_not_resubmit(
    db_session,
):
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            MessageKind.TEXT,
            text_content="There is a water leak on my street",
            whatsapp_message_id="wamid.duplicate-button-details",
        ),
    )
    submit_message = create_interactive_button_message(
        "complaint_submit",
        "wamid.duplicate-button-submit",
    )

    submit_result = process_incoming_message(
        db=db_session,
        message=submit_message,
    )
    duplicate_result = process_incoming_message(
        db=db_session,
        message=submit_message,
    )

    assert submit_result.submitted is True
    assert duplicate_result.is_duplicate is True
    assert duplicate_result.submitted is True
    assert duplicate_result.complaint.id == first_result.complaint.id
    assert duplicate_result.message.id == submit_result.message.id

    complaint_count = (
        db_session.query(Complaint)
        .filter(Complaint.user_id == first_result.user.id)
        .count()
    )
    outbox_count = (
        db_session.query(OutboundWhatsAppMessage)
        .filter(OutboundWhatsAppMessage.inbound_message_id == submit_result.message.id)
        .count()
    )

    assert complaint_count == 1
    assert outbox_count == 1


def test_process_incoming_message_creates_pending_outbox_reply(
    db_session,
):
    message = create_incoming_message(
        message_type=MessageKind.TEXT,
        text_content="There is a water leak on my street",
        whatsapp_message_id="wamid.outbox-new-message",
    )

    result = process_incoming_message(
        db=db_session,
        message=message,
    )

    outbound_message = (
        db_session.query(OutboundWhatsAppMessage)
        .filter(OutboundWhatsAppMessage.inbound_message_id == result.message.id)
        .one()
    )

    expected_reply = get_whatsapp_reply(result)
    db_session.expire(outbound_message, ["interactive_buttons"])

    assert isinstance(expected_reply, InteractiveWhatsAppReply)
    assert outbound_message.inbound_message_id == result.message.id
    assert outbound_message.complaint_id == result.complaint.id
    assert outbound_message.recipient == message.whatsapp_number
    assert outbound_message.body == expected_reply.body
    assert outbound_message.interactive_buttons == list(expected_reply.buttons)
    assert outbound_message.status == OutboundMessageStatus.PENDING
    assert outbound_message.attempts == 0


def test_duplicate_incoming_message_does_not_create_duplicate_outbox(
    db_session,
):
    message = create_incoming_message(
        message_type=MessageKind.TEXT,
        text_content="There is a water leak on my street",
        whatsapp_message_id="wamid.outbox-duplicate",
    )

    first_result = process_incoming_message(
        db=db_session,
        message=message,
    )

    duplicate_result = process_incoming_message(
        db=db_session,
        message=message,
    )

    outbound_messages = (
        db_session.query(OutboundWhatsAppMessage)
        .filter(OutboundWhatsAppMessage.inbound_message_id == first_result.message.id)
        .all()
    )

    assert first_result.is_duplicate is False
    assert duplicate_result.is_duplicate is True
    assert duplicate_result.message.id == first_result.message.id

    # Only the original inbound message should have an outbox record.
    assert len(outbound_messages) == 1

    outbound_message = outbound_messages[0]

    assert outbound_message.status == OutboundMessageStatus.PENDING
    expected_reply = get_whatsapp_reply(first_result)
    assert isinstance(expected_reply, InteractiveWhatsAppReply)
    assert outbound_message.body == expected_reply.body
    assert outbound_message.interactive_buttons == list(expected_reply.buttons)


def test_greeting_on_active_draft_resume_old_complaint_asking_for_more_info(
    db_session,
):
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="There is a water leak on my street",
            whatsapp_message_id="wamid.resume-old-1",
        ),
    )

    greeting_result, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="Hi",
            whatsapp_message_id="wamid.resume-old-hi",
        ),
    )
    greeting_reply = get_whatsapp_reply(greeting_result)
    assert isinstance(greeting_reply, InteractiveWhatsAppReply)
    assert greeting_reply.body == (
        "You have an unfinished complaint. What would you like to do?"
    )
    assert greeting_reply.buttons == (
        {"id": "complaint_resume_old", "title": "Continue Previous"},
        {"id": "complaint_discard_old", "title": "Discard Previous"},
        {"id": "complaint_create_new", "title": "Register New"},
    )

    resume_result, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.INTERACTIVE,
            interactive_reply=InteractiveReply(
                reply_type=InteractiveReplyType.BUTTON,
                reply_id="complaint_resume_old",
                title="Yes",
            ),
            whatsapp_message_id="wamid.resume-old-yes",
        ),
    )

    assert resume_result.resumed_old_complaint is True
    assert resume_result.complaint.id == first_result.complaint.id
    assert (
        resume_result.complaint.conversation_state
        == ConversationState.ASKING_FOR_MORE_INFO
    )
    resume_reply = get_whatsapp_reply(resume_result)
    assert isinstance(resume_reply, InteractiveWhatsAppReply)
    assert resume_reply.body.startswith(
        "Would you like to add more details to your complaint?"
    )
    assert resume_reply.buttons == (
        {"id": "complaint_add_more", "title": "Yes, add details"},
        {"id": "complaint_submit", "title": "No, submit"},
    )


def test_greeting_on_active_draft_resume_old_complaint_awaiting_additional_info(
    db_session,
):
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="Broken streetlight",
            whatsapp_message_id="wamid.resume-add-1",
        ),
    )
    process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.INTERACTIVE,
            interactive_reply=InteractiveReply(
                reply_type=InteractiveReplyType.BUTTON,
                reply_id="complaint_add_more",
                title="Yes, add details",
            ),
            whatsapp_message_id="wamid.resume-add-more",
        ),
    )
    process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="Hi",
            whatsapp_message_id="wamid.resume-add-hi",
        ),
    )

    resume_result, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.INTERACTIVE,
            interactive_reply=InteractiveReply(
                reply_type=InteractiveReplyType.BUTTON,
                reply_id="complaint_resume_old",
                title="Yes",
            ),
            whatsapp_message_id="wamid.resume-add-yes",
        ),
    )

    assert resume_result.resumed_old_complaint is True
    assert resume_result.complaint.id == first_result.complaint.id
    assert (
        resume_result.complaint.conversation_state
        == ConversationState.AWAITING_ADDITIONAL_INFO
    )
    resume_reply = get_whatsapp_reply(resume_result)
    assert isinstance(resume_reply, str)
    assert "additional information" in resume_reply


def test_greeting_on_active_draft_create_new_complaint(db_session):
    first_result = process_incoming_message(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="There is a water leak on my street",
            whatsapp_message_id="wamid.create-new-1",
        ),
    )

    process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="Hi",
            whatsapp_message_id="wamid.create-new-hi",
        ),
    )

    new_result, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.INTERACTIVE,
            interactive_reply=InteractiveReply(
                reply_type=InteractiveReplyType.BUTTON,
                reply_id="complaint_create_new",
                title="No. Create new",
            ),
            whatsapp_message_id="wamid.create-new-no",
        ),
    )

    assert new_result.created_new_complaint is True
    assert new_result.complaint.id != first_result.complaint.id
    assert new_result.complaint.status == ComplaintStatus.DRAFT
    assert (
        new_result.complaint.conversation_state
        == ConversationState.AWAITING_COMPLAINT
    )
    db_session.refresh(first_result.complaint)
    assert first_result.complaint.status == ComplaintStatus.ABANDONED

    new_reply = get_whatsapp_reply(new_result)
    assert isinstance(new_reply, str)
    assert new_reply.startswith(
        "Hello! Please describe the issue you want to report."
    )


def test_duplicate_greeting_webhook_delivery_sends_one_greeting(db_session):
    msg = create_incoming_message(
        message_type=MessageKind.TEXT,
        text_content="Hi",
        whatsapp_message_id="wamid.dup-hi-1",
    )
    parsed_payload = ParsedWebhookPayload(messages=[msg])
    assert persist_webhook_events(db_session, parsed_payload) == 1
    assert persist_webhook_events(db_session, parsed_payload) == 0

    event = (
        db_session.query(InboundWhatsAppEvent)
        .filter_by(whatsapp_message_id=msg.whatsapp_message_id)
        .one()
    )
    first, event = _process_inbound_event_with_result(
        db=db_session,
        event=event,
    )

    assert first.is_duplicate is False
    assert first.greeting_suppressed is False
    assert get_whatsapp_reply(first) is not None
    assert event.status == InboundEventStatus.COMPLETED

    assert (
        db_session.query(InboundWhatsAppEvent)
        .filter_by(whatsapp_message_id=msg.whatsapp_message_id)
        .count()
        == 1
    )
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(inbound_event_id=event.id)
        .count()
        == 1
    )


def test_five_parallel_greetings_send_exactly_one_greeting(test_engine):
    import re
    from concurrent.futures import ThreadPoolExecutor
    from threading import Lock

    from sqlalchemy import event
    from sqlalchemy.orm import Session, with_loader_criteria

    phone = f"91{uuid.uuid4().int % 10_000_000_000:010d}"
    messages = [
        create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="Hi",
            whatsapp_number=phone,
            whatsapp_message_id=f"wamid.parallel-hi-{uuid.uuid4().hex}-{idx}",
        )
        for idx in range(5)
    ]
    queued_statuses = (
        InboundEventStatus.PENDING,
        InboundEventStatus.PROCESSING,
        InboundEventStatus.RETRY_SCHEDULED,
    )
    queue_state_columns = (
        InboundWhatsAppEvent.id,
        InboundWhatsAppEvent.status,
        InboundWhatsAppEvent.attempt_count,
        InboundWhatsAppEvent.claimed_by,
        InboundWhatsAppEvent.lease_expires_at,
        InboundWhatsAppEvent.available_at,
        InboundWhatsAppEvent.last_error,
        InboundWhatsAppEvent.updated_at,
        InboundWhatsAppEvent.processed_at,
        InboundWhatsAppEvent.event_payload,
    )

    def queue_state(session, event_ids=None):
        query = session.query(*queue_state_columns)
        if event_ids is None:
            query = query.filter(InboundWhatsAppEvent.status.in_(queued_statuses))
        else:
            query = query.filter(InboundWhatsAppEvent.id.in_(event_ids))
        return {row[0]: tuple(row[1:]) for row in query.all()}

    with Session(test_engine) as session:
        assert (
            session.query(User.id)
            .filter_by(whatsapp_number=f"+{phone}")
            .one_or_none()
            is None
        )
        unrelated_queue_state = queue_state(session)

        events = [_create_inbound_event(session, message) for message in messages]
        event_ids = [event.id for event in events]
        assert len(event_ids) == 5
        assert set(event_ids).isdisjoint(unrelated_queue_state)
        session.commit()

    event_scope = tuple(sorted(event_ids, key=str))
    scope_key = "complaint_processing_test_inbound_event_ids"
    results = []
    results_lock = Lock()
    scoped_sessions = []
    scoped_sessions_lock = Lock()
    inbound_sql = []
    inbound_sql_lock = Lock()
    created_user_id = None
    original_process = whatsapp_inbox_worker.process_incoming_message
    scoped_event_id_predicate = re.compile(
        r'(?P<alias>"?inbound_whatsapp_events(?:_\d+)?"?)\s*\.\s*'
        r'"?id"?\s+IN\s*\((?P<bindings>[^()]*)\)',
        re.IGNORECASE,
    )
    pyformat_bind = re.compile(r"%\((?P<name>[^)]+)\)s")
    single_event_id_predicate = re.compile(
        r'\bWHERE\b[\s\S]*?\b(?:inbound_whatsapp_events(?:_\d+)?)\s*\.\s*'
        r'"?id"?\s*=\s*%\((?P<name>[^)]+)\)s',
        re.IGNORECASE,
    )

    def scope_inbound_event_statements(execute_state):
        scoped_ids = execute_state.session.info.get(scope_key)
        if scoped_ids is None:
            return

        statement = execute_state.statement
        target_table = getattr(statement, "table", None)
        if (
            execute_state.is_update
            and getattr(target_table, "name", None)
            == InboundWhatsAppEvent.__tablename__
        ):
            execute_state.statement = statement.where(
                InboundWhatsAppEvent.id.in_(scoped_ids)
            )
            return

        if execute_state.is_select and any(
            mapper.class_ is InboundWhatsAppEvent
            for mapper in execute_state.all_mappers
        ):
            original_froms = tuple(
                str(from_clause)
                for from_clause in statement.get_final_froms()
            )
            scoped_statement = (
                statement.options(
                    with_loader_criteria(
                        InboundWhatsAppEvent,
                        InboundWhatsAppEvent.id.in_(scoped_ids),
                        include_aliases=True,
                    )
                )
                .where(InboundWhatsAppEvent.id.in_(scoped_ids))
            )
            scoped_froms = tuple(
                str(from_clause)
                for from_clause in scoped_statement.get_final_froms()
            )
            assert scoped_froms == original_froms
            execute_state.statement = scoped_statement

    def scoped_session():
        session = Session(test_engine, info={scope_key: event_scope})
        with scoped_sessions_lock:
            scoped_sessions.append(session)
        return session

    def capture_inbound_sql(
        connection,
        cursor,
        statement,
        parameters,
        context,
        executemany,
    ):
        if "inbound_whatsapp_events" in statement.casefold():
            compiled = context.compiled
            with inbound_sql_lock:
                inbound_sql.append(
                    {
                        "statement": statement,
                        "parameters": parameters,
                        "compiled_parameters": context.compiled_parameters,
                        "positiontup": (
                            None
                            if compiled is None
                            else compiled.positiontup
                        ),
                        "paramstyle": context.dialect.paramstyle,
                    }
                )

    def predicate_event_ids(statement_record, predicate):
        assert statement_record["paramstyle"] == "pyformat"
        assert statement_record["positiontup"] is None
        compiled_parameters = statement_record["compiled_parameters"]
        assert len(compiled_parameters) == 1
        compiled_values = compiled_parameters[0]
        driver_parameters = statement_record["parameters"]
        assert isinstance(driver_parameters, dict)

        predicate_bindings = predicate.groupdict()
        if "bindings" in predicate_bindings:
            binding_names = pyformat_bind.findall(
                predicate_bindings["bindings"]
            )
        else:
            binding_names = [predicate_bindings["name"]]
        assert binding_names
        assert all(name in compiled_values for name in binding_names)
        assert all(name in driver_parameters for name in binding_names)
        assert all(
            compiled_values[name] == driver_parameters[name]
            for name in binding_names
        )
        return [
            uuid.UUID(str(compiled_values[name]))
            for name in binding_names
        ]

    def assert_exact_event_scope(statement_record, predicates):
        assert predicates
        for predicate in predicates:
            scoped_values = predicate_event_ids(
                statement_record,
                predicate,
            )
            assert len(scoped_values) == len(event_scope)
            assert set(scoped_values) == set(event_scope)

    def single_event_id(statement_record):
        statement = statement_record["statement"]
        matches = list(single_event_id_predicate.finditer(statement))
        assert len(matches) == 1, statement
        bound_ids = predicate_event_ids(
            statement_record,
            matches[0],
        )
        assert len(bound_ids) == 1, statement
        return bound_ids[0]

    async def capture_result(**kwargs):
        result = await original_process(**kwargs)
        with results_lock:
            results.append(result)
        return result

    def _drain_inbox(worker_index: int):
        async def drain():
            deadline = asyncio.get_running_loop().time() + 10
            while True:
                with scoped_session() as session:
                    await process_one_inbound_event(
                        session,
                        worker_id=f"parallel-greeting-worker-{worker_index}",
                    )

                with scoped_session() as session:
                    pending_event = (
                        session.query(InboundWhatsAppEvent.id)
                        .filter(
                            InboundWhatsAppEvent.id.in_(event_ids),
                            InboundWhatsAppEvent.status.in_(queued_statuses),
                        )
                        .first()
                    )

                if pending_event is None:
                    return

                if asyncio.get_running_loop().time() >= deadline:
                    pytest.fail("The inbox workers did not finish all greeting events")
                await asyncio.sleep(0.01)

        asyncio.run(drain())

    try:
        event.listen(Session, "do_orm_execute", scope_inbound_event_statements)
        event.listen(test_engine, "before_cursor_execute", capture_inbound_sql)
        try:
            with (
                patch.object(
                    whatsapp_inbox_worker,
                    "process_incoming_message",
                    capture_result,
                ),
                patch.object(
                    whatsapp_inbox_worker,
                    "SessionLocal",
                    scoped_session,
                ),
                ThreadPoolExecutor(max_workers=5) as executor,
            ):
                list(executor.map(_drain_inbox, range(5)))
                result_user_ids = {result.user.id for result in results}
                if len(result_user_ids) == 1:
                    created_user_id = next(iter(result_user_ids))
        finally:
            event.remove(test_engine, "before_cursor_execute", capture_inbound_sql)
            event.remove(Session, "do_orm_execute", scope_inbound_event_statements)

        assert created_user_id is not None
        assert scoped_sessions
        assert all(
            session.info.get(scope_key) == event_scope
            for session in scoped_sessions
        )

        event_statements = [
            statement_record
            for statement_record in inbound_sql
            if "inbound_whatsapp_events"
            in statement_record["statement"].casefold()
        ]
        assert event_statements
        for statement_record in event_statements:
            statement = statement_record["statement"]
            lowered_statement = statement.casefold()
            if lowered_statement.lstrip().startswith("update"):
                predicates = list(
                    scoped_event_id_predicate.finditer(statement)
                )
                if predicates:
                    assert_exact_event_scope(statement_record, predicates)
                else:
                    assert single_event_id(statement_record) in event_scope
            else:
                predicates = list(
                    scoped_event_id_predicate.finditer(statement)
                )
                assert predicates, statement
                assert_exact_event_scope(statement_record, predicates)

        recovery_updates = [
            statement_record
            for statement_record in event_statements
            if statement_record["statement"].casefold().lstrip().startswith(
                "update"
            )
            and "attempt_count >="
            in statement_record["statement"].casefold()
            and "lease_expires_at <="
            in statement_record["statement"].casefold()
        ]
        assert recovery_updates
        for statement_record in recovery_updates:
            statement = statement_record["statement"]
            predicates = list(
                scoped_event_id_predicate.finditer(statement)
            )
            assert [predicate.group("alias").strip('"') for predicate in predicates] == [
                "inbound_whatsapp_events"
            ], statement
            assert_exact_event_scope(statement_record, predicates)

        candidate_selects = [
            statement_record
            for statement_record in event_statements
            if "for update"
            in statement_record["statement"].casefold()
            and "skip locked"
            in statement_record["statement"].casefold()
        ]
        assert candidate_selects
        for statement_record in candidate_selects:
            statement = statement_record["statement"]
            predicates = list(
                scoped_event_id_predicate.finditer(statement)
            )
            aliases = [
                predicate.group("alias").strip('"')
                for predicate in predicates
            ]
            assert aliases.count("inbound_whatsapp_events") >= 1, statement
            assert len(predicates) >= 3, statement
            assert any(
                table_alias != "inbound_whatsapp_events"
                for table_alias in aliases
            ), statement
            assert_exact_event_scope(statement_record, predicates)

        heartbeat_updates = [
            statement_record
            for statement_record in event_statements
            if statement_record["statement"].casefold().lstrip().startswith(
                "update"
            )
            and re.search(
                r"\bSET\s+lease_expires_at\s*=",
                statement_record["statement"],
                re.IGNORECASE,
            )
            and "claimed_by" in statement_record["statement"].casefold()
        ]
        for statement_record in heartbeat_updates:
            assert single_event_id(statement_record) in event_scope
            predicates = list(
                scoped_event_id_predicate.finditer(
                    statement_record["statement"]
                )
            )
            assert_exact_event_scope(statement_record, predicates)

        with Session(test_engine) as session:
            completed_count = (
                session.query(InboundWhatsAppEvent)
                .filter(
                    InboundWhatsAppEvent.id.in_(event_ids),
                    InboundWhatsAppEvent.status == InboundEventStatus.COMPLETED,
                )
                .count()
            )
            outbox_count = (
                session.query(OutboundWhatsAppMessage)
                .filter(
                    OutboundWhatsAppMessage.inbound_event_id.in_(event_ids)
                )
                .count()
            )
            unchanged_unrelated_queue_state = queue_state(
                session,
                unrelated_queue_state,
            )

        assert unchanged_unrelated_queue_state == unrelated_queue_state
        assert completed_count == len(messages)
        assert len(results) == len(messages)
        assert all(result.is_greeting for result in results)
        assert sum(result.greeting_suppressed for result in results) == 4
        assert sum(not result.greeting_suppressed for result in results) == 1
        assert outbox_count == 1
    finally:
        if created_user_id is None:
            result_user_ids = {result.user.id for result in results}
            if len(result_user_ids) == 1:
                created_user_id = next(iter(result_user_ids))
        with Session(test_engine) as cleanup_session:
            cleanup_session.query(OutboundWhatsAppMessage).filter(
                OutboundWhatsAppMessage.inbound_event_id.in_(event_ids)
            ).delete(synchronize_session=False)
            cleanup_session.query(InboundWhatsAppEvent).filter(
                InboundWhatsAppEvent.id.in_(event_ids)
            ).delete(synchronize_session=False)
            if created_user_id is not None:
                cleanup_session.query(User).filter(
                    User.id == created_user_id
                ).delete(synchronize_session=False)
            cleanup_session.commit()


def test_greeting_after_cooldown_expires_sends_again(db_session):
    t0 = datetime(2026, 2, 2, 10, 0, 0, tzinfo=UTC)
    first, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="Hi",
            whatsapp_message_id="wamid.cooldown-1",
        ),
        now=t0,
    )
    assert first.greeting_suppressed is False
    assert get_whatsapp_reply(first) is not None

    within_cooldown, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="Hi",
            whatsapp_message_id="wamid.cooldown-2",
        ),
        now=t0 + timedelta(seconds=30),
    )
    assert within_cooldown.greeting_suppressed is True
    assert get_whatsapp_reply(within_cooldown) is None

    after_cooldown, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="Hi",
            whatsapp_message_id="wamid.cooldown-3",
        ),
        now=t0 + timedelta(seconds=61),
    )
    assert after_cooldown.greeting_suppressed is False
    assert get_whatsapp_reply(after_cooldown) is not None


def test_failed_send_resets_greeting_claim(db_session):
    from app.services.complaint_processing_service import reset_greeting_claim

    t0 = datetime(2026, 2, 3, 10, 0, 0, tzinfo=UTC)
    phone = "919876543210"
    first, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="Hi",
            whatsapp_number=phone,
            whatsapp_message_id="wamid.reset-claim-1",
        ),
        now=t0,
    )
    assert first.greeting_suppressed is False

    # Simulate send failure -> reset claim
    reset_greeting_claim(db_session, first.user.whatsapp_number)
    db_session.flush()

    retry, _ = process_incoming_message_with_inbox_event(
        db=db_session,
        message=create_incoming_message(
            message_type=MessageKind.TEXT,
            text_content="Hi",
            whatsapp_number=phone,
            whatsapp_message_id="wamid.reset-claim-2",
        ),
        now=t0 + timedelta(seconds=5),
    )
    assert retry.greeting_suppressed is False
    assert get_whatsapp_reply(retry) is not None
