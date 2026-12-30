import hashlib
import ipaddress
import logging
import uuid
import hashlib
from urllib.parse import urlsplit
from fastapi import UploadFile

from fastapi import HTTPException, status
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.admin_validation import normalize_admin_email
from app.core.config import get_settings
from app.models.admin import Admin, AdminRole
from app.models.complaint import Complaint
from app.models.complaint_category import ComplaintCategory
from app.models.complaint_message import ComplaintMessage
from app.models.department import Department
from app.models.department_membership import DepartmentMembership
from app.models.worker import Worker
from app.models.worker_assignment import (
    WorkerAssignment,
    WorkerAssignmentStatus,
)
from app.models.worker_assignment_action_event import (
    WorkerAssignmentActionEvent,
)
from app.models.worker_assignment_attachment import WorkerAssignmentAttachment
from app.schemas.worker_assignment_attachments import (
    WorkerAssignmentAttachmentResponse,
)
from app.schemas.worker_self_assignments import (
    WorkerSelfAssignmentListResponse,
    WorkerSelfAssignmentResponse,
    WorkerAssignmentActionEventResponse,
)
from app.services.worker_assignment_attachment_service import (
    MAX_WORKER_ATTACHMENT_SIZE_BYTES,
    _detect_attachment_mime_type,
    _MIME_TYPE_EXTENSIONS,
    _original_filename,
)
from app.services.supabase_storage_service import (
    SupabaseStorageError,
    SupabaseStorageHTTPError,
    get_supabase_storage_service,
)
from app.services.complaint_processing_service import (
    get_complaint_status_summaries,
)
from app.services.email_outbox_service import enqueue_email

logger = logging.getLogger(__name__)
_EMAIL_ADAPTER = TypeAdapter(EmailStr)


def build_admin_complaint_url(
    complaint_id: uuid.UUID,
) -> str | None:
    settings = get_settings()
    configured_value = getattr(
        settings,
        "admin_portal_entry_url",
        None,
    )
    if not isinstance(configured_value, str):
        return None

    configured_value = configured_value.strip()
    if not configured_value:
        return None
    if (
        "\\" in configured_value
        or "?" in configured_value
        or "#" in configured_value
    ):
        logger.warning(
            "Skipping Admin complaint link because the configured "
            "Admin portal URL is invalid."
        )
        return None

    try:
        parsed = urlsplit(configured_value)
        hostname = parsed.hostname
        port = parsed.port
    except (TypeError, ValueError):
        logger.warning(
            "Skipping Admin complaint link because the configured "
            "Admin portal URL is invalid."
        )
        return None

    scheme = parsed.scheme.lower()
    app_env = getattr(settings, "app_env", "development")
    authority = parsed.netloc
    if authority.endswith(":"):
        logger.warning(
            "Skipping Admin complaint link because the configured "
            "Admin portal URL is invalid."
        )
        return None
    if (
        scheme not in {"http", "https"}
        or not parsed.netloc
        or hostname is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or (app_env in {"production", "prod"} and scheme != "https")
    ):
        logger.warning(
            "Skipping Admin complaint link because the configured "
            "Admin portal URL is invalid."
        )
        return None

    if any(character.isspace() for character in hostname):
        logger.warning(
            "Skipping Admin complaint link because the configured "
            "Admin portal URL is invalid."
        )
        return None

    if port is not None and not 1 <= port <= 65535:
        logger.warning(
            "Skipping Admin complaint link because the configured "
            "Admin portal URL is invalid."
        )
        return None

    normalized_host = hostname.lower()
    if ":" in normalized_host:
        try:
            ipaddress.IPv6Address(normalized_host)
        except ipaddress.AddressValueError:
            logger.warning(
                "Skipping Admin complaint link because the configured "
                "Admin portal URL is invalid."
            )
            return None
    else:
        try:
            ipaddress.IPv4Address(normalized_host)
        except ipaddress.AddressValueError:
            labels = normalized_host.split(".")
            if (
                not normalized_host
                or len(normalized_host) > 253
                or any(
                    not label
                    or len(label) > 63
                    or not label[0].isalnum()
                    or not label[-1].isalnum()
                    or not all(character.isalnum() or character == "-" for character in label)
                    for label in labels
                )
            ):
                logger.warning(
                    "Skipping Admin complaint link because the configured "
                    "Admin portal URL is invalid."
                )
                return None

    if ":" in normalized_host:
        normalized_host = f"[{normalized_host}]"
    origin = f"{scheme}://{normalized_host}"
    if port is not None:
        origin = f"{origin}:{port}"

    return f"{origin}/complaints/{complaint_id}"


