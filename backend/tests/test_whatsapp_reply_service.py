from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.models.complaint import ComplaintStatus
from app.models.complaint_message import MessageType
from app.services import whatsapp_reply_service as reply_service
from app.services.complaint_processing_service import (
    ComplaintProcessingResult,
    ComplaintStatusSummary,
)
from app.services.conversation_service import ConversationEvent
from app.services.whatsapp_media_service import MediaUploadGuidance
from app.services.whatsapp_reply_service import (
    InteractiveWhatsAppListReply,
    InteractiveWhatsAppReply,
    get_whatsapp_reply,
)


def make_result(
    *,
    event: ConversationEvent | None = None,
    is_duplicate: bool = False,
    submitted: bool = False,
    needs_more_information: bool = False,
    is_unsupported: bool = False,
    is_ambiguous_reply: bool = False,
    stale_complaint_action: bool = False,
    complaint_number: str | None = "CMP-0001",
    message=None,
    requested_status_view: bool = False,
    complaint_statuses: tuple[ComplaintStatusSummary, ...] = (),
    status_selection: bool = False,
    selected_status_complaint: ComplaintStatusSummary | None = None,
) -> ComplaintProcessingResult:
    """Build a lightweight processing result for reply tests."""

    return ComplaintProcessingResult(
        user=Mock(),
        complaint=(
            None
            if stale_complaint_action
            else SimpleNamespace(complaint_number=complaint_number)
        ),
        message=(
            None
            if stale_complaint_action
            else message or Mock()
        ),
        event=event,
        is_duplicate=is_duplicate,
        submitted=submitted,
        needs_more_information=needs_more_information,
        is_unsupported=is_unsupported,
        is_ambiguous_reply=is_ambiguous_reply,
        stale_complaint_action=stale_complaint_action,
        requested_status_view=requested_status_view,
        complaint_statuses=complaint_statuses,
        status_selection=status_selection,
        selected_status_complaint=selected_status_complaint,
    )


def test_duplicate_message_returns_no_reply():
    result = make_result(is_duplicate=True)

    assert get_whatsapp_reply(result) is None


def test_submitted_complaint_returns_confirmation():
    result = make_result(submitted=True)

    reply = get_whatsapp_reply(result)

    assert "registered successfully" in reply
    assert "CMP-0001" in reply


def test_missing_information_returns_request_for_details():
    result = make_result(needs_more_information=True)

    reply = get_whatsapp_reply(result)

    assert "more information" in reply
    assert "describe the issue" in reply


def test_yes_reply_requests_additional_information():
    result = make_result(event=ConversationEvent.YES)

    reply = get_whatsapp_reply(result)

    assert "additional information" in reply


def test_meaningful_message_returns_add_more_interactive_reply():
    result = make_result(
        event=ConversationEvent.MESSAGE_RECEIVED,
        message=SimpleNamespace(
            message_type=MessageType.TEXT,
            text_content="Water is leaking on the main road.",
        ),
    )

    reply = get_whatsapp_reply(result)

    assert isinstance(reply, InteractiveWhatsAppReply)
    assert reply.body.startswith(
        "Would you like to add more details to your complaint?"
    )
    assert "photo/image" in reply.body
    assert "audio/voice message" in reply.body
    assert "location" in reply.body
    assert reply.buttons == (
        {"id": "complaint_add_more", "title": "Yes, add details"},
        {"id": "complaint_submit", "title": "No, submit"},
    )


def test_reply_guidance_uses_configured_media_types_and_size(monkeypatch):
    guidance = MediaUploadGuidance(
        image_types=("configured image",),
        audio_types=("configured audio",),
        max_size_bytes=3_000_000,
    )
    monkeypatch.setattr(
        reply_service,
        "get_media_upload_guidance",
        lambda settings: guidance,
    )
    result = make_result(
        event=ConversationEvent.MESSAGE_RECEIVED,
        message=SimpleNamespace(
            message_type=MessageType.TEXT,
            text_content="Water is leaking on the main road.",
        ),
    )

    reply = get_whatsapp_reply(result)

    assert isinstance(reply, InteractiveWhatsAppReply)
    assert "configured image" in reply.body
    assert "configured audio" in reply.body
    assert "3 MB per file" in reply.body


def test_no_reply_requests_complaint_details():
    result = make_result(event=ConversationEvent.NO)

    reply = get_whatsapp_reply(result)

    assert "provide more details" in reply


