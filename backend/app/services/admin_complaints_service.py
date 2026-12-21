import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.admin import Admin
from app.models.complaint import Complaint, ComplaintStatus
from app.models.complaint_message import ComplaintMessage
from app.models.complaint_status_history import ComplaintStatusHistory
from app.models.inbound_whatsapp_event import (
    InboundEventType,
    InboundWhatsAppEvent,
)
from app.models.outbound_whatsapp_message import OutboundWhatsAppMessage
from app.models.user import User
from app.schemas.admin_complaints import (
    ComplaintDetailResponse,
    ComplaintListItem,
    ComplaintListResponse,
    ComplaintMessageItem,
    ComplaintStatusHistoryItem,
    ComplaintStatusHistoryResponse,
    ComplaintStatusUpdateResponse,
    ConversationDirection,
    ConversationTimelineItem,
)
from app.services.complaint_access_service import ComplaintAccessScope
from app.services.complaint_status_notification_service import (
    enqueue_complaint_status_notification,
)

_VISIBLE_STATUSES = (
    ComplaintStatus.SUBMITTED,
    ComplaintStatus.UNDER_REVIEW,
    ComplaintStatus.RESOLVED,
    ComplaintStatus.REJECTED,
)
_ALLOWED_STATUS_TRANSITIONS = {
    ComplaintStatus.SUBMITTED: {
        ComplaintStatus.UNDER_REVIEW,
    },
    ComplaintStatus.UNDER_REVIEW: {
        ComplaintStatus.RESOLVED,
        ComplaintStatus.REJECTED,
    },
}
ComplaintSortField = Literal["created_at", "complaint_number"]
ComplaintSortOrder = Literal["asc", "desc"]


def _timeline_sort_key(
    item: ConversationTimelineItem,
) -> tuple[datetime, int, str]:
    timestamp = item.effective_timestamp
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        timestamp = timestamp.replace(tzinfo=UTC)
    return (
        timestamp.astimezone(UTC),
        0 if item.direction == ConversationDirection.INBOUND else 1,
        str(item.id),
    )


def list_complaints(
    db: Session,
    *,
    access_scope: ComplaintAccessScope,
    q: str | None = None,
    status_filter: ComplaintStatus | None = None,
    page: int = 1,
    page_size: int = 10,
    sort_by: ComplaintSortField = "created_at",
    sort_order: ComplaintSortOrder = "desc",
) -> ComplaintListResponse:
    """List complaints with filtering, stable sorting, and pagination."""
    filters = [Complaint.status.in_(_VISIBLE_STATUSES)]
    if status_filter is not None:
        filters.append(Complaint.status == status_filter)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                Complaint.complaint_number.ilike(pattern),
                User.whatsapp_profile_name.ilike(pattern),
                User.whatsapp_number.ilike(pattern),
            )
        )

    total = (
        db.scalar(
            access_scope.apply(
                select(func.count(Complaint.id))
                .join(User, Complaint.user_id == User.id)
                .where(*filters)
            )
        )
        or 0
    )

    offset = (page - 1) * page_size
    sort_columns = {
        "created_at": Complaint.created_at,
        "complaint_number": Complaint.complaint_number,
    }
    sort_column = sort_columns[sort_by]
    primary_order = (
        sort_column.asc()
        if sort_order == "asc"
        else sort_column.desc()
    )
    rows = db.execute(
        access_scope.apply(
            select(Complaint, User)
            .join(User, Complaint.user_id == User.id)
            .where(*filters)
        )
        .order_by(primary_order, Complaint.id.asc())
        .offset(offset)
        .limit(page_size)
    ).all()

    items = [
        ComplaintListItem(
            id=complaint.id,
            complaint_number=complaint.complaint_number or str(complaint.id),
            customer_name=user.whatsapp_profile_name or user.whatsapp_number,
            whatsapp_profile_name=user.whatsapp_profile_name,
            whatsapp_number=user.whatsapp_number,
            status=complaint.status,
            created_at=complaint.created_at,
        )
        for complaint, user in rows
    ]

    return ComplaintListResponse(
        items=items,
        total=int(total),
        page=page,
        page_size=page_size,
    )