def _worker_assignment_query():
    return (
        select(
            WorkerAssignment,
            Complaint,
            ComplaintCategory.name,
            Department.name,
        )
        .join(Complaint, Complaint.id == WorkerAssignment.complaint_id)
        .outerjoin(
            ComplaintCategory,
            ComplaintCategory.id == Complaint.category_id,
        )
        .join(
            Department,
            Department.id == WorkerAssignment.department_id,
        )
    )


def _action_events_for_assignments(
        db: Session,
        assignment_ids: set[uuid.UUID],
) -> dict[uuid.UUID, list[WorkerAssignmentActionEventResponse]]:
        if not assignment_ids:
            return {}

        events = db.scalars(
            select(WorkerAssignmentActionEvent)
            .where(
                WorkerAssignmentActionEvent.assignment_id.in_(assignment_ids)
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
        attachments_by_event: dict[
            uuid.UUID,
            list[WorkerAssignmentAttachmentResponse],
        ] = {}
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

        events_by_assignment: dict[
            uuid.UUID,
            list[WorkerAssignmentActionEventResponse],
        ] = {}
        for event in events:
            events_by_assignment.setdefault(
                event.assignment_id,
                [],
            ).append(
                WorkerAssignmentActionEventResponse(
                    id=event.id,
                    action_type=event.action_type,
                    comments=event.comments,
                    occurred_at=event.occurred_at,
                    worker_id=event.worker_id,
                    attachments=attachments_by_event.get(event.id, []),
                )
            )
        return events_by_assignment


def _assignment_responses(
    db: Session,
    rows: list[tuple],
) -> list[WorkerSelfAssignmentResponse]:
    if not rows:
        return []

    complaints = [row[1] for row in rows]
    summaries = get_complaint_status_summaries(db, complaints)
    descriptions = {
        summary.complaint_id: summary.description
        for summary in summaries
    }

    complaint_ids = {complaint.id for complaint in complaints}
    location_rows = db.execute(
        select(
            ComplaintMessage.complaint_id,
            ComplaintMessage.location_name,
            ComplaintMessage.location_address,
        )
        .where(
            ComplaintMessage.complaint_id.in_(complaint_ids),
            or_(
                func.nullif(
                    func.btrim(ComplaintMessage.location_name),
                    "",
                ).is_not(None),
                func.nullif(
                    func.btrim(ComplaintMessage.location_address),
                    "",
                ).is_not(None),
            ),
        )
        .order_by(
            ComplaintMessage.created_at.desc(),
            ComplaintMessage.id.desc(),
        )
    ).all()
    locations = {}
    for complaint_id, name, address in location_rows:
        locations.setdefault(complaint_id, (name, address))

    events_by_assignment = _action_events_for_assignments(
        db,
        {assignment.id for assignment, _, _, _ in rows},
    )

    responses = []
    for assignment, complaint, category_name, department_name in rows:
        location_name, location_address = locations.get(
            complaint.id,
            (None, None),
        )
        responses.append(
            WorkerSelfAssignmentResponse(
                id=assignment.id,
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
                complaint_id=complaint.id,
                complaint_description=descriptions[complaint.id],
                complaint_category=category_name,
                complaint_status=complaint.status,
                department_id=assignment.department_id,
                department_name=department_name,
                location_name=location_name,
                location_address=location_address,
                action_events=events_by_assignment.get(
                    assignment.id,
                    [],
                ),
            )
        )
    return responses


def list_worker_self_assignments(
    db: Session,
    *,
    worker_id: uuid.UUID,
    page: int,
    page_size: int,
    assignment_status: WorkerAssignmentStatus | None,
    is_current: bool | None,
) -> WorkerSelfAssignmentListResponse:
    filters = [WorkerAssignment.worker_id == worker_id]
    if assignment_status is not None:
        filters.append(WorkerAssignment.status == assignment_status)
    if is_current is not None:
        filters.append(WorkerAssignment.is_current.is_(is_current))

    total = db.scalar(
        select(func.count(WorkerAssignment.id)).where(*filters)
    ) or 0
    rows = db.execute(
        _worker_assignment_query()
        .where(*filters)
        .order_by(
            WorkerAssignment.assigned_at.desc(),
            WorkerAssignment.id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return WorkerSelfAssignmentListResponse(
        items=_assignment_responses(db, rows),
        total=int(total),
        page=page,
        page_size=page_size,
    )


def get_worker_self_assignment(
    db: Session,
    *,
    worker_id: uuid.UUID,
    assignment_id: uuid.UUID,
) -> WorkerSelfAssignmentResponse:
    row = db.execute(
        _worker_assignment_query().where(
            WorkerAssignment.id == assignment_id,
            WorkerAssignment.worker_id == worker_id,
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Worker assignment not found",
        )
    return _assignment_responses(db, [row])[0]


def _abort_transition(
    *,
    status_code: int,
    detail: str,
) -> None:
    raise HTTPException(status_code=status_code, detail=detail)


def _resolve_responsible_admin(
    db: Session,
    *,
    assignment: WorkerAssignment,
    event_label: str,
) -> tuple[Complaint, Admin] | None:
    complaint = db.scalar(
        select(Complaint)
        .where(Complaint.id == assignment.complaint_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if complaint is None:
        logger.info(
            "Skipped Worker %s email: complaint could not be resolved "
            "for assignment_id=%s",
            event_label,
            assignment.id,
        )
        return
    if complaint.assigned_admin_id is None:
        logger.info(
            "Skipped Worker %s email: complaint has no assigned "
            "Department Admin: complaint_id=%s assignment_id=%s",
            event_label,
            complaint.id,
            assignment.id,
        )
        return
    if complaint.department_id is None:
        logger.info(
            "Skipped Worker %s email: complaint has no department "
            "for complaint_id=%s assignment_id=%s",
            event_label,
            complaint.id,
            assignment.id,
        )
        return

    department = db.scalar(
        select(Department)
        .where(Department.id == complaint.department_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if department is None:
        logger.info(
            "Skipped Worker %s email: complaint department could not "
            "be resolved: complaint_id=%s assignment_id=%s",
            event_label,
            complaint.id,
            assignment.id,
        )
        return
    if not department.is_active:
        logger.info(
            "Skipped Worker %s email: complaint department is inactive "
            "for complaint_id=%s assignment_id=%s",
            event_label,
            complaint.id,
            assignment.id,
        )
        return

    responsible_admin = db.scalar(
        select(Admin)
        .where(Admin.id == complaint.assigned_admin_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if responsible_admin is None:
        logger.info(
            "Skipped Worker %s email: responsible Admin could not be "
            "resolved: complaint_id=%s assignment_id=%s",
            event_label,
            complaint.id,
            assignment.id,
        )
        return
    if not responsible_admin.is_active:
        logger.info(
            "Skipped Worker %s email: responsible Admin is inactive "
            "for complaint_id=%s assignment_id=%s",
            event_label,
            complaint.id,
            assignment.id,
        )
        return
    if responsible_admin.role is not AdminRole.ADMIN:
        logger.info(
            "Skipped Worker %s email: responsible account is not a "
            "Department Admin: complaint_id=%s assignment_id=%s",
            event_label,
            complaint.id,
            assignment.id,
        )
        return

    membership = db.scalar(
        select(DepartmentMembership.id)
        .where(
            DepartmentMembership.department_id == complaint.department_id,
            DepartmentMembership.admin_id == responsible_admin.id,
            DepartmentMembership.is_active.is_(True),
        )
        .with_for_update()
    )
    if membership is None:
        logger.info(
            "Skipped Worker %s email: responsible Admin has no active "
            "Department Membership: complaint_id=%s assignment_id=%s",
            event_label,
            complaint.id,
            assignment.id,
        )
        return

    if not responsible_admin.email:
        logger.info(
            "Skipped Worker %s email: responsible Admin has no email "
            "for complaint_id=%s assignment_id=%s",
            event_label,
            complaint.id,
            assignment.id,
        )
        return

    normalized_email = normalize_admin_email(responsible_admin.email)
    try:
        str(_EMAIL_ADAPTER.validate_python(normalized_email))
    except ValidationError:
        logger.info(
            "Skipped Worker %s email: responsible Admin email is "
            "invalid for complaint_id=%s assignment_id=%s",
            event_label,
            complaint.id,
            assignment.id,
        )
        return

    return complaint, responsible_admin


def _enqueue_issue_report_notification(
    db: Session,
    *,
    assignment: WorkerAssignment,
) -> None:
    resolved = _resolve_responsible_admin(
        db,
        assignment=assignment,
        event_label="issue-report",
    )
    if resolved is None:
        return
    complaint, responsible_admin = resolved

    issue_reported_at = assignment.issue_reported_at
    if issue_reported_at is None:
        logger.info(
            "Skipped Worker issue-report email: issue-report timestamp is "
            "missing for complaint_id=%s assignment_id=%s",
            complaint.id,
            assignment.id,
        )
        return
    normalized_description = (assignment.issue_description or "").strip()
    description_hash = hashlib.sha256(
        normalized_description.encode("utf-8")
    ).hexdigest()
    persisted_timestamp = issue_reported_at.isoformat(
        timespec="microseconds"
    )
    idempotency_key = (
        f"worker_issue_reported:{assignment.id}:"
        f"{persisted_timestamp}:{description_hash}"
    )
    complaint_reference = complaint.complaint_number or str(complaint.id)
    subject = f"Worker reported an issue: {complaint_reference}"
    body = (
        f"Complaint {complaint_reference} requires Admin attention.\n\n"
        f"Worker-reported issue:\n{normalized_description}"
    )
    admin_complaint_url = build_admin_complaint_url(complaint.id)
    if admin_complaint_url is not None:
        body = f"{body}\n\nView complaint: {admin_complaint_url}"
    valid_email = str(
        _EMAIL_ADAPTER.validate_python(
            normalize_admin_email(responsible_admin.email)
        )
    )
    enqueue_email(
        db,
        idempotency_key=idempotency_key,
        recipient=valid_email,
        subject=subject,
        body=body,
    )


def _enqueue_completion_notification(
    db: Session,
    *,
    assignment: WorkerAssignment,
) -> None:
    resolved = _resolve_responsible_admin(
        db,
        assignment=assignment,
        event_label="completion",
    )
    if resolved is None:
        return
    complaint, responsible_admin = resolved

    completed_at = assignment.completed_at
    if completed_at is None:
        logger.info(
            "Skipped Worker completion email: completion timestamp is missing "
            "for complaint_id=%s assignment_id=%s",
            complaint.id,
            assignment.id,
        )
        return

    complaint_reference = complaint.complaint_number or str(complaint.id)
    persisted_timestamp = completed_at.isoformat(timespec="microseconds")
    idempotency_key = (
        f"worker_completion:{assignment.id}:{persisted_timestamp}"
    )
    valid_email = str(
        _EMAIL_ADAPTER.validate_python(
            normalize_admin_email(responsible_admin.email)
        )
    )
    body = (
        f"Complaint {complaint_reference} has been completed by the "
        "Worker and is awaiting Admin review."
    )
    admin_complaint_url = build_admin_complaint_url(complaint.id)
    if admin_complaint_url is not None:
        body = f"{body}\n\nView complaint: {admin_complaint_url}"
    enqueue_email(
        db,
        idempotency_key=idempotency_key,
        recipient=valid_email,
        subject=f"Worker submission awaiting review: {complaint_reference}",
        body=body,
    )


def _transition_worker_assignment(
    db: Session,
    *,
    worker_id: uuid.UUID,
    expected_token_version: int,
    assignment_id: uuid.UUID,
    allowed_statuses: set[WorkerAssignmentStatus],
    target_status: WorkerAssignmentStatus,
    timestamp_field: str,
    issue_description: str | None = None,
) -> WorkerSelfAssignmentResponse:
    try:
        worker = db.scalar(
            select(Worker)
            .where(Worker.id == worker_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            worker is None
            or not worker.is_active
            or worker.token_version != expected_token_version
        ):
            _abort_transition(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired authentication credentials",
            )

        assignment = db.scalar(
            select(WorkerAssignment)
            .where(
                WorkerAssignment.id == assignment_id,
                WorkerAssignment.worker_id == worker_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if assignment is None:
            _abort_transition(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Worker assignment not found",
            )
        if not assignment.is_current:
            _abort_transition(
                status_code=status.HTTP_409_CONFLICT,
                detail="Historical worker assignments cannot be changed",
            )
        if assignment.status not in allowed_statuses:
            _abort_transition(
                status_code=status.HTTP_409_CONFLICT,
                detail="Worker assignment cannot transition from its current status",
            )

        if issue_description is not None:
            normalized_description = issue_description.strip()
            if not normalized_description or len(normalized_description) > 500:
                _abort_transition(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Issue description must contain 1 to 500 characters",
                )
            assignment.issue_description = normalized_description

        changed_at = db.scalar(select(func.now()))
        assignment.status = target_status
        setattr(assignment, timestamp_field, changed_at)
        if target_status is WorkerAssignmentStatus.ISSUE_REPORTED:
            _enqueue_issue_report_notification(
                db,
                assignment=assignment,
            )
        elif target_status is WorkerAssignmentStatus.WORK_COMPLETED:
            _enqueue_completion_notification(
                db,
                assignment=assignment,
            )

        row = db.execute(
            _worker_assignment_query().where(
                WorkerAssignment.id == assignment_id,
                WorkerAssignment.worker_id == worker_id,
            )
        ).one()
        response = _assignment_responses(db, [row])[0]
        db.commit()
        return response
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise


def accept_worker_assignment(
    db: Session,
    *,
    worker_id: uuid.UUID,
    expected_token_version: int,
    assignment_id: uuid.UUID,
) -> WorkerSelfAssignmentResponse:
    return _transition_worker_assignment(
        db,
        worker_id=worker_id,
        expected_token_version=expected_token_version,
        assignment_id=assignment_id,
        allowed_statuses={WorkerAssignmentStatus.ASSIGNED},
        target_status=WorkerAssignmentStatus.ACCEPTED,
        timestamp_field="accepted_at",
    )


def start_worker_assignment(
    db: Session,
    *,
    worker_id: uuid.UUID,
    expected_token_version: int,
    assignment_id: uuid.UUID,
) -> WorkerSelfAssignmentResponse:
    return _transition_worker_assignment(
        db,
        worker_id=worker_id,
        expected_token_version=expected_token_version,
        assignment_id=assignment_id,
        allowed_statuses={
            WorkerAssignmentStatus.ACCEPTED,
            WorkerAssignmentStatus.NEEDS_REWORK,
        },
        target_status=WorkerAssignmentStatus.IN_PROGRESS,
        timestamp_field="started_at",
    )


def complete_worker_assignment(
    db: Session,
    *,
    worker_id: uuid.UUID,
    expected_token_version: int,
    assignment_id: uuid.UUID,
) -> WorkerSelfAssignmentResponse:
    return _transition_worker_assignment(
        db,
        worker_id=worker_id,
        expected_token_version=expected_token_version,
        assignment_id=assignment_id,
        allowed_statuses={WorkerAssignmentStatus.IN_PROGRESS},
        target_status=WorkerAssignmentStatus.WORK_COMPLETED,
        timestamp_field="completed_at",
    )


async def submit_worker_action(
    db: Session,
    *,
    worker_id: uuid.UUID,
    expected_token_version: int,
    assignment_id: uuid.UUID,
    action_type: WorkerAssignmentStatus,
    comments: str,
    files: list[UploadFile],
) -> WorkerSelfAssignmentResponse:
    normalized_comments = comments.strip()
    if len(normalized_comments) > 500:
        _abort_transition(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Comments must contain 500 characters or fewer",
        )
    if not normalized_comments and not files:
        _abort_transition(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Provide comments or at least one attachment",
        )

    uploaded_keys: list[str] = []
    uploaded_attachments: list[tuple[WorkerAssignmentAttachment, bytes, str]] = []
    try:
        worker = db.scalar(
            select(Worker)
            .where(Worker.id == worker_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            worker is None
            or not worker.is_active
            or worker.token_version != expected_token_version
        ):
            _abort_transition(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired authentication credentials",
            )

        assignment = db.scalar(
            select(WorkerAssignment)
            .where(
                WorkerAssignment.id == assignment_id,
                WorkerAssignment.worker_id == worker_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if assignment is None:
            _abort_transition(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Worker assignment not found",
            )
        if not assignment.is_current:
            _abort_transition(
                status_code=status.HTTP_409_CONFLICT,
                detail="Historical worker assignments cannot be changed",
            )

        if action_type is WorkerAssignmentStatus.WORK_COMPLETED:
            if assignment.status is not WorkerAssignmentStatus.IN_PROGRESS:
                _abort_transition(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Worker assignment cannot transition from its current status",
                )
        elif action_type is WorkerAssignmentStatus.ISSUE_REPORTED:
            if assignment.status not in {
                WorkerAssignmentStatus.ASSIGNED,
                WorkerAssignmentStatus.ACCEPTED,
                WorkerAssignmentStatus.IN_PROGRESS,
            }:
                _abort_transition(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Worker assignment cannot transition from its current status",
                )
        else:
            _abort_transition(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Unsupported Worker assignment action",
            )

        event = WorkerAssignmentActionEvent(
            assignment_id=assignment.id,
            worker_id=worker.id,
            action_type=action_type,
            comments=normalized_comments or None,
        )
        db.add(event)
        db.flush()

        storage = get_supabase_storage_service()
        for file in files:
            original_filename = _original_filename(file.filename)
            content = await file.read(MAX_WORKER_ATTACHMENT_SIZE_BYTES + 1)
            if len(content) > MAX_WORKER_ATTACHMENT_SIZE_BYTES:
                _abort_transition(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail="Attachments must be 10 MB or smaller",
                )
            if not content:
                _abort_transition(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="The attachment file is empty",
                )
            mime_type = _detect_attachment_mime_type(content)
            if mime_type is None:
                _abort_transition(
                    status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                    detail="Only PDF, JPEG, PNG, and WebP attachments are supported",
                )

            storage_key = (
                f"worker/{assignment.id}/{event.id}/{uuid.uuid4().hex}"
                f"{_MIME_TYPE_EXTENSIONS[mime_type]}"
            )
            try:
                upload_result = await storage.upload(
                    storage_key,
                    content,
                    content_type=mime_type,
                )
            except (SupabaseStorageHTTPError, SupabaseStorageError):
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Attachment storage is unavailable",
                )
            uploaded_keys.append(upload_result.storage_key)
            attachment = WorkerAssignmentAttachment(
                assignment_id=assignment.id,
                action_event_id=event.id,
                storage_key=upload_result.storage_key,
                original_filename=original_filename,
                mime_type=mime_type,
                file_size_bytes=len(content),
                uploader_worker_id=worker.id,
            )
            db.add(attachment)
            uploaded_attachments.append((attachment, content, mime_type))

        changed_at = db.scalar(select(func.now()))
        assignment.status = action_type
        if action_type is WorkerAssignmentStatus.WORK_COMPLETED:
            assignment.completed_at = changed_at
        else:
            assignment.issue_description = normalized_comments or None
            assignment.issue_reported_at = changed_at

        db.flush()
        if action_type is WorkerAssignmentStatus.ISSUE_REPORTED:
            _enqueue_issue_report_notification(
                db,
                assignment=assignment,
            )
        else:
            _enqueue_completion_notification(
                db,
                assignment=assignment,
            )

        row = db.execute(
            _worker_assignment_query().where(
                WorkerAssignment.id == assignment_id,
                WorkerAssignment.worker_id == worker_id,
            )
        ).one()
        response = _assignment_responses(db, [row])[0]
        db.commit()
        return response
    except HTTPException:
        db.rollback()
        for storage_key in uploaded_keys:
            try:
                await get_supabase_storage_service().delete(storage_key)
            except Exception:
                logger.exception(
                    "Worker action attachment cleanup failed: "
                    "assignment_id=%s worker_id=%s",
                    assignment_id,
                    worker_id,
                )
        raise
    except Exception:
        db.rollback()
        for storage_key in uploaded_keys:
            try:
                await get_supabase_storage_service().delete(storage_key)
            except Exception:
                logger.exception(
                    "Worker action attachment cleanup failed: "
                    "assignment_id=%s worker_id=%s",
                    assignment_id,
                    worker_id,
                )
        raise


def report_worker_assignment_issue(
    db: Session,
    *,
    worker_id: uuid.UUID,
    expected_token_version: int,
    assignment_id: uuid.UUID,
    description: str,
) -> WorkerSelfAssignmentResponse:
    return _transition_worker_assignment(
        db,
        worker_id=worker_id,
        expected_token_version=expected_token_version,
        assignment_id=assignment_id,
        allowed_statuses={
            WorkerAssignmentStatus.ASSIGNED,
            WorkerAssignmentStatus.ACCEPTED,
            WorkerAssignmentStatus.IN_PROGRESS,
        },
        target_status=WorkerAssignmentStatus.ISSUE_REPORTED,
        timestamp_field="issue_reported_at",
        issue_description=description,
    )