@pytest.mark.parametrize(
    "event",
    [ConversationEvent.YES, ConversationEvent.NO],
)
def test_stale_complaint_action_explains_how_to_start_new_complaint(event):
    result = make_result(
        event=event,
        stale_complaint_action=True,
    )

    reply = get_whatsapp_reply(result)

    assert isinstance(reply, str)
    assert "previous complaint is no longer active" in reply.lower()
    assert "Register a Complaint" in reply
    assert not isinstance(reply, InteractiveWhatsAppReply)
    assert "complaint_add_more" not in reply
    assert "complaint_submit" not in reply


def test_ordinary_message_returns_acknowledgement():
    result = make_result(event=ConversationEvent.MESSAGE_RECEIVED)

    reply = get_whatsapp_reply(result)

    assert "Thank you for your message" in reply
    assert "complaint" in reply


@pytest.mark.parametrize(
    ("status", "display_name"),
    [
        (ComplaintStatus.SUBMITTED, "Submitted"),
        (ComplaintStatus.UNDER_REVIEW, "Under Review"),
        (ComplaintStatus.RESOLVED, "Resolved"),
        (ComplaintStatus.REJECTED, "Rejected"),
    ],
)
def test_status_view_returns_complaint_list_rows(status, display_name):
    complaint_id = uuid4()
    result = make_result(
        requested_status_view=True,
        complaint_statuses=(
            ComplaintStatusSummary(
                complaint_id=complaint_id,
                complaint_number="CMP-0001",
                status=status,
                created_at=datetime(2026, 12, 17, tzinfo=UTC),
                description="Water leak near the main road",
            ),
        ),
    )

    reply = get_whatsapp_reply(result)

    assert isinstance(reply, InteractiveWhatsAppListReply)
    assert reply.rows == (
        {
            "id": str(complaint_id),
            "title": "CMP-0001",
            "description": "Water leak near the main road · 17 Dec 2026",
        },
    )
    assert reply.header_title == "Recent complaints"
    assert reply.button_title == "View complaints"
    assert reply.section_title == "Latest complaints"
    assert display_name not in reply.body


def test_empty_status_view_has_safe_fallback():
    reply = get_whatsapp_reply(make_result(requested_status_view=True))

    assert isinstance(reply, str)
    assert "don't have any submitted complaints" in reply


def test_status_list_enforces_meta_title_and_description_limits():
    complaint_id = uuid4()
    result = make_result(
        requested_status_view=True,
        complaint_statuses=(
            ComplaintStatusSummary(
                complaint_id=complaint_id,
                complaint_number="CMP-" + "9" * 30,
                status=ComplaintStatus.SUBMITTED,
                created_at=datetime(2026, 12, 17, tzinfo=UTC),
                description="Water issue " * 20,
            ),
        ),
    )

    reply = get_whatsapp_reply(result)

    assert isinstance(reply, InteractiveWhatsAppListReply)
    assert len(reply.rows[0]["title"]) <= 24
    assert len(reply.rows[0]["description"]) <= 72
    assert "Full number: CMP-" in reply.rows[0]["description"]


def test_selected_status_reply_uses_human_readable_status_and_no_internal_id():
    complaint_id = uuid4()
    result = make_result(
        status_selection=True,
        selected_status_complaint=ComplaintStatusSummary(
            complaint_id=complaint_id,
            complaint_number="CMP-0001",
            status=ComplaintStatus.UNDER_REVIEW,
            created_at=datetime(2026, 12, 17, tzinfo=UTC),
            description="Road damage reported",
        ),
    )

    reply = get_whatsapp_reply(result)

    assert "Status: Under Review" in reply
    assert "Details: Road damage reported" in reply
    assert "CMP-0001" in reply
    assert str(complaint_id) not in reply


def test_invalid_status_selection_returns_generic_response():
    reply = get_whatsapp_reply(make_result(status_selection=True))

    assert isinstance(reply, str)
    assert "couldn't find that complaint" in reply


def test_unsupported_message_explains_supported_inputs():
    result = make_result(is_unsupported=True)

    reply = get_whatsapp_reply(result)

    assert isinstance(reply, str)
    assert "can't process that message type" in reply
    assert "text" in reply
    assert "photo/image" in reply
    assert "audio/voice" in reply
    assert "location" in reply


def test_ambiguous_reply_asks_user_to_choose_existing_buttons():
    result = make_result(is_ambiguous_reply=True)

    reply = get_whatsapp_reply(result)

    assert isinstance(reply, InteractiveWhatsAppReply)
    assert "add more details" in reply.body
    assert "submit your complaint" in reply.body
    assert reply.buttons == (
        {"id": "complaint_add_more", "title": "Yes, add details"},
        {"id": "complaint_submit", "title": "No, submit"},
    )
