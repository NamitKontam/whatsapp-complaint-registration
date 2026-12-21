import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.admin import Admin, AdminRole
from app.models.complaint import Complaint, ComplaintStatus
from app.models.complaint_category import ComplaintCategory
from app.models.complaint_routing_history import (
    AssignmentSource,
    ComplaintRoutingHistory,
)
from app.models.department import Department
from app.models.department_category import DepartmentCategory
from app.models.department_membership import DepartmentMembership
from app.schemas.department_management import (
    ComplaintDistributionAssignment,
    ComplaintDistributionResponse,
)
from app.services.admin_complaints_service import (
    CLASSIFIABLE_COMPLAINT_STATUSES,
)
from app.services.complaint_routing_lock_service import (
    lock_complaint_routing_operations,
)

_CLOSED_STATUSES = (
    ComplaintStatus.RESOLVED,
    ComplaintStatus.REJECTED,
)


def _distribute_complaints_locked(
    db: Session,
    *,
    department_id: uuid.UUID,
    changed_by_admin_id: uuid.UUID,
) -> ComplaintDistributionResponse:
    department = db.scalar(
        select(Department)
        .where(Department.id == department_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if department is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Department not found",
        )
    if not department.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot distribute complaints in an inactive department",
        )

    eligible_admins = db.scalars(
        select(Admin)
        .join(
            DepartmentMembership,
            DepartmentMembership.admin_id == Admin.id,
        )
        .where(
            DepartmentMembership.department_id == department_id,
            DepartmentMembership.is_active.is_(True),
            Admin.role == AdminRole.ADMIN,
            Admin.is_active.is_(True),
        )
        .order_by(Admin.id.asc())
        .with_for_update(of=(Admin, DepartmentMembership))
        .execution_options(populate_existing=True)
    ).all()

    complaints = db.scalars(
        select(Complaint)
        .join(
            DepartmentCategory,
            (DepartmentCategory.department_id == Complaint.department_id)
            & (DepartmentCategory.category_id == Complaint.category_id),
        )
        .join(
            ComplaintCategory,
            ComplaintCategory.id == Complaint.category_id,
        )
        .where(
            Complaint.department_id == department_id,
            Complaint.category_id.is_not(None),
            Complaint.assigned_admin_id.is_(None),
            Complaint.status.in_(CLASSIFIABLE_COMPLAINT_STATUSES),
            DepartmentCategory.is_active.is_(True),
            ComplaintCategory.is_active.is_(True),
        )
        .order_by(Complaint.created_at.asc(), Complaint.id.asc())
        .with_for_update(of=Complaint)
        .execution_options(populate_existing=True)
    ).all()

    if not eligible_admins or not complaints:
        unassigned_count = len(complaints) if not eligible_admins else 0
        db.commit()
        return ComplaintDistributionResponse(
            department_id=department_id,
            assigned_count=0,
            eligible_unassigned_complaints_processed=len(complaints),
            eligible_admin_count=len(eligible_admins),
            assignments=[],
            unassigned_complaint_count=unassigned_count,
            unassigned_due_to_no_eligible_admin=unassigned_count > 0,
        )

    admin_ids = [admin.id for admin in eligible_admins]
    workload_rows = db.execute(
        select(Complaint.assigned_admin_id, func.count(Complaint.id))
        .where(
            Complaint.assigned_admin_id.in_(admin_ids),
            Complaint.status.not_in(_CLOSED_STATUSES),
        )
        .group_by(Complaint.assigned_admin_id)
    ).all()
    workloads = {admin_id: 0 for admin_id in admin_ids}
    workloads.update(
        {
            admin_id: int(count)
            for admin_id, count in workload_rows
        }
    )

    assignments = []
    histories = []
    for complaint in complaints:
        selected_admin = min(
            eligible_admins,
            key=lambda admin: (workloads[admin.id], admin.id.int),
        )
        workloads[selected_admin.id] += 1
        complaint.assigned_admin_id = selected_admin.id
        assignments.append(
            ComplaintDistributionAssignment(
                complaint_id=complaint.id,
                assigned_admin_id=selected_admin.id,
            )
        )
        histories.append(
            ComplaintRoutingHistory(
                complaint_id=complaint.id,
                old_department_id=department_id,
                new_department_id=department_id,
                old_category_id=complaint.category_id,
                new_category_id=complaint.category_id,
                old_assigned_admin_id=None,
                new_assigned_admin_id=selected_admin.id,
                changed_by_admin_id=changed_by_admin_id,
                assignment_source=AssignmentSource.AUTOMATIC,
            )
        )

    db.add_all(histories)
    db.commit()
    return ComplaintDistributionResponse(
        department_id=department_id,
        assigned_count=len(assignments),
        eligible_unassigned_complaints_processed=len(complaints),
        eligible_admin_count=len(eligible_admins),
        assignments=assignments,
        unassigned_complaint_count=0,
        unassigned_due_to_no_eligible_admin=False,
    )


def distribute_department_complaints(
    db: Session,
    *,
    department_id: uuid.UUID,
    changed_by_admin_id: uuid.UUID,
) -> ComplaintDistributionResponse:
    """Distribute unassigned department complaints by global open workload."""
    try:
        lock_complaint_routing_operations(db)
        return _distribute_complaints_locked(
            db,
            department_id=department_id,
            changed_by_admin_id=changed_by_admin_id,
        )
    except Exception:
        db.rollback()
        raise
