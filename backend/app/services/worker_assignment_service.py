import hashlib
import logging
import uuid
from urllib.parse import urlsplit

from fastapi import HTTPException, status
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.admin import Admin, AdminRole
from app.models.complaint import Complaint, ComplaintStatus
from app.models.department import Department
from app.models.worker import Worker
from app.models.worker_assignment import (
    WorkerAssignment,
    WorkerAssignmentStatus,
)
from app.models.worker_assignment_attachment import WorkerAssignmentAttachment
from app.models.worker_assignment_action_event import (
    WorkerAssignmentActionEvent,
)
from app.schemas.worker_assignment_attachments import (
    WorkerAssignmentAttachmentResponse,
)
from app.schemas.worker_assignments import (
    WorkerAssignmentHistoryResponse,
    WorkerAssignmentListResponse,
    WorkerAssignmentResponse,
)
from app.services.complaint_access_service import (
    ComplaintAccessScope,
    get_complaint_access_scope,
)
from app.services.email_outbox_service import enqueue_email
from app.services.supabase_storage_service import (
    SupabaseStorageError,
    SupabaseStorageHTTPError,
    get_supabase_storage_service,
)

_CURRENT_ASSIGNMENT_INDEX = "uq_worker_assignments_current_complaint"
_ASSIGNMENT_NOTIFICATION_EVENT = "worker_assignment_created"
_REWORK_NOTIFICATION_EVENT = "worker_assignment_rework_requested"

logger = logging.getLogger(__name__)
_EMAIL_ADAPTER = TypeAdapter(EmailStr)


def _worker_assignment_detail_url(assignment_id: uuid.UUID) -> str:
    settings = get_settings()
    portal_url = settings.worker_portal_entry_url
    if portal_url is None:
        return ""

    parsed = urlsplit(str(portal_url))
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}/worker/assignments/{assignment_id}"


def _enqueue_assignment_notification(
    db: Session,
    *,
    assignment: WorkerAssignment,
    complaint: Complaint,
    worker: Worker,
) -> None:
    if not worker.email:
        logger.info(
            "Skipped Worker assignment email notification: Worker has no email "
            "address: worker_id=%s assignment_id=%s",
            worker.id,
            assignment.id,
        )
        return

    detail_url = _worker_assignment_detail_url(assignment.id)
    if not detail_url:
        logger.info(
            "Skipped Worker assignment email notification: Worker Portal "
            "entry URL is not configured: worker_id=%s assignment_id=%s",
            worker.id,
            assignment.id,
        )
        return

    complaint_reference = complaint.complaint_number or str(complaint.id)
    subject = f"Complaint assigned: {complaint_reference}"
    body = (
        f"Complaint {complaint_reference} has been assigned to you.\n\n"
        f"View the assignment: {detail_url}"
    )
    enqueue_email(
        db,
        idempotency_key=(
            f"{_ASSIGNMENT_NOTIFICATION_EVENT}:{assignment.id}"
        ),
        recipient=worker.email,
        subject=subject,
        body=body,
    )


def _enqueue_rework_notification(
    db: Session,
    *,
    assignment: WorkerAssignment,
    complaint: Complaint,
    worker: Worker,
    rework_reason: str,
) -> None:
    if not worker.email or not worker.email.strip():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The selected Worker does not have an email address",
        )

    try:
        valid_email = str(
            _EMAIL_ADAPTER.validate_python(worker.email.strip())
        )
    except ValidationError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The selected Worker has an invalid email address",
        ) from None

    detail_url = _worker_assignment_detail_url(assignment.id)
    if not detail_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Worker Portal URL is not configured",
        )

    requested_at = assignment.rework_requested_at
    if requested_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Rework request timestamp is missing",
        )

    reason_hash = hashlib.sha256(
        rework_reason.encode("utf-8")
    ).hexdigest()
    persisted_timestamp = requested_at.isoformat(timespec="microseconds")
    complaint_reference = complaint.complaint_number or str(complaint.id)
    enqueue_email(
        db,
        idempotency_key=(
            f"{_REWORK_NOTIFICATION_EVENT}:{assignment.id}:"
            f"{persisted_timestamp}:{reason_hash}"
        ),
        recipient=valid_email,
        subject=f"Rework requested: {complaint_reference}",
        body=(
            f"Rework has been requested for complaint "
            f"{complaint_reference}.\n\n"
            f"Rework reason:\n{rework_reason}\n\n"
            f"View the assignment: {detail_url}"
        ),
    )


