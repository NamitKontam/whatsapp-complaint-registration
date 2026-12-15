import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencies import require_admin_role
from app.db.session import get_db
from app.models.admin import Admin, AdminRole
from app.schemas.admin_management import AdminAccountResponse, AdminListResponse
from app.services.admin_management_service import (
    AdminSortField,
    AdminSortOrder,
    get_admin_account,
    list_admin_accounts,
)

router = APIRouter(
    prefix="/admin/management",
    tags=["Admin Management"],
)


@router.get("", response_model=AdminListResponse)
def read_admin_accounts(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None),
    role: AdminRole | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    sort_by: AdminSortField = Query(default="created_at"),
    sort_order: AdminSortOrder = Query(default="desc"),
    _: Admin = Depends(require_admin_role(AdminRole.SUPER_ADMIN)),
    db: Session = Depends(get_db),
) -> AdminListResponse:
    return list_admin_accounts(
        db,
        page=page,
        page_size=page_size,
        search=search,
        role=role,
        is_active=is_active,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.get("/{admin_id}", response_model=AdminAccountResponse)
def read_admin_account(
    admin_id: uuid.UUID,
    _: Admin = Depends(require_admin_role(AdminRole.SUPER_ADMIN)),
    db: Session = Depends(get_db),
) -> AdminAccountResponse:
    return get_admin_account(db, admin_id=admin_id)
