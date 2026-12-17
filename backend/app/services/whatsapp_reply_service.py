from dataclasses import dataclass
from typing import TypedDict

from app.core.config import get_settings
from app.models.complaint import ConversationState
from app.models.complaint_message import MessageType
from app.services.complaint_processing_service import (
    ComplaintProcessingResult,
)
from app.services.conversation_service import ConversationEvent
from app.services.whatsapp_media_service import get_media_upload_guidance


class ReplyButton(TypedDict):
    id: str
    title: str


class ComplaintListRow(TypedDict):
    id: str
    title: str
    description: str


@dataclass(frozen=True)
class InteractiveWhatsAppReply:
    body: str
    buttons: tuple[ReplyButton, ...]


@dataclass(frozen=True)
class InteractiveWhatsAppListReply:
    body: str
    rows: tuple[ComplaintListRow, ...]
    header_title: str = "Recent complaints"
    button_title: str = "View complaints"
    section_title: str = "Latest complaints"


def _limited_text(value: str, max_length: int) -> str:
    normalized = " ".join(value.split())
    if len(normalized) <= max_length:
        return normalized
    return f"{normalized[: max_length - 1].rstrip()}…"


def _complaint_list_row(complaint) -> ComplaintListRow:
    complaint_number = complaint.complaint_number or "Complaint"
    title = _limited_text(complaint_number, 24)
    description = complaint.description or "No description provided"

    if title != complaint_number:
        description = f"Full number: {complaint_number}. {description}"

    date_suffix = f" · {complaint.created_at:%d %b %Y}"
    description_budget = 72 - len(date_suffix)
    description = _limited_text(description, description_budget)
    return {
        "id": str(complaint.complaint_id),
        "title": title,
        "description": f"{description}{date_suffix}",
    }


def _complaint_status_reply(complaint) -> str:
    complaint_number = complaint.complaint_number or "your complaint"
    description = _limited_text(complaint.description, 300)
    return (
        f"Complaint {complaint_number}\n"
        f"Status: {complaint.status.display_name}\n"
        f"Details: {description}\n"
        f"Submitted: {complaint.created_at:%d %b %Y}"
    )


def _with_media_guidance(message: str) -> str:
    guidance = get_media_upload_guidance(get_settings())
    return (
        f"{message}\n\n"
        "📎 You can provide text 💬, a photo/image 📸, an audio/voice message 🎙️, "
        "or a location 📍.\n"
        f"ℹ️ {guidance.format_message()}"
    )


def _current_message_has_meaningful_details(
    result: ComplaintProcessingResult,
) -> bool:
    if result.event != ConversationEvent.MESSAGE_RECEIVED:
        return False

    if result.is_greeting:
        return False

    message = result.message
    if message is None:
        return False

    if message.message_type == MessageType.TEXT:
        return bool(message.text_content and message.text_content.strip())

    if message.message_type in {MessageType.IMAGE, MessageType.AUDIO}:
        return message.media_id is not None

    if message.message_type == MessageType.LOCATION:
        return message.latitude is not None and message.longitude is not None

    return False


def _get_welcome_menu(
    *,
    has_submitted_complaints: bool,
) -> InteractiveWhatsAppReply:
    buttons: tuple[ReplyButton, ...] = (
        {
            "id": "menu_register_complaint",
            "title": "Register a Complaint",
        },
    )

    if has_submitted_complaints:
        buttons += (
            {
                "id": "menu_view_status",
                "title": "View Status",
            },
        )

    return InteractiveWhatsAppReply(
        body=(
            "👋 Welcome! How can I help you today?"
            if has_submitted_complaints
            else "👋 Hello! Welcome. How can I help you today?"
        ),
        buttons=buttons,
    )


def _get_existing_draft_menu() -> InteractiveWhatsAppReply:
    return InteractiveWhatsAppReply(
        body="You have an unfinished complaint. What would you like to do?",
        buttons=(
            {
                "id": "complaint_resume_old",
                "title": "Continue Previous",
            },
            {
                "id": "complaint_discard_old",
                "title": "Discard Previous",
            },
            {
                "id": "complaint_create_new",
                "title": "Register New",
            },
        ),
    )