def _assignment_response_query():
    return (
        select(
            WorkerAssignment,
            Worker.name.label("worker_name"),
            Worker.phone_number.label("worker_phone_number"),
            WorkerAssignment.department_id.label("department_id"),
            Department.name.label("department_name"),
            Admin.name.label("assigned_by_admin_name"),
        )
        .join(Worker, Worker.id == WorkerAssignment.worker_id)
        .join(Department, Department.id == WorkerAssignment.department_id)
        .join(Admin, Admin.id == WorkerAssignment.assigned_by_admin_id)
    )


def _action_events_for_admin_assignment(
    db: Session,
    assignment_id: uuid.UUID,
) -> list:
    events = db.scalars(
        select(WorkerAssignmentActionEvent)
        .where(
            WorkerAssignmentActionEvent.assignment_id == assignment_id
        )
        .order_by(
            WorkerAssignmentActionEvent.occurred_at.asc(),
            WorkerAssignmentActionEvent.id.asc(),
        )
    ).all()
    event_ids = {event.id for event in events}
    attachments = (
        db.scalars(
            select(WorkerAssignmentAttachment)
            .where(
                WorkerAssignmentAttachment.action_event_id.in_(event_ids)
            )
            .order_by(
                WorkerAssignmentAttachment.created_at.asc(),
                WorkerAssignmentAttachment.id.asc(),
            )
        ).all()
        if event_ids
        else []
    )
    attachments_by_event = {}
    for attachment in attachments:
        attachments_by_event.setdefault(
            attachment.action_event_id,
            [],
        ).append(
            WorkerAssignmentAttachmentResponse(
                id=attachment.id,
                assignment_id=attachment.assignment_id,
                original_filename=attachment.original_filename,
                mime_type=attachment.mime_type,
                file_size_bytes=attachment.file_size_bytes,
                uploader_worker_id=attachment.uploader_worker_id,
                action_event_id=attachment.action_event_id,
                created_at=attachment.created_at,
            )
        )
    from app.schemas.worker_assignments import (
        WorkerAssignmentActionEventResponse,
    )
    return [
        WorkerAssignmentActionEventResponse(
            id=event.id,
            action_type=event.action_type,
            comments=event.comments,
            occurred_at=event.occurred_at,
            worker_id=event.worker_id,
            attachments=attachments_by_event.get(event.id, []),
        )
        for event in events
    ]


def _assignment_response(row, action_events=None) -> WorkerAssignmentResponse:
    (
        assignment,
        worker_name,
        worker_phone_number,
        department_id,
        department_name,
        assigned_by_admin_name,
    ) = row
    return WorkerAssignmentResponse(
        id=assignment.id,
        complaint_id=assignment.complaint_id,
        worker_id=assignment.worker_id,
        worker_name=worker_name,
        worker_phone_number=worker_phone_number,
        department_id=department_id,
        department_name=department_name,
        assigned_by_admin_id=assignment.assigned_by_admin_id,
        assigned_by_admin_name=assigned_by_admin_name,
        status=assignment.status,
        is_current=assignment.is_current,
        assigned_at=assignment.assigned_at,
        accepted_at=assignment.accepted_at,
        started_at=assignment.started_at,
        completed_at=assignment.completed_at,
        issue_reported_at=assignment.issue_reported_at,
        issue_description=assignment.issue_description,
        rework_reason=assignment.rework_reason,
        rework_requested_at=assignment.rework_requested_at,
        created_at=assignment.created_at,
        updated_at=assignment.updated_at,
        action_events=action_events or [],
    )


