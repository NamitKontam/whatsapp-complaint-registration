import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.admin import Admin, AdminRole
from app.models.complaint import Complaint, ComplaintStatus
from app.models.department import Department
from app.models.worker import Worker
from app.models.worker_assignment import (
    WorkerAssignment,
    WorkerAssignmentStatus,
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

_CURRENT_ASSIGNMENT_INDEX = "uq_worker_assignments_current_complaint"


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


def _assignment_response(row) -> WorkerAssignmentResponse:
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
        created_at=assignment.created_at,
        updated_at=assignment.updated_at,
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
    if admin.role is not AdminRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Department Admins can review Worker assignments",
        )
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
        items=[_assignment_response(row) for row in rows],
        total=len(rows),
    )


def request_worker_assignment_rework(
    db: Session,
    *,
    complaint_id: uuid.UUID,
    assignment_id: uuid.UUID,
    admin: Admin,
) -> WorkerAssignmentResponse:
    if admin.role is not AdminRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Department Admins can review Worker submissions",
        )
    access_scope = get_complaint_access_scope(db, admin)
    _load_authorized_complaint(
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
    if assignment.status is not WorkerAssignmentStatus.ISSUE_REPORTED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only reported Worker issues can be sent for rework",
        )

    assignment.status = WorkerAssignmentStatus.NEEDS_REWORK
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    row = db.execute(
        _assignment_response_query().where(WorkerAssignment.id == assignment_id)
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
