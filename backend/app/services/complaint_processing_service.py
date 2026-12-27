import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.complaint import Complaint, ComplaintStatus, ConversationState
from app.models.complaint_message import ComplaintMessage, MessageType
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundWhatsAppMessage,
)
from app.models.unsupported_whatsapp_message import UnsupportedWhatsAppMessage
from app.models.user import User
from app.schemas.whatsapp_message import (
    IncomingWhatsAppMessage,
    InteractiveReplyType,
    MessageKind,
)
from app.services.complaint_message_service import save_complaint_message
from app.services.complaint_service import (
    get_active_complaint,
    get_or_create_active_complaint,
    has_meaningful_complaint_message,
    submit_complaint,
)
from app.services.conversation_service import (
    ConversationEvent,
    classify_interactive_reply,
    classify_reply,
    get_next_conversation_state,
    is_ambiguous_short_reply,
    is_greeting_reply,
)
from app.services.user_service import get_or_create_user
from app.services.whatsapp_inbox_service import lock_inbound_event_claim
from app.services.whatsapp_media_service import (
    WhatsAppMediaDownload,
    WhatsAppMediaDownloadError,
    download_whatsapp_media,
    remove_stored_whatsapp_media,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ComplaintStatusSummary:
    complaint_id: uuid.UUID
    complaint_number: str | None
    status: ComplaintStatus
    created_at: datetime
    description: str


@dataclass(frozen=True)
class ComplaintProcessingResult:
    user: User
    complaint: Complaint | None
    message: ComplaintMessage | None
    event: ConversationEvent | None
    is_duplicate: bool
    submitted: bool
    needs_more_information: bool
    is_greeting: bool = False
    greeting_suppressed: bool = False
    is_unsupported: bool = False
    is_ambiguous_reply: bool = False
    resumed_old_complaint: bool = False
    created_new_complaint: bool = False
    discarded_old_complaint: bool = False
    stale_complaint_action: bool = False
    unsupported_inbound_message_id: uuid.UUID | None = None
    has_submitted_complaints: bool = False
    has_meaningful_active_draft: bool = False
    requested_status_view: bool = False
    complaint_statuses: tuple[ComplaintStatusSummary, ...] = ()
    status_selection: bool = False
    selected_status_complaint: ComplaintStatusSummary | None = None


VISIBLE_COMPLAINT_STATUSES = (
    ComplaintStatus.SUBMITTED,
    ComplaintStatus.UNDER_REVIEW,
    ComplaintStatus.RESOLVED,
    ComplaintStatus.REJECTED,
)

STALE_COMPLAINT_ACTION_IDS = frozenset(
    {
        "complaint_add_more",
        "complaint_submit",
    }
)

MENU_ACTION_IDS = {
    "menu_register_complaint",
    "menu_view_status",
    "complaint_resume_old",
    "complaint_discard_old",
    "complaint_create_new",
}


def _is_menu_action(message: IncomingWhatsAppMessage) -> bool:
    return (
        message.message_type == MessageKind.INTERACTIVE
        and message.interactive_reply is not None
        and message.interactive_reply.reply_id in MENU_ACTION_IDS
    )

def _get_user_complaint_statuses(
    db: Session,
    *,
    user_id: uuid.UUID,
) -> list[ComplaintStatusSummary]:
    """Get the latest visible complaints belonging to a user."""

    complaints = db.scalars(
        select(Complaint)
        .where(
            Complaint.user_id == user_id,
            Complaint.status.in_(VISIBLE_COMPLAINT_STATUSES),
        )
        .order_by(Complaint.created_at.desc())
        .limit(5)
    ).all()

    return get_complaint_status_summaries(db, complaints)


def _get_user_complaint_status_summary(
    db: Session,
    complaint: Complaint,
) -> ComplaintStatusSummary:
    return get_complaint_status_summaries(db, [complaint])[0]


def get_complaint_status_summaries(
    db: Session,
    complaints: list[Complaint],
) -> list[ComplaintStatusSummary]:
    if not complaints:
        return []

    descriptions: dict[uuid.UUID, str] = {}
    media_fallbacks: dict[uuid.UUID, str] = {}
    complaint_ids = [complaint.id for complaint in complaints]
    messages = db.scalars(
        select(ComplaintMessage)
        .where(
            ComplaintMessage.complaint_id.in_(complaint_ids),
            ComplaintMessage.message_type.in_(
                (
                    MessageType.TEXT,
                    MessageType.IMAGE,
                    MessageType.AUDIO,
                    MessageType.LOCATION,
                )
            ),
        )
        .order_by(
            ComplaintMessage.created_at.asc(),
            ComplaintMessage.id.asc(),
        )
    ).all()

    for message in messages:
        complaint_id = message.complaint_id
        if complaint_id in descriptions:
            continue

        candidates = (
            message.text_content,
            message.caption,
            message.location_name,
            message.location_address,
        )
        description = next(
            (
                " ".join(candidate.split())
                for candidate in candidates
                if isinstance(candidate, str) and candidate.strip()
            ),
            None,
        )
        if description:
            descriptions[complaint_id] = description
        elif complaint_id not in media_fallbacks:
            if message.message_type == MessageType.IMAGE:
                media_fallbacks[complaint_id] = "Photo complaint"
            elif message.message_type == MessageType.AUDIO:
                media_fallbacks[complaint_id] = "Audio complaint"
            elif message.message_type == MessageType.LOCATION:
                media_fallbacks[complaint_id] = "Location complaint"

    return [
        ComplaintStatusSummary(
            complaint_id=complaint.id,
            complaint_number=complaint.complaint_number,
            status=complaint.status,
            created_at=complaint.created_at,
            description=(
                descriptions.get(complaint.id)
                or media_fallbacks.get(complaint.id)
                or "No description provided"
            ),
        )
        for complaint in complaints
    ]

def _map_message_type(message_type: MessageKind) -> MessageType:
    mapping = {
        MessageKind.TEXT: MessageType.TEXT,
        MessageKind.IMAGE: MessageType.IMAGE,
        MessageKind.AUDIO: MessageType.AUDIO,
        MessageKind.LOCATION: MessageType.LOCATION,
        MessageKind.INTERACTIVE: MessageType.OTHER,
        MessageKind.UNSUPPORTED: MessageType.OTHER,
    }
    return mapping[message_type]


def _claim_greeting_cooldown(
    db: Session,
    user_id: uuid.UUID,
    now: datetime,
) -> bool:
    """Atomically claim the right to send a greeting if cooldown has elapsed."""
    cooldown_seconds = get_settings().whatsapp_greeting_cooldown_seconds
    cooldown_cutoff = now - timedelta(seconds=cooldown_seconds)
    claimed_id = db.scalar(
        update(User)
        .where(
            User.id == user_id,
            or_(
                User.last_greeted_at.is_(None),
                User.last_greeted_at < cooldown_cutoff,
            ),
        )
        .values(
            last_greeted_at=now,
            session_state="GREETED",
            updated_at=now,
        )
        .returning(User.id)
    )
    return claimed_id is not None


def reset_greeting_claim(
    db: Session,
    whatsapp_number: str,
) -> None:
    """Reset last_greeted_at to NULL if sending the greeting failed."""
    db.execute(
        update(User)
        .where(User.whatsapp_number == whatsapp_number)
        .values(last_greeted_at=None)
    )


def _get_locked_user(
    db: Session,
    whatsapp_number: str,
    whatsapp_profile_name: str | None = None,
) -> User:
    user = get_or_create_user(db, whatsapp_number)

    locked_user = db.scalar(select(User).where(User.id == user.id).with_for_update())

    if locked_user is None:
        raise RuntimeError("Unable to retrieve and lock user")

    if whatsapp_profile_name and whatsapp_profile_name.strip():
        locked_user.whatsapp_profile_name = whatsapp_profile_name.strip()

    return locked_user


def _get_existing_message(
    db: Session,
    whatsapp_message_id: str,
) -> ComplaintMessage | None:
    return db.scalar(
        select(ComplaintMessage).where(
            ComplaintMessage.whatsapp_message_id == whatsapp_message_id
        )
    )


def _get_existing_unsupported_message(
    db: Session,
    whatsapp_message_id: str,
) -> UnsupportedWhatsAppMessage | None:
    return db.scalar(
        select(UnsupportedWhatsAppMessage).where(
            UnsupportedWhatsAppMessage.whatsapp_message_id == whatsapp_message_id
        )
    )


def _validate_duplicate_message_owner(
    db: Session,
    existing_message: ComplaintMessage,
    user_id: uuid.UUID,
) -> None:
    complaint = db.get(Complaint, existing_message.complaint_id)

    if complaint is None:
        raise RuntimeError("Existing message references a missing complaint")

    if complaint.user_id != user_id:
        raise ValueError("WhatsApp message is already associated with another user")


def _save_unlinked_unsupported_message(
    db: Session,
    user: User,
    message: IncomingWhatsAppMessage,
) -> tuple[UnsupportedWhatsAppMessage, bool]:
    statement = (
        insert(UnsupportedWhatsAppMessage)
        .values(
            user_id=user.id,
            whatsapp_message_id=message.whatsapp_message_id,
            raw_type=message.raw_type,
        )
        .on_conflict_do_nothing(
            index_elements=[UnsupportedWhatsAppMessage.whatsapp_message_id]
        )
        .returning(UnsupportedWhatsAppMessage)
    )
    saved_message = db.scalars(statement).one_or_none()

    if saved_message is not None:
        return saved_message, True

    existing_message = _get_existing_unsupported_message(
        db,
        message.whatsapp_message_id,
    )
    if existing_message is None:
        raise RuntimeError("Unable to save or retrieve unsupported WhatsApp message")
    if existing_message.user_id != user.id:
        raise ValueError("WhatsApp message is already associated with another user")

    return existing_message, False


def _classify_message_event(
    message: IncomingWhatsAppMessage,
    conversation_state: ConversationState | None = None,
) -> ConversationEvent:
    if message.message_type == MessageKind.TEXT:
        return classify_reply(
            message.text_content or "",
            allow_common_variants=(
                conversation_state == ConversationState.ASKING_FOR_MORE_INFO
            ),
        )

    if (
        message.message_type == MessageKind.INTERACTIVE
        and message.interactive_reply is not None
    ):
        return classify_interactive_reply(message.interactive_reply)

    return ConversationEvent.MESSAGE_RECEIVED


def _save_incoming_message(
    db: Session,
    complaint: Complaint,
    message: IncomingWhatsAppMessage,
    media_storage_key: str | None = None,
    message_type_override: MessageType | None = None,
) -> tuple[ComplaintMessage, bool]:
    interactive_reply = message.interactive_reply

    return save_complaint_message(
        db=db,
        complaint_id=complaint.id,
        whatsapp_message_id=message.whatsapp_message_id,
        message_type=message_type_override or _map_message_type(message.message_type),
        text_content=message.text_content,
        media_id=message.media_id,
        media_mime_type=message.media_mime_type,
        media_storage_key=media_storage_key,
        caption=message.caption,
        latitude=message.latitude,
        longitude=message.longitude,
        location_name=message.location_name,
        location_address=message.location_address,
        interactive_reply_type=(
            interactive_reply.reply_type.value
            if interactive_reply is not None
            else None
        ),
        interactive_reply_id=(
            interactive_reply.reply_id if interactive_reply is not None else None
        ),
        interactive_reply_title=(
            interactive_reply.title if interactive_reply is not None else None
        ),
        raw_type=message.raw_type,
    )


def _build_duplicate_result(
    db: Session,
    existing_message: ComplaintMessage,
    user: User,
) -> ComplaintProcessingResult:
    complaint = db.get(Complaint, existing_message.complaint_id)

    if complaint is None:
        raise RuntimeError("Existing message references a missing complaint")

    if complaint.user_id != user.id:
        raise ValueError("WhatsApp message is already associated with another user")

    return ComplaintProcessingResult(
        user=user,
        complaint=complaint,
        message=existing_message,
        event=None,
        is_duplicate=True,
        submitted=complaint.status == ComplaintStatus.SUBMITTED,
        needs_more_information=False,
    )


def _build_duplicate_unsupported_result(
    existing_message: UnsupportedWhatsAppMessage,
    user: User,
) -> ComplaintProcessingResult:
    if existing_message.user_id != user.id:
        raise ValueError("WhatsApp message is already associated with another user")

    return ComplaintProcessingResult(
        user=user,
        complaint=None,
        message=None,
        event=None,
        is_duplicate=True,
        submitted=False,
        needs_more_information=False,
        is_unsupported=True,
        unsupported_inbound_message_id=existing_message.id,
    )


def _get_active_complaint(
    db: Session,
    user: User,
    now: datetime,
    *,
    create: bool,
) -> Complaint | None:
    if create:
        return get_or_create_active_complaint(db, user.id, now=now)
    return get_active_complaint(db, user.id, now=now)


def _is_meaningful_message(
    message: IncomingWhatsAppMessage,
    event: ConversationEvent | None,
    is_greeting: bool,
    is_ambiguous_reply: bool,
) -> bool:
    if is_greeting or is_ambiguous_reply:
        return False

    if message.message_type == MessageKind.TEXT:
        return bool((message.text_content or "").strip()) and (
            event == ConversationEvent.MESSAGE_RECEIVED
        )

    if message.message_type in {MessageKind.IMAGE, MessageKind.AUDIO}:
        return message.media_id is not None

    if message.message_type == MessageKind.LOCATION:
        return message.latitude is not None and message.longitude is not None

    return False


def _update_conversation_state(
    complaint: Complaint,
    event: ConversationEvent,
) -> None:
    complaint.conversation_state = get_next_conversation_state(
        complaint.conversation_state,
        event,
    )


def _try_submit_complaint(
    db: Session,
    complaint: Complaint,
) -> bool:
    try:
        submit_complaint(db, complaint)
    except ValueError as exc:
        if str(exc) == ("Cannot submit a complaint without meaningful information"):
            complaint.conversation_state = ConversationState.ASKING_FOR_MORE_INFO
            return False

        raise

    return True


def _enqueue_outbound_reply(
    db: Session,
    result: ComplaintProcessingResult,
    recipient: str,
    *,
    inbox_event_id: uuid.UUID | None = None,
) -> None:
    # Import locally to avoid a circular import:
    # whatsapp_reply_service imports ComplaintProcessingResult.
    from app.services.whatsapp_reply_service import (
        InteractiveWhatsAppListReply,
        InteractiveWhatsAppReply,
        get_whatsapp_reply,
    )

    reply = get_whatsapp_reply(result)

    # Duplicate messages and other no-reply cases are not queued.
    if reply is None:
        return

    if (
        inbox_event_id is not None
        and result.message is None
        and result.unsupported_inbound_message_id is None
    ):
        existing_outbox_id = db.scalar(
            select(OutboundWhatsAppMessage.id).where(
                OutboundWhatsAppMessage.inbound_event_id == inbox_event_id,
            )
        )
        if existing_outbox_id is not None:
            return

    if isinstance(reply, InteractiveWhatsAppReply):
        body = reply.body
        interactive_buttons = [dict(button) for button in reply.buttons]
    elif isinstance(reply, InteractiveWhatsAppListReply):
        body = reply.body
        interactive_buttons = {
            "type": "list",
            "header_title": reply.header_title,
            "button_title": reply.button_title,
            "section_title": reply.section_title,
            "rows": [dict(row) for row in reply.rows],
        }
    else:
        body = reply
        interactive_buttons = None

    if result.message is not None:
        inbound_message_id = result.message.id
        unsupported_inbound_message_id = None
        outbound_event_id = None
    elif result.unsupported_inbound_message_id is not None:
        inbound_message_id = None
        unsupported_inbound_message_id = result.unsupported_inbound_message_id
        outbound_event_id = None
    elif inbox_event_id is not None:
        inbound_message_id = None
        unsupported_inbound_message_id = None
        outbound_event_id = inbox_event_id
    else:
        raise RuntimeError("Outbound reply has no associated inbound source")

    outbound_message = OutboundWhatsAppMessage(
        inbound_message_id=inbound_message_id,
        unsupported_inbound_message_id=unsupported_inbound_message_id,
        inbound_event_id=outbound_event_id,
        complaint_id=(
            result.selected_status_complaint.complaint_id
            if result.selected_status_complaint is not None
            else result.complaint.id
            if (
                result.complaint is not None
                and not result.requested_status_view
                and not result.status_selection
            )
            else None
        ),
        recipient=recipient,
        body=body,
        interactive_buttons=interactive_buttons,
        status=OutboundMessageStatus.PENDING,
    )

    db.add(outbound_message)


async def process_incoming_message(
    db: Session,
    message: IncomingWhatsAppMessage,
    *,
    now: datetime | None = None,
    inbox_event_id: uuid.UUID | None = None,
    worker_id: str | None = None,
) -> ComplaintProcessingResult:
    downloaded_media: WhatsAppMediaDownload | None = None
    committed = False
    media_already_processed = False
    processing_time = now or datetime.now(UTC)
    if processing_time.tzinfo is None or processing_time.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime")
    processing_time = processing_time.astimezone(UTC)
    if (inbox_event_id is None) != (worker_id is None):
        raise ValueError("inbox_event_id and worker_id must be provided together")

    try:
        if message.message_type in {MessageKind.IMAGE, MessageKind.AUDIO}:
            if inbox_event_id is not None and worker_id is not None:
                lock_inbound_event_claim(
                    db,
                    event_id=inbox_event_id,
                    worker_id=worker_id,
                )

            existing_media_message = _get_existing_message(
                db=db,
                whatsapp_message_id=message.whatsapp_message_id,
            )
            existing_media_unsupported = _get_existing_unsupported_message(
                db=db,
                whatsapp_message_id=message.whatsapp_message_id,
            )
            media_already_processed = (
                existing_media_message is not None
                or existing_media_unsupported is not None
            )
            db.commit()

        # 1. Get or create the user and lock their row.
        if inbox_event_id is not None and worker_id is not None:
            lock_inbound_event_claim(
                db,
                event_id=inbox_event_id,
                worker_id=worker_id,
            )

        user = _get_locked_user(
            db=db,
            whatsapp_number=message.whatsapp_number,
            whatsapp_profile_name=message.whatsapp_profile_name,
        )

        # 2. Check whether this WhatsApp message was already processed.
        existing_message = _get_existing_message(
            db=db,
            whatsapp_message_id=message.whatsapp_message_id,
        )

        # 3. If duplicate, return the existing result.
        if existing_message is not None:
            result = _build_duplicate_result(
                db=db,
                existing_message=existing_message,
                user=user,
            )

            # Commit releases the database row lock.
            db.commit()

            return result

        existing_unsupported_message = _get_existing_unsupported_message(
            db=db,
            whatsapp_message_id=message.whatsapp_message_id,
        )
        if existing_unsupported_message is not None:
            result = _build_duplicate_unsupported_result(
                existing_message=existing_unsupported_message,
                user=user,
            )
            db.commit()
            committed = True
            return result

        is_unsupported = message.message_type == MessageKind.UNSUPPORTED

        is_greeting = (
            message.message_type == MessageKind.TEXT
            and is_greeting_reply(message.text_content or "")
        )

        interactive_reply_id = (
            message.interactive_reply.reply_id
            if (
                message.message_type == MessageKind.INTERACTIVE
                and message.interactive_reply is not None
            )
            else None
        )
        is_complaint_status_selection = (
            message.message_type == MessageKind.INTERACTIVE
            and message.interactive_reply is not None
            and message.interactive_reply.reply_type == InteractiveReplyType.LIST
        )

        is_menu_action = _is_menu_action(message)

        is_unknown_interactive_reply = (
            message.message_type == MessageKind.INTERACTIVE
            and not is_complaint_status_selection
            and interactive_reply_id not in {
                *STALE_COMPLAINT_ACTION_IDS,
                *MENU_ACTION_IDS,
            }
        )

        discarded_old_complaint = (
            interactive_reply_id == "complaint_discard_old"
        )

        # Only ordinary complaint messages should implicitly create a draft.
        should_create_complaint = (
            not is_unsupported
            and not is_greeting
            and not is_menu_action
            and not is_unknown_interactive_reply
            and message.message_type != MessageKind.INTERACTIVE
        )

        complaint = _get_active_complaint(
            db=db,
            user=user,
            now=processing_time,
            create=should_create_complaint,
        )

        if complaint is None and should_create_complaint:
            raise RuntimeError(
                "Expected an active complaint for a supported message"
            )

        stale_complaint_action = (
            complaint is None
            and interactive_reply_id in STALE_COMPLAINT_ACTION_IDS
        )

        # Classify the message using the existing complaint state, if one exists.
        event = (
            None
            if (
                is_unsupported
                or stale_complaint_action
                or is_complaint_status_selection
            )
            else _classify_message_event(
                message,
                complaint.conversation_state if complaint is not None else None,
            )
        )

        is_greeting = message.message_type == MessageKind.TEXT and is_greeting_reply(
            message.text_content or ""
        )
        has_submitted_complaints = False
        has_meaningful_active_draft = False
        if (
            is_greeting
            or discarded_old_complaint
            or interactive_reply_id == "complaint_resume_old"
            or stale_complaint_action
        ):
            has_submitted_complaints = db.scalar(
                select(Complaint.id)
                .where(
                    Complaint.user_id == user.id,
                    Complaint.status.in_(VISIBLE_COMPLAINT_STATUSES),
                )
                .limit(1)
            ) is not None
            if (
                is_greeting
                and complaint is not None
                and complaint.status == ComplaintStatus.DRAFT
            ):
                has_meaningful_active_draft = has_meaningful_complaint_message(
                    db=db,
                    complaint_id=complaint.id,
                )

        resumed_old_complaint = (
            interactive_reply_id == "complaint_resume_old"
        )

        created_new_complaint = interactive_reply_id in {
            "menu_register_complaint",
            "complaint_create_new",
        }

        requested_status_view = (
            interactive_reply_id == "menu_view_status"
        )

        complaint_statuses = ()
        selected_status_complaint = None

        if requested_status_view:
            complaint_statuses = tuple(
                _get_user_complaint_statuses(
                    db=db,
                    user_id=user.id,
                )
            )
        elif is_complaint_status_selection:
            try:
                selected_complaint_id = uuid.UUID(interactive_reply_id or "")
            except ValueError:
                selected_complaint_id = None

            if selected_complaint_id is not None:
                selected_complaint = db.scalar(
                    select(Complaint).where(
                        Complaint.id == selected_complaint_id,
                        Complaint.user_id == user.id,
                        Complaint.status.in_(VISIBLE_COMPLAINT_STATUSES),
                    )
                )
                if selected_complaint is not None:
                    selected_status_complaint = _get_user_complaint_status_summary(
                        db,
                        selected_complaint,
                    )

        if created_new_complaint:
            if complaint is not None:
                complaint.status = ComplaintStatus.ABANDONED
                db.flush()

            complaint = get_or_create_active_complaint(
                db,
                user.id,
                now=processing_time,
            )

        if discarded_old_complaint and complaint is not None:
            complaint.status = ComplaintStatus.ABANDONED
            db.flush()
            complaint = None
        is_ambiguous_reply = (
            complaint is not None
            and complaint.conversation_state == ConversationState.ASKING_FOR_MORE_INFO
            and message.message_type == MessageKind.TEXT
            and is_ambiguous_short_reply(message.text_content or "")
        )
        is_meaningful = _is_meaningful_message(
            message,
            event,
            is_greeting,
            is_ambiguous_reply,
        )

        # 7. Save the incoming message and its metadata.
        unsupported_inbound_message_id = None

        if (
            (is_greeting and complaint is None)
            or is_menu_action
            or is_unknown_interactive_reply
            or is_complaint_status_selection
            or stale_complaint_action
        ):
            # These messages are not complaint content.
            saved_message = None
            is_new = True

        elif is_unsupported and complaint is None:
            unsupported_message, is_new = _save_unlinked_unsupported_message(
                db=db,
                user=user,
                message=message,
            )
            unsupported_inbound_message_id = unsupported_message.id
            saved_message = None

        else:
            if complaint is None:
                raise RuntimeError("Complaint is required to save this message")

            if (
                message.message_type in {MessageKind.IMAGE, MessageKind.AUDIO}
                and downloaded_media is None
                and not media_already_processed
            ):
                if message.media_id is None:
                    raise ValueError("Media messages require a WhatsApp media ID")
                downloaded_media = await download_whatsapp_media(
                    message.media_id,
                    complaint_id=complaint.id,
                    expected_mime_type=message.media_mime_type,
                )

            saved_message, is_new = _save_incoming_message(
                db=db,
                complaint=complaint,
                message=message,
                media_storage_key=(
                    downloaded_media.storage_key
                    if downloaded_media is not None
                    else None
                ),
                message_type_override=(
                    MessageType.OTHER if is_ambiguous_reply else None
                ),
            )

        # 8. Handle a duplicate detected during message insertion.
        if not is_new:
            if downloaded_media is not None:
                await remove_stored_whatsapp_media(downloaded_media.storage_key)
                downloaded_media = None

            if is_unsupported and complaint is None:
                if unsupported_inbound_message_id is None:
                    raise RuntimeError("Missing unsupported message identifier")
                result = _build_duplicate_unsupported_result(
                    existing_message=unsupported_message,
                    user=user,
                )
            else:
                if saved_message is None:
                    raise RuntimeError("Missing saved complaint message")
                _validate_duplicate_message_owner(
                    db=db,
                    existing_message=saved_message,
                    user_id=user.id,
                )
                result = _build_duplicate_result(
                    db=db,
                    existing_message=saved_message,
                    user=user,
                )

            db.commit()
            return result

        if is_meaningful and complaint is not None:
            complaint.last_activity_at = processing_time

        # 9. Handle submission before changing the state to COMPLETED.
        submitted = False
        needs_more_information = False
        greeting_suppressed = False

        if is_greeting:
            greeting_suppressed = not _claim_greeting_cooldown(
                db=db,
                user_id=user.id,
                now=processing_time,
            )

        if (
            not is_greeting
            and not is_unsupported
            and not is_ambiguous_reply
            and not resumed_old_complaint
            and not created_new_complaint
            and not is_menu_action
            and not is_unknown_interactive_reply
            and not is_complaint_status_selection
            and not stale_complaint_action
        ):
            if event == ConversationEvent.NO:
                if complaint is None:
                    raise RuntimeError("Complaint is required to process submission")
                submitted = _try_submit_complaint(
                    db=db,
                    complaint=complaint,
                )

                needs_more_information = not submitted
            else:
                # Ordinary messages and YES replies update the state here.
                _update_conversation_state(
                    complaint=complaint,
                    event=event,
                )

        # 10. Build the processing result.
        result = ComplaintProcessingResult(
            user=user,
            complaint=complaint,
            message=saved_message,
            event=event,
            is_duplicate=False,
            submitted=submitted,
            needs_more_information=needs_more_information,
            is_greeting=is_greeting,
            greeting_suppressed=greeting_suppressed,
            is_unsupported=is_unsupported,
            is_ambiguous_reply=is_ambiguous_reply,
            resumed_old_complaint=resumed_old_complaint,
            created_new_complaint=created_new_complaint,
            discarded_old_complaint=discarded_old_complaint,
            stale_complaint_action=stale_complaint_action,
            unsupported_inbound_message_id=unsupported_inbound_message_id,
            has_submitted_complaints=has_submitted_complaints,
            has_meaningful_active_draft=has_meaningful_active_draft,
            requested_status_view=requested_status_view,
            complaint_statuses=complaint_statuses,
            status_selection=is_complaint_status_selection,
            selected_status_complaint=selected_status_complaint,
        )

        # 11. Queue the reply in the same transaction.
        _enqueue_outbound_reply(
            db=db,
            result=result,
            recipient=message.whatsapp_number,
            inbox_event_id=inbox_event_id,
        )

        # 12. Commit the complaint, inbound message, and outbox together.
        db.commit()
        committed = True
        downloaded_media = None

        return result

    except Exception:
        db.rollback()
        if downloaded_media is not None and not committed:
            try:
                await remove_stored_whatsapp_media(downloaded_media.storage_key)
            except WhatsAppMediaDownloadError:
                logger.warning(
                    "Could not clean up uploaded WhatsApp media object %s",
                    downloaded_media.storage_key,
                )
        raise
    