def get_whatsapp_reply(
    result: ComplaintProcessingResult,
) -> str | InteractiveWhatsAppReply | InteractiveWhatsAppListReply | None:
    """Choose the appropriate WhatsApp reply for a processed message."""

    if result.is_duplicate or result.greeting_suppressed:
        return None

    if result.stale_complaint_action:
        return (
            "Your previous complaint is no longer active. "
            "Select Register a Complaint to start a new complaint."
        )

    if result.is_unsupported:
        return _with_media_guidance(
            "⚠️ I can't process that message type. Please send text, a photo/image, "
            "an audio/voice message, or a location."
        )

    if result.is_ambiguous_reply:
        return InteractiveWhatsAppReply(
            body=_with_media_guidance(
                "🤔 Would you like to add more details, or submit your complaint? "
                "Please choose one."
            ),
            buttons=(
                {
                    "id": "complaint_add_more",
                    "title": "Yes, add details",
                },
                {
                    "id": "complaint_submit",
                    "title": "No, submit",
                },
            ),
        )

    if result.submitted:
        if result.complaint is None:
            raise RuntimeError("Submitted result has no complaint")
        complaint_number = result.complaint.complaint_number

        return (
            "🎉 Your complaint has been registered successfully! ✅\n"
            f"Your complaint number is {complaint_number}. We are working on it! 📋"
        )

    if result.needs_more_information:
        return _with_media_guidance(
            "🔍 We need more information to register your complaint. "
            "Please describe the issue in detail so we can help. ✍️"
        )

    if result.created_new_complaint:
        return _with_media_guidance(
            "Hello! Please describe the issue you want to report. 👋"
        )
    if result.discarded_old_complaint:
        return _get_welcome_menu(
            has_submitted_complaints=result.has_submitted_complaints,
        )
    if result.status_selection:
        if result.selected_status_complaint is None:
            return (
                "I couldn't find that complaint. Please choose a complaint "
                "from the latest complaints list."
            )
        return _complaint_status_reply(result.selected_status_complaint)
    if result.requested_status_view:
        if not result.complaint_statuses:
            return (
                "You don't have any submitted complaints at the moment. "
                "Select Register a Complaint if you want to report an issue."
            )

        return InteractiveWhatsAppListReply(
            body="Select a complaint to view its current status and details.",
            rows=tuple(
                _complaint_list_row(complaint)
                for complaint in result.complaint_statuses[:5]
            ),
        )

    if result.resumed_old_complaint:
        if result.complaint is None:
            return _get_welcome_menu(
                has_submitted_complaints=result.has_submitted_complaints,
            )
        if (
            result.complaint.conversation_state
            == ConversationState.ASKING_FOR_MORE_INFO
        ):
            return InteractiveWhatsAppReply(
                body=_with_media_guidance(
                    "Would you like to add more details to your complaint? 🤔"
                ),
                buttons=(
                    {
                        "id": "complaint_add_more",
                        "title": "Yes, add details",
                    },
                    {
                        "id": "complaint_submit",
                        "title": "No, submit",
                    },
                ),
            )
        if (
            result.complaint.conversation_state
            == ConversationState.AWAITING_ADDITIONAL_INFO
        ):
            return _with_media_guidance(
                "👍 Please send the additional information about your complaint. 📄"
            )
        return _with_media_guidance(
            "Hello! Please describe the issue you want to report. 👋"
        )

    if result.is_greeting:
        if result.has_meaningful_active_draft:
            return _get_existing_draft_menu()

        return _get_welcome_menu(
            has_submitted_complaints=result.has_submitted_complaints,
        )

    if result.event == ConversationEvent.YES:
        return _with_media_guidance(
            "👍 Please send the additional information about your complaint. 📄"
        )

    if result.event == ConversationEvent.NO:
        return _with_media_guidance(
            "ℹ️ Your complaint could not be registered yet. "
            "Please provide more details about the issue so we can help. ✍️"
        )

    if _current_message_has_meaningful_details(result):
        return InteractiveWhatsAppReply(
            body=_with_media_guidance(
                "Would you like to add more details to your complaint? 🤔"
            ),
            buttons=(
                {
                    "id": "complaint_add_more",
                    "title": "Yes, add details",
                },
                {
                    "id": "complaint_submit",
                    "title": "No, submit",
                },
            ),
        )

    return _with_media_guidance(
        "🙏 Thank you for your message! "
        "Please continue sharing the details of your complaint. 💬"
    )
