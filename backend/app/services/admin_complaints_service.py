import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, NoReturn

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.admin import Admin, AdminRole
from app.models.complaint import Complaint, ComplaintStatus
from app.models.complaint_category import ComplaintCategory
from app.models.complaint_message import ComplaintMessage
from app.models.complaint_routing_history import (
    AssignmentSource,
    ComplaintRoutingHistory,
)
from app.models.complaint_status_history import ComplaintStatusHistory
from app.models.department import Department
from app.models.department_category import DepartmentCategory
from app.models.department_membership import DepartmentMembership
from app.models.inbound_whatsapp_event import (
    InboundEventType,
    InboundWhatsAppEvent,
)
from app.models.outbound_whatsapp_message import OutboundWhatsAppMessage
from app.models.user import User
from app.models.worker_assignment import WorkerAssignment
from app.schemas.admin_complaints import (
    ComplaintAssignmentResponse,
    ComplaintClassificationResponse,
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
from app.services.complaint_routing_lock_service import (
    lock_complaint_routing_operations,
)
from app.services.complaint_status_notification_service import (
    enqueue_complaint_status_notification,
)
from app.services.supabase_storage_service import (
    SupabaseStorageError,
    SupabaseStorageHTTPError,
    get_supabase_storage_service,
)

_VISIBLE_STATUSES = (
    ComplaintStatus.SUBMITTED,
    ComplaintStatus.UNDER_REVIEW,
    ComplaintStatus.RESOLVED,
    ComplaintStatus.REJECTED,
)
CLASSIFIABLE_COMPLAINT_STATUSES = {
    ComplaintStatus.SUBMITTED,
    ComplaintStatus.UNDER_REVIEW,
}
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


def _abort_classification(
    *,
    status_code: int,
    detail: str,
) -> NoReturn:
    raise HTTPException(status_code=status_code, detail=detail)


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
            select(
                Complaint,
                User,
                Department.name,
                ComplaintCategory.name,
                Admin.name,
            )
            .join(User, Complaint.user_id == User.id)
            .outerjoin(Department, Complaint.department_id == Department.id)
            .outerjoin(
                ComplaintCategory,
                Complaint.category_id == ComplaintCategory.id,
            )
            .outerjoin(Admin, Complaint.assigned_admin_id == Admin.id)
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
            department_id=complaint.department_id,
            department_name=department_name,
            category_id=complaint.category_id,
            category_name=category_name,
            assigned_admin_id=complaint.assigned_admin_id,
            assigned_admin_name=assigned_admin_name,
        )
        for (
            complaint,
            user,
            department_name,
            category_name,
            assigned_admin_name,
        ) in rows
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
            select(
                Complaint,
                User,
                Department.name,
                ComplaintCategory.name,
                Admin.name,
            )
            .join(User, Complaint.user_id == User.id)
            .outerjoin(Department, Complaint.department_id == Department.id)
            .outerjoin(
                ComplaintCategory,
                Complaint.category_id == ComplaintCategory.id,
            )
            .outerjoin(Admin, Complaint.assigned_admin_id == Admin.id)
            .where(Complaint.id == complaint_id)
        )
    ).one_or_none()

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Complaint not found",
        )

    (
        complaint,
        user,
        department_name,
        category_name,
        assigned_admin_name,
    ) = row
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
        department_id=complaint.department_id,
        department_name=department_name,
        category_id=complaint.category_id,
        category_name=category_name,
        assigned_admin_id=complaint.assigned_admin_id,
        assigned_admin_name=assigned_admin_name,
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
    actor_role: AdminRole,
    access_scope: ComplaintAccessScope,
    remarks: str | None = None,
) -> ComplaintStatusUpdateResponse:
    """Update a complaint's status and record its audit history."""
    if actor_role is not AdminRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Department Admins can change complaint status",
        )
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