def get_complaint_detail(
    db: Session,
    *,
    complaint_id: uuid.UUID,
    access_scope: ComplaintAccessScope,
) -> ComplaintDetailResponse:
    """Retrieve a single complaint with its customer info and messages."""
    row = db.execute(
        access_scope.apply(
            select(Complaint, User)
            .join(User, Complaint.user_id == User.id)
            .where(Complaint.id == complaint_id)
        )
    ).one_or_none()

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Complaint not found",
        )

    complaint, user = row
    messages = db.scalars(
        select(ComplaintMessage)
        .where(ComplaintMessage.complaint_id == complaint.id)
        .order_by(ComplaintMessage.created_at.asc())
    ).all()

    message_ids = [msg.whatsapp_message_id for msg in messages]
    provider_timestamps: dict[str, datetime] = {}
    if message_ids:
        inbound_events = db.scalars(
            select(InboundWhatsAppEvent).where(
                InboundWhatsAppEvent.event_type == InboundEventType.MESSAGE,
                InboundWhatsAppEvent.whatsapp_message_id.in_(message_ids),
            )
        ).all()
        provider_timestamps = {
            event.whatsapp_message_id: event.provider_timestamp
            for event in inbound_events
            if event.whatsapp_message_id and event.provider_timestamp is not None
        }

    complaint_message_ids = select(ComplaintMessage.id).where(
        ComplaintMessage.complaint_id == complaint.id
    )
    matching_event_ids = (
        select(InboundWhatsAppEvent.id)
        .join(
            ComplaintMessage,
            ComplaintMessage.whatsapp_message_id
            == InboundWhatsAppEvent.whatsapp_message_id,
        )
        .where(
            ComplaintMessage.complaint_id == complaint.id,
            InboundWhatsAppEvent.event_type == InboundEventType.MESSAGE,
        )
    )
    outbound_messages = db.scalars(
        select(OutboundWhatsAppMessage).where(
            or_(
                OutboundWhatsAppMessage.complaint_id == complaint.id,
                OutboundWhatsAppMessage.inbound_message_id.in_(
                    complaint_message_ids
                ),
                OutboundWhatsAppMessage.inbound_event_id.in_(matching_event_ids),
            )
        )
    ).all()

    timeline = [
        ConversationTimelineItem(
            id=msg.id,
            direction=ConversationDirection.INBOUND,
            sender_label="Customer",
            message_type=msg.message_type.value,
            text=msg.text_content,
            caption=msg.caption,
            raw_type=msg.raw_type,
            media_id=msg.media_id,
            media_mime_type=msg.media_mime_type,
            has_media=bool(msg.media_storage_key),
            latitude=msg.latitude,
            longitude=msg.longitude,
            location_name=msg.location_name,
            location_address=msg.location_address,
            interactive_reply_type=msg.interactive_reply_type,
            interactive_reply_id=msg.interactive_reply_id,
            interactive_reply_title=msg.interactive_reply_title,
            effective_timestamp=provider_timestamps.get(
                msg.whatsapp_message_id,
                msg.created_at,
            ),
            created_at=msg.created_at,
        )
        for msg in messages
    ]
    timeline.extend(
        ConversationTimelineItem(
            id=outbound.id,
            direction=ConversationDirection.OUTBOUND,
            sender_label=(
                "System"
                if outbound.complaint_status_history_id is not None
                else "Bot"
            ),
            message_type=(
                "STATUS_NOTIFICATION"
                if outbound.complaint_status_history_id is not None
                else "INTERACTIVE"
                if outbound.interactive_buttons is not None
                else "TEXT"
            ),
            text=outbound.body,
            interactive_buttons=(
                outbound.interactive_buttons
                if isinstance(outbound.interactive_buttons, list)
                else None
            ),
            interactive_list=(
                outbound.interactive_buttons
                if (
                    isinstance(outbound.interactive_buttons, dict)
                    and outbound.interactive_buttons.get("type") == "list"
                )
                else None
            ),
            outbound_status=outbound.status,
            provider_status=outbound.provider_status,
            provider_status_timestamp=outbound.provider_status_timestamp,
            effective_timestamp=outbound.sent_at or outbound.created_at,
            created_at=outbound.created_at,
        )
        for outbound in outbound_messages
    )
    timeline.sort(key=_timeline_sort_key)

    return ComplaintDetailResponse(
        id=complaint.id,
        complaint_number=complaint.complaint_number or str(complaint.id),
        customer_name=user.whatsapp_profile_name or user.whatsapp_number,
        whatsapp_profile_name=user.whatsapp_profile_name,
        whatsapp_number=user.whatsapp_number,
        status=complaint.status,
        created_at=complaint.created_at,
        messages=[
            ComplaintMessageItem(
                id=msg.id,
                message_type=msg.message_type,
                text_content=msg.text_content,
                media_id=msg.media_id,
                media_mime_type=msg.media_mime_type,
                has_media=bool(msg.media_storage_key),
                latitude=msg.latitude,
                longitude=msg.longitude,
                location_name=msg.location_name,
                location_address=msg.location_address,
                interactive_reply_type=msg.interactive_reply_type,
                interactive_reply_id=msg.interactive_reply_id,
                interactive_reply_title=msg.interactive_reply_title,
                raw_type=msg.raw_type,
                created_at=msg.created_at,
            )
            for msg in messages
        ],
        timeline=timeline,
    )


