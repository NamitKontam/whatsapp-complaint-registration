import uuid

from sqlalchemy.orm import Session

from app.models.complaint import Complaint, ComplaintStatus
from app.models.complaint_status_history import ComplaintStatusHistory
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundWhatsAppMessage,
)
from app.services.user_service import normalize_whatsapp_number


class UnusableWhatsAppRecipientError(ValueError):
    """Raised when a complaint owner has no valid WhatsApp recipient."""


def enqueue_complaint_status_notification(
    db: Session,
    complaint: Complaint,
    history: ComplaintStatusHistory,
) -> None:
    """Queue a status notification in the caller's transaction."""
    owner = complaint.user
    stored_number = owner.whatsapp_number if owner is not None else None
    if not isinstance(stored_number, str) or not stored_number.strip():
        raise UnusableWhatsAppRecipientError(
            "Complaint owner has no usable WhatsApp recipient"
        )

    try:
        normalized_number = normalize_whatsapp_number(stored_number)
    except ValueError as exc:
        raise UnusableWhatsAppRecipientError(
            "Complaint owner has no usable WhatsApp recipient"
        ) from exc

    # Match the digit-only value forwarded from Meta inbound webhooks.
    recipient = normalized_number.removeprefix("+")
    complaint_reference = complaint.complaint_number or str(complaint.id)
    body = (
        f"Complaint {complaint_reference} status updated to "
        f"{ComplaintStatus(history.new_status).display_name}."
    )

    if history.id is None:
        history.id = uuid.uuid4()

    outbound_message = OutboundWhatsAppMessage(
        inbound_message_id=None,
        unsupported_inbound_message_id=None,
        inbound_event_id=None,
        complaint_status_history_id=history.id,
        complaint_id=complaint.id,
        recipient=recipient,
        body=body,
        status=OutboundMessageStatus.PENDING,
    )
    db.add(outbound_message)
