import uuid
from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.admin import Admin, AdminRole
from app.schemas.admin_management import AdminAccountResponse, AdminListResponse

AdminSortField = Literal["created_at", "name", "email"]
AdminSortOrder = Literal["asc", "desc"]

_ADMIN_RESPONSE_COLUMNS = (
    Admin.id,
    Admin.name,
    Admin.email,
    Admin.role,
    Admin.is_active,
    Admin.created_at,
    Admin.updated_at,
)


def _admin_account_response(row) -> AdminAccountResponse:
    return AdminAccountResponse(
        id=row.id,
        name=row.name,
        email=row.email,
        role=row.role,
        is_active=row.is_active,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def list_admin_accounts(
    db: Session,
    *,
    page: int,
    page_size: int,
    search: str | None,
    role: AdminRole | None,
    is_active: bool | None,
    sort_by: AdminSortField,
    sort_order: AdminSortOrder,
) -> AdminListResponse:
    """Return a filtered, stably ordered page of safe Admin fields."""
    filters = []

    search_term = search.strip() if search is not None else ""
    if search_term:
        pattern = f"%{search_term}%"
        filters.append(
            or_(
                Admin.name.ilike(pattern),
                Admin.email.ilike(pattern),
            )
        )
    if role is not None:
        filters.append(Admin.role == role)
    if is_active is not None:
        filters.append(Admin.is_active == is_active)

    total = db.scalar(
        select(func.count(Admin.id)).where(*filters)
    ) or 0

    sort_columns = {
        "created_at": Admin.created_at,
        "name": Admin.name,
        "email": Admin.email,
    }
    sort_column = sort_columns[sort_by]
    primary_order = (
        sort_column.asc()
        if sort_order == "asc"
        else sort_column.desc()
    )

    offset = (page - 1) * page_size
    rows = db.execute(
        select(*_ADMIN_RESPONSE_COLUMNS)
        .where(*filters)
        .order_by(primary_order, Admin.id.asc())
        .offset(offset)
        .limit(page_size)
    ).all()

    return AdminListResponse(
        items=[_admin_account_response(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


def get_admin_account(
    db: Session,
    *,
    admin_id: uuid.UUID,
) -> AdminAccountResponse:
    """Return safe fields for one Admin account."""
    row = db.execute(
        select(*_ADMIN_RESPONSE_COLUMNS).where(Admin.id == admin_id)
    ).one_or_none()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Admin not found",
        )

    return _admin_account_response(row)