def update_complaint_status(
    db: Session,
    *,
    complaint_id: uuid.UUID,
    new_status: ComplaintStatus,
    admin_id: uuid.UUID,
    access_scope: ComplaintAccessScope,
    remarks: str | None = None,
) -> ComplaintStatusUpdateResponse:
    """Update a complaint's status and record its audit history."""
    complaint = db.scalar(
        access_scope.apply(
            select(Complaint).where(Complaint.id == complaint_id)
        ).with_for_update()
    )
    if complaint is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Complaint not found",
        )

    old_status = complaint.status
    allowed_statuses = _ALLOWED_STATUS_TRANSITIONS.get(old_status, set())
    if new_status not in allowed_statuses:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot change complaint status "
                f"from {old_status.value} to {new_status.value}"
            ),
        )

    history = ComplaintStatusHistory(
        complaint_id=complaint.id,
        old_status=old_status.value,
        new_status=new_status.value,
        changed_by_admin_id=admin_id,
        remarks=remarks.strip() if remarks and remarks.strip() else None,
    )
    try:
        complaint.status = new_status
        db.add(history)
        enqueue_complaint_status_notification(db, complaint, history)
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(complaint)
    db.refresh(history)

    return ComplaintStatusUpdateResponse(
        id=complaint.id,
        complaint_number=complaint.complaint_number or str(complaint.id),
        status=complaint.status,
    )


def get_complaint_status_history(
    db: Session,
    *,
    complaint_id: uuid.UUID,
    access_scope: ComplaintAccessScope,
) -> ComplaintStatusHistoryResponse:
    """Retrieve the status change history for a complaint."""
    complaint_exists = db.scalar(
        access_scope.apply(
            select(Complaint.id).where(Complaint.id == complaint_id)
        )
    )
    if complaint_exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Complaint not found",
        )

    rows = db.execute(
        select(ComplaintStatusHistory, Admin.name)
        .join(
            Admin,
            ComplaintStatusHistory.changed_by_admin_id == Admin.id,
        )
        .where(ComplaintStatusHistory.complaint_id == complaint_id)
        .order_by(
            ComplaintStatusHistory.created_at.asc(),
            ComplaintStatusHistory.id.asc(),
        )
    ).all()

    return ComplaintStatusHistoryResponse(
        items=[
            ComplaintStatusHistoryItem(
                id=history.id,
                old_status=ComplaintStatus(history.old_status),
                new_status=ComplaintStatus(history.new_status),
                changed_by_admin_id=history.changed_by_admin_id,
                changed_by_admin_name=admin_name,
                remarks=history.remarks,
                created_at=history.created_at,
            )
            for history, admin_name in rows
        ]
    )


def get_complaint_media_path(
    db: Session,
    *,
    message_id: uuid.UUID,
    access_scope: ComplaintAccessScope,
) -> tuple[Path, str | None]:
    """Resolve and validate the local media file path for a complaint message."""
    msg = db.scalar(
        access_scope.apply(
            select(ComplaintMessage)
            .join(Complaint, Complaint.id == ComplaintMessage.complaint_id)
            .where(ComplaintMessage.id == message_id)
        )
    )
    if msg is None or not msg.media_storage_key:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attachment not found",
        )

    base_dir = get_settings().media_storage_dir.resolve()
    target_path = (base_dir / msg.media_storage_key).resolve()
    if not target_path.is_relative_to(base_dir) or not target_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attachment file not found",
        )

    return target_path, msg.media_mime_type
