import re
import uuid
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.admin import Admin
from app.models.complaint import Complaint, ComplaintStatus
from app.models.complaint_message import ComplaintMessage
from app.models.complaint_status_history import ComplaintStatusHistory
from app.models.user import User
from app.schemas.admin_complaints import (
    ComplaintDetailResponse,
    ComplaintListItem,
    ComplaintListResponse,
    ComplaintMessageItem,
    ComplaintStatusHistoryItem,
    ComplaintStatusHistoryResponse,
    ComplaintStatusUpdateResponse,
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


def list_complaints(
    db: Session,
    *,
    q: str | None = None,
    status_filter: ComplaintStatus | None = None,
    page: int = 1,
    page_size: int = 10,
) -> ComplaintListResponse:
    """List complaints with optional search, status filter, and pagination."""
    filters = [Complaint.status.in_(_VISIBLE_STATUSES)]
    if status_filter is not None:
        filters.append(Complaint.status == status_filter)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                Complaint.complaint_number.ilike(pattern),
                User.name.ilike(pattern),
                User.whatsapp_number.ilike(pattern),
            )
        )

    total = (
        db.scalar(
            select(func.count(Complaint.id))
            .join(User, Complaint.user_id == User.id)
            .where(*filters)
        )
        or 0
    )

    offset = (page - 1) * page_size
    message_counts = (
        select(
            ComplaintMessage.complaint_id,
            func.count(ComplaintMessage.id).label("message_count"),
        )
        .group_by(ComplaintMessage.complaint_id)
        .subquery()
    )

    offset = (page - 1) * page_size

    rows = db.execute(
        select(
            Complaint,
            User,
            func.coalesce(message_counts.c.message_count, 0).label(
                "message_count"
            ),
        )
        .join(User, Complaint.user_id == User.id)
        .outerjoin(
            message_counts,
            Complaint.id == message_counts.c.complaint_id,
        )
        .where(*filters)
        .order_by(Complaint.created_at.desc())
        .offset(offset)
        .limit(page_size)
    ).all()

    items = [
        ComplaintListItem(
            id=complaint.id,
            complaint_number=complaint.complaint_number or str(complaint.id),
            customer_name=user.name or user.whatsapp_number,
            whatsapp_number=user.whatsapp_number,
            status=complaint.status,
            message_count=message_count,
            created_at=complaint.created_at,
            last_activity_at=complaint.last_activity_at,
        )
        for complaint, user, message_count in rows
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
) -> ComplaintDetailResponse:
    """Retrieve a single complaint with its customer info and messages."""
    row = db.execute(
        select(Complaint, User)
        .join(User, Complaint.user_id == User.id)
        .where(Complaint.id == complaint_id)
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

    return ComplaintDetailResponse(
        id=complaint.id,
        complaint_number=complaint.complaint_number or str(complaint.id),
        customer_name=user.name or user.whatsapp_number,
        whatsapp_number=user.whatsapp_number,
        status=complaint.status,
        created_at=complaint.created_at,
        last_activity_at=complaint.last_activity_at,
        completed_at=complaint.completed_at,
        messages=[
            ComplaintMessageItem(
                id=msg.id,
                message_type=msg.message_type,
                text_content=msg.text_content,
                caption=msg.caption,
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
    )


def update_complaint_status(
    db: Session,
    *,
    complaint_id: uuid.UUID,
    new_status: ComplaintStatus,
    admin_id: uuid.UUID,
    remarks: str | None = None,
) -> ComplaintStatusUpdateResponse:
    """Update complaint status and record its audit history."""

    complaint = db.scalar(
        select(Complaint)
        .where(Complaint.id == complaint_id)
        .with_for_update()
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

    complaint.status = new_status

    db.add(history)

    try:
        db.commit()
        db.refresh(complaint)
        db.refresh(history)
    except Exception:
        db.rollback()
        raise

    return ComplaintStatusUpdateResponse(
        id=complaint.id,
        complaint_number=complaint.complaint_number or str(complaint.id),
        status=complaint.status,
        old_status=old_status,
        remarks=history.remarks,
        updated_at=history.created_at,
    )

def get_complaint_status_history(
    db: Session,
    *,
    complaint_id: uuid.UUID,
) -> ComplaintStatusHistoryResponse:
    """Retrieve the status change history for a complaint."""

    complaint_exists = db.scalar(
        select(Complaint.id).where(Complaint.id == complaint_id)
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
    complaint_id: uuid.UUID,
    message_id: uuid.UUID,
) -> tuple[Path, str | None]:
    """Resolve and validate an attachment belonging to a complaint."""

    complaint_exists = db.scalar(
        select(Complaint.id).where(Complaint.id == complaint_id)
    )

    if complaint_exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Complaint not found",
        )

    msg = db.scalar(
        select(ComplaintMessage).where(
            ComplaintMessage.id == message_id,
            ComplaintMessage.complaint_id == complaint_id,
        )
    )

    if msg is None or not msg.media_storage_key:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attachment not found",
        )

    if re.fullmatch(
        r"[0-9a-f]{32}\.(?:jpg|png|webp|aac|amr|m4a|mp3|ogg)",
        msg.media_storage_key,
    ) is None:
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