def _load_authorized_complaint(
    db: Session,
    *,
    complaint_id: uuid.UUID,
    access_scope: ComplaintAccessScope,
    lock: bool = False,
) -> Complaint:
    query = access_scope.apply(
        select(Complaint).where(Complaint.id == complaint_id)
    )
    if lock:
        query = query.with_for_update().execution_options(
            populate_existing=True
        )
    complaint = db.scalar(query)
    if complaint is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Complaint not found",
        )
    return complaint


def _raise_assignment_conflict(error: IntegrityError) -> None:
    constraint_name = getattr(
        getattr(error.orig, "diag", None),
        "constraint_name",
        None,
    )
    if constraint_name == _CURRENT_ASSIGNMENT_INDEX:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "A current worker assignment already exists for this complaint"
            ),
        ) from error
    raise error


def assign_worker_to_complaint(
    db: Session,
    *,
    complaint_id: uuid.UUID,
    worker_id: uuid.UUID,
    admin: Admin,
) -> tuple[WorkerAssignmentResponse, bool]:
    if admin.role is not AdminRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Department Admins can assign complaints to Workers",
        )
    access_scope = get_complaint_access_scope(db, admin)
    complaint = _load_authorized_complaint(
        db,
        complaint_id=complaint_id,
        access_scope=access_scope,
        lock=True,
    )
    if complaint.department_id is None or complaint.category_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Complaint must be classified before worker assignment",
        )
    if complaint.status not in {
        ComplaintStatus.SUBMITTED,
        ComplaintStatus.UNDER_REVIEW,
    }:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Complaint cannot be assigned to a worker in its current status",
        )

    worker = db.scalar(
        select(Worker)
        .where(Worker.id == worker_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if worker is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Worker not found",
        )
    if not worker.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Inactive workers cannot be assigned",
        )
    if worker.department_id != complaint.department_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Worker must belong to the complaint department",
        )

    current_assignment = db.scalar(
        select(WorkerAssignment)
        .where(
            WorkerAssignment.complaint_id == complaint.id,
            WorkerAssignment.is_current.is_(True),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        current_assignment is not None
        and current_assignment.worker_id == worker.id
    ):
        row = db.execute(
            _assignment_response_query().where(
                WorkerAssignment.id == current_assignment.id
            )
        ).one()
        return _assignment_response(row), False

    if current_assignment is not None:
        current_assignment.is_current = False

    assignment = WorkerAssignment(
        complaint_id=complaint.id,
        worker_id=worker.id,
        department_id=complaint.department_id,
        assigned_by_admin_id=admin.id,
        status=WorkerAssignmentStatus.ASSIGNED,
        is_current=True,
    )
    try:
        db.add(assignment)
        db.flush()
        _enqueue_assignment_notification(
            db,
            assignment=assignment,
            complaint=complaint,
            worker=worker,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        _raise_assignment_conflict(exc)
    except Exception:
        db.rollback()
        raise

    row = db.execute(
        _assignment_response_query().where(
            WorkerAssignment.id == assignment.id
        )
    ).one()
    return _assignment_response(row), True


def list_complaint_worker_assignments(
    db: Session,
    *,
    complaint_id: uuid.UUID,
    admin: Admin,
) -> WorkerAssignmentHistoryResponse:
    access_scope = get_complaint_access_scope(db, admin)
    _load_authorized_complaint(
        db,
        complaint_id=complaint_id,
        access_scope=access_scope,
    )
    rows = db.execute(
        _assignment_response_query()
        .where(WorkerAssignment.complaint_id == complaint_id)
        .order_by(
            WorkerAssignment.assigned_at.desc(),
            WorkerAssignment.id.desc(),
        )
    ).all()
    return WorkerAssignmentHistoryResponse(
        items=[
            _assignment_response(
                row,
                _action_events_for_admin_assignment(db, row[0].id),
            )
            for row in rows
        ],
        total=len(rows),
    )


def request_worker_assignment_rework(
    db: Session,
    *,
    complaint_id: uuid.UUID,
    assignment_id: uuid.UUID,
    admin: Admin,
    rework_reason: str,
    worker_id: uuid.UUID | None = None,
) -> WorkerAssignmentResponse:
    if admin.role is not AdminRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Department Admins can review Worker submissions",
        )
    access_scope = get_complaint_access_scope(db, admin)
    complaint = _load_authorized_complaint(
        db,
        complaint_id=complaint_id,
        access_scope=access_scope,
        lock=True,
    )
    assignment = db.scalar(
        select(WorkerAssignment)
        .where(
            WorkerAssignment.id == assignment_id,
            WorkerAssignment.complaint_id == complaint_id,
            WorkerAssignment.is_current.is_(True),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Current Worker assignment not found",
        )
    if assignment.status not in {
        WorkerAssignmentStatus.WORK_COMPLETED,
        WorkerAssignmentStatus.ISSUE_REPORTED,
    }:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Only completed work or reported Worker issues "
                "can be sent for rework"
            ),
        )

    normalized_reason = rework_reason.strip()
    if not normalized_reason or len(normalized_reason) > 500:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Rework reason must contain 1 to 500 characters",
        )

    selected_worker_id = worker_id or assignment.worker_id
    selected_worker = db.scalar(
        select(Worker)
        .where(Worker.id == selected_worker_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if selected_worker is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Worker not found",
        )
    if not selected_worker.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Inactive workers cannot be assigned rework",
        )
    if selected_worker.department_id != complaint.department_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Worker must belong to the complaint department",
        )
    if not selected_worker.email or not selected_worker.email.strip():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The selected Worker does not have an email address",
        )
    try:
        str(_EMAIL_ADAPTER.validate_python(selected_worker.email.strip()))
    except ValidationError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The selected Worker has an invalid email address",
        ) from None
    if not _worker_assignment_detail_url(assignment.id):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Worker Portal URL is not configured",
        )

    rework_requested_at = db.scalar(select(func.now()))
    if selected_worker.id == assignment.worker_id:
        target_assignment = assignment
        target_assignment.status = WorkerAssignmentStatus.NEEDS_REWORK
        target_assignment.rework_reason = normalized_reason
        target_assignment.rework_requested_at = rework_requested_at
    else:
        assignment.is_current = False
        target_assignment = None

    try:
        if target_assignment is None:
            db.flush()
            target_assignment = WorkerAssignment(
                complaint_id=complaint.id,
                worker_id=selected_worker.id,
                department_id=complaint.department_id,
                assigned_by_admin_id=admin.id,
                status=WorkerAssignmentStatus.NEEDS_REWORK,
                is_current=True,
                rework_reason=normalized_reason,
                rework_requested_at=rework_requested_at,
            )
            db.add(target_assignment)
            db.flush()
        else:
            db.flush()
        _enqueue_rework_notification(
            db,
            assignment=target_assignment,
            complaint=complaint,
            worker=selected_worker,
            rework_reason=normalized_reason,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        _raise_assignment_conflict(exc)
    except Exception:
        db.rollback()
        raise

    row = db.execute(
        _assignment_response_query().where(
            WorkerAssignment.id == target_assignment.id
        )
    ).one()
    return _assignment_response(row)


def list_worker_assignments(
    db: Session,
    *,
    admin: Admin,
    page: int,
    page_size: int,
    department_id: uuid.UUID | None,
    worker_id: uuid.UUID | None,
    assignment_status: WorkerAssignmentStatus | None,
    is_current: bool | None,
) -> WorkerAssignmentListResponse:
    if admin.role is not AdminRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Department Admins can review Worker assignments",
        )
    access_scope = get_complaint_access_scope(db, admin)
    if department_id is not None:
        department_exists = db.scalar(
            select(Department.id).where(Department.id == department_id)
        )
        if department_exists is None or (
            not access_scope.is_super_admin
            and department_id not in access_scope.department_ids
        ):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Department not found",
            )

    query = _assignment_response_query()
    if not access_scope.is_super_admin:
        query = query.where(
            WorkerAssignment.department_id.in_(
                access_scope.department_ids
            )
        )
    if department_id is not None:
        query = query.where(WorkerAssignment.department_id == department_id)
    if worker_id is not None:
        query = query.where(WorkerAssignment.worker_id == worker_id)
    if assignment_status is not None:
        query = query.where(WorkerAssignment.status == assignment_status)
    if is_current is not None:
        query = query.where(WorkerAssignment.is_current.is_(is_current))

    total = db.scalar(
        select(func.count()).select_from(query.order_by(None).subquery())
    ) or 0
    rows = db.execute(
        query.order_by(
            WorkerAssignment.assigned_at.desc(),
            WorkerAssignment.id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return WorkerAssignmentListResponse(
        items=[_assignment_response(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


def _worker_assignment_attachment_response(
    attachment: WorkerAssignmentAttachment,
) -> WorkerAssignmentAttachmentResponse:
    return WorkerAssignmentAttachmentResponse(
        id=attachment.id,
        assignment_id=attachment.assignment_id,
        original_filename=attachment.original_filename,
        mime_type=attachment.mime_type,
        file_size_bytes=attachment.file_size_bytes,
        uploader_worker_id=attachment.uploader_worker_id,
        action_event_id=attachment.action_event_id,
        created_at=attachment.created_at,
    )


def _authorized_worker_assignment_attachment_query(
    *,
    complaint_id: uuid.UUID,
    assignment_id: uuid.UUID,
    access_scope: ComplaintAccessScope,
):
    return access_scope.apply(
        select(WorkerAssignmentAttachment)
        .join(
            WorkerAssignment,
            WorkerAssignment.id == WorkerAssignmentAttachment.assignment_id,
        )
        .join(Complaint, Complaint.id == WorkerAssignment.complaint_id)
        .where(
            Complaint.id == complaint_id,
            WorkerAssignment.id == assignment_id,
        )
    )


def list_worker_assignment_attachments(
    db: Session,
    *,
    complaint_id: uuid.UUID,
    assignment_id: uuid.UUID,
    admin: Admin,
) -> list[WorkerAssignmentAttachmentResponse]:
    access_scope = get_complaint_access_scope(db, admin)
    assignment_exists = db.scalar(
        access_scope.apply(
            select(WorkerAssignment.id)
            .join(Complaint, Complaint.id == WorkerAssignment.complaint_id)
            .where(
                Complaint.id == complaint_id,
                WorkerAssignment.id == assignment_id,
            )
        )
    )
    if assignment_exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Worker assignment not found",
        )

    attachments = db.scalars(
        _authorized_worker_assignment_attachment_query(
            complaint_id=complaint_id,
            assignment_id=assignment_id,
            access_scope=access_scope,
        ).order_by(
            WorkerAssignmentAttachment.created_at,
            WorkerAssignmentAttachment.id,
        )
    ).all()
    return [
        _worker_assignment_attachment_response(attachment)
        for attachment in attachments
    ]


async def get_worker_assignment_attachment_data(
    db: Session,
    *,
    complaint_id: uuid.UUID,
    assignment_id: uuid.UUID,
    attachment_id: uuid.UUID,
    admin: Admin,
) -> tuple[bytes, str, str]:
    access_scope = get_complaint_access_scope(db, admin)
    attachment = db.scalar(
        _authorized_worker_assignment_attachment_query(
            complaint_id=complaint_id,
            assignment_id=assignment_id,
            access_scope=access_scope,
        ).where(WorkerAssignmentAttachment.id == attachment_id)
    )
    if attachment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attachment not found",
        )

    try:
        downloaded = await get_supabase_storage_service().download(
            attachment.storage_key
        )
    except SupabaseStorageHTTPError as error:
        if error.status_code == status.HTTP_404_NOT_FOUND:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Attachment not found",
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
    return (
        downloaded.content,
        attachment.mime_type,
        attachment.original_filename,
    )