def classify_complaint(
    db: Session,
    *,
    complaint_id: uuid.UUID,
    department_id: uuid.UUID,
    category_id: uuid.UUID,
    changed_by_admin_id: uuid.UUID,
) -> ComplaintClassificationResponse:
    """Classify or reclassify a complaint and record its routing history."""
    complaint = db.scalar(
        select(Complaint)
        .where(Complaint.id == complaint_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if complaint is None:
        _abort_classification(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Complaint not found",
        )
    if (
        complaint.department_id == department_id
        and complaint.category_id == category_id
    ):
        return ComplaintClassificationResponse(
            id=complaint.id,
            complaint_number=complaint.complaint_number or str(complaint.id),
            department_id=department_id,
            category_id=category_id,
            assigned_admin_id=complaint.assigned_admin_id,
            status=complaint.status,
        )
    if complaint.status not in CLASSIFIABLE_COMPLAINT_STATUSES:
        _abort_classification(
            status_code=status.HTTP_409_CONFLICT,
            detail="Complaint cannot be classified in its current status",
        )

    department = db.scalar(
        select(Department)
        .where(Department.id == department_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if department is None:
        _abort_classification(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Department not found",
        )
    if not department.is_active:
        _abort_classification(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot classify a complaint into an inactive department",
        )

    category = db.scalar(
        select(ComplaintCategory)
        .where(ComplaintCategory.id == category_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if category is None:
        _abort_classification(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Complaint category not found",
        )
    if not category.is_active:
        _abort_classification(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot classify a complaint into an inactive category",
        )

    mapping = db.scalar(
        select(DepartmentCategory)
        .where(
            DepartmentCategory.department_id == department_id,
            DepartmentCategory.category_id == category_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if mapping is None or not mapping.is_active:
        _abort_classification(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "The selected category is not actively mapped "
                "to the selected department"
            ),
        )

    assigned_admin_id = complaint.assigned_admin_id
    if assigned_admin_id is not None:
        active_membership = db.scalar(
            select(DepartmentMembership.id)
            .join(Admin, Admin.id == DepartmentMembership.admin_id)
            .where(
                DepartmentMembership.department_id == department_id,
                DepartmentMembership.admin_id == assigned_admin_id,
                DepartmentMembership.is_active.is_(True),
                Admin.is_active.is_(True),
                Admin.role == AdminRole.ADMIN,
            )
            .with_for_update()
        )
        if active_membership is None:
            _abort_classification(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "The currently assigned Admin must be active and have "
                    "an active membership in the new department"
                ),
            )

    old_department_id = complaint.department_id
    old_category_id = complaint.category_id
    current_worker_assignment = None
    if old_department_id != department_id:
        current_worker_assignment = db.scalar(
            select(WorkerAssignment)
            .where(
                WorkerAssignment.complaint_id == complaint.id,
                WorkerAssignment.is_current.is_(True),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    complaint.department_id = department_id
    complaint.category_id = category_id
    if current_worker_assignment is not None:
        current_worker_assignment.is_current = False

    history = ComplaintRoutingHistory(
        complaint_id=complaint.id,
        old_department_id=old_department_id,
        new_department_id=department_id,
        old_category_id=old_category_id,
        new_category_id=category_id,
        old_assigned_admin_id=assigned_admin_id,
        new_assigned_admin_id=assigned_admin_id,
        changed_by_admin_id=changed_by_admin_id,
        assignment_source=AssignmentSource.MANUAL,
    )
    try:
        db.add(history)
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(complaint)
    return ComplaintClassificationResponse(
        id=complaint.id,
        complaint_number=complaint.complaint_number or str(complaint.id),
        department_id=department_id,
        category_id=category_id,
        assigned_admin_id=complaint.assigned_admin_id,
        status=complaint.status,
    )


def assign_complaint_admin(
    db: Session,
    *,
    complaint_id: uuid.UUID,
    admin_id: uuid.UUID,
    changed_by_admin_id: uuid.UUID,
) -> ComplaintAssignmentResponse:
    """Assign or reassign a complaint to an eligible department Admin."""
    lock_complaint_routing_operations(db)
    complaint = db.scalar(
        select(Complaint)
        .where(Complaint.id == complaint_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if complaint is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Complaint not found",
        )
    if complaint.department_id is None or complaint.category_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Complaint must be classified before it can be assigned",
        )
    if complaint.status not in CLASSIFIABLE_COMPLAINT_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Complaint cannot be assigned in its current status",
        )

    department = db.scalar(
        select(Department)
        .where(Department.id == complaint.department_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if department is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Complaint department no longer exists",
        )
    if not department.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot assign a complaint in an inactive department",
        )

    target_admin = db.scalar(
        select(Admin)
        .where(Admin.id == admin_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if target_admin is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Admin not found",
        )
    if target_admin.role is not AdminRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Only regular Admin accounts can be assigned complaints",
        )
    if not target_admin.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Inactive Admin accounts cannot be assigned complaints",
        )

    membership = db.scalar(
        select(DepartmentMembership)
        .where(
            DepartmentMembership.department_id == complaint.department_id,
            DepartmentMembership.admin_id == admin_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if membership is None or not membership.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "The Admin must have an active membership in the "
                "complaint department"
            ),
        )

    if complaint.assigned_admin_id == admin_id:
        return ComplaintAssignmentResponse(
            id=complaint.id,
            complaint_number=complaint.complaint_number or str(complaint.id),
            department_id=complaint.department_id,
            category_id=complaint.category_id,
            assigned_admin_id=admin_id,
            status=complaint.status,
        )

    previous_admin_id = complaint.assigned_admin_id
    history = ComplaintRoutingHistory(
        complaint_id=complaint.id,
        old_department_id=complaint.department_id,
        new_department_id=complaint.department_id,
        old_category_id=complaint.category_id,
        new_category_id=complaint.category_id,
        old_assigned_admin_id=previous_admin_id,
        new_assigned_admin_id=admin_id,
        changed_by_admin_id=changed_by_admin_id,
        assignment_source=AssignmentSource.MANUAL,
    )
    complaint.assigned_admin_id = admin_id
    try:
        db.add(history)
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(complaint)
    return ComplaintAssignmentResponse(
        id=complaint.id,
        complaint_number=complaint.complaint_number or str(complaint.id),
        department_id=complaint.department_id,
        category_id=complaint.category_id,
        assigned_admin_id=complaint.assigned_admin_id,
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


async def get_complaint_media_data(
    db: Session,
    *,
    message_id: uuid.UUID,
    access_scope: ComplaintAccessScope,
) -> tuple[bytes | Path, str | None]:
    """Resolve authorized complaint media from Supabase or legacy local storage."""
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

    if msg.media_storage_key.startswith("whatsapp/"):
        try:
            downloaded = await get_supabase_storage_service().download(
                msg.media_storage_key
            )
        except SupabaseStorageHTTPError as err:
            if err.status_code == 404:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Attachment file not found",
                ) from None
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Attachment storage is unavailable",
            ) from None
        except SupabaseStorageError:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Attachment storage is unavailable",
            ) from None

        if downloaded.content is None:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Attachment storage is unavailable",
            )
        return downloaded.content, msg.media_mime_type

    base_dir = get_settings().media_storage_dir.resolve()
    target_path = (base_dir / msg.media_storage_key).resolve()
    if not target_path.is_relative_to(base_dir) or not target_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attachment file not found",
        )
    return target_path, msg.media_mime_type
