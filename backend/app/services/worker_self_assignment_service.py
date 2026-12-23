import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.complaint import Complaint
from app.models.complaint_category import ComplaintCategory
from app.models.complaint_message import ComplaintMessage
from app.models.department import Department
from app.models.worker import Worker
from app.models.worker_assignment import (
    WorkerAssignment,
    WorkerAssignmentStatus,
)
from app.schemas.worker_self_assignments import (
    WorkerSelfAssignmentListResponse,
    WorkerSelfAssignmentResponse,
)
from app.services.complaint_processing_service import (
    get_complaint_status_summaries,
)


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
        db.flush()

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
