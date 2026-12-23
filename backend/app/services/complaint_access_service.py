import uuid
from dataclasses import dataclass

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select

from app.models.admin import Admin, AdminRole
from app.models.complaint import Complaint
from app.models.department import Department
from app.models.department_membership import DepartmentMembership


@dataclass(frozen=True)
class ComplaintAccessScope:
    is_super_admin: bool
    department_ids: frozenset[uuid.UUID]

    def apply(self, query: Select) -> Select:
        if self.is_super_admin:
            return query
        return query.where(Complaint.department_id.in_(self.department_ids))


def get_complaint_access_scope(
    db: Session,
    admin: Admin,
) -> ComplaintAccessScope:
    """Resolve complaint visibility from the Admin's current database state."""
    if admin.role == AdminRole.SUPER_ADMIN:
        return ComplaintAccessScope(
            is_super_admin=True,
            department_ids=frozenset(),
        )

    if admin.role != AdminRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access complaints",
        )

    department_ids = db.scalars(
        select(DepartmentMembership.department_id)
        .join(
            Department,
            Department.id == DepartmentMembership.department_id,
        )
        .where(
            DepartmentMembership.admin_id == admin.id,
            DepartmentMembership.is_active.is_(True),
            Department.is_active.is_(True),
        )
    ).all()
    return ComplaintAccessScope(
        is_super_admin=False,
        department_ids=frozenset(department_ids),
    )
