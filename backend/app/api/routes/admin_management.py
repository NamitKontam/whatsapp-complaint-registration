import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import require_admin_role
from app.db.session import get_db
from app.models.admin import Admin, AdminRole
from app.models.admin_activity_log import AdminActivityAction
from app.schemas.admin_management import (
    AdminAccountResponse,
    AdminActivationUpdateRequest,
    AdminActivityListResponse,
    AdminCreateRequest,
    AdminListResponse,
    AdminProfileUpdateRequest,
    AdminRoleUpdateRequest,
)
from app.services.admin_management_service import (
    AdminSortField,
    AdminSortOrder,
    get_admin_account,
    list_admin_accounts,
    list_admin_activity,
)
from app.services.admin_management_service import (
    create_admin_account as create_admin_account_service,
)
from app.services.admin_management_service import (
    update_admin_activation as update_admin_activation_service,
)
from app.services.admin_management_service import (
    update_admin_profile as update_admin_profile_service,
)
from app.services.admin_management_service import (
    update_admin_role as update_admin_role_service,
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


@router.post(
    "",
    response_model=AdminAccountResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_admin_account(
    payload: AdminCreateRequest,
    current_admin: Admin = Depends(
        require_admin_role(AdminRole.SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
) -> AdminAccountResponse:
    return create_admin_account_service(
        db,
        actor_admin_id=current_admin.id,
        payload=payload,
    )


@router.get("/activity", response_model=AdminActivityListResponse)
def read_admin_activity(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    action: AdminActivityAction | None = Query(default=None),
    actor_admin_id: uuid.UUID | None = Query(default=None),
    target_admin_id: uuid.UUID | None = Query(default=None),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    sort_order: AdminSortOrder = Query(default="desc"),
    _: Admin = Depends(require_admin_role(AdminRole.SUPER_ADMIN)),
    db: Session = Depends(get_db),
) -> AdminActivityListResponse:
    return list_admin_activity(
        db,
        page=page,
        page_size=page_size,
        action=action,
        actor_admin_id=actor_admin_id,
        target_admin_id=target_admin_id,
        start_date=start_date,
        end_date=end_date,
        sort_order=sort_order,
    )


@router.get("/{admin_id}", response_model=AdminAccountResponse)
def read_admin_account(
    admin_id: uuid.UUID,
    _: Admin = Depends(require_admin_role(AdminRole.SUPER_ADMIN)),
    db: Session = Depends(get_db),
) -> AdminAccountResponse:
    return get_admin_account(db, admin_id=admin_id)


@router.patch("/{admin_id}", response_model=AdminAccountResponse)
def patch_admin_profile(
    admin_id: uuid.UUID,
    payload: AdminProfileUpdateRequest,
    current_admin: Admin = Depends(
        require_admin_role(AdminRole.SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
) -> AdminAccountResponse:
    return update_admin_profile_service(
        db,
        actor_admin_id=current_admin.id,
        admin_id=admin_id,
        payload=payload,
    )


@router.patch("/{admin_id}/role", response_model=AdminAccountResponse)
def patch_admin_role(
    admin_id: uuid.UUID,
    payload: AdminRoleUpdateRequest,
    current_admin: Admin = Depends(
        require_admin_role(AdminRole.SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
) -> AdminAccountResponse:
    return update_admin_role_service(
        db,
        actor_admin_id=current_admin.id,
        admin_id=admin_id,
        payload=payload,
    )


@router.patch(
    "/{admin_id}/activation",
    response_model=AdminAccountResponse,
)
def patch_admin_activation(
    admin_id: uuid.UUID,
    payload: AdminActivationUpdateRequest,
    current_admin: Admin = Depends(
        require_admin_role(AdminRole.SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
) -> AdminAccountResponse:
    return update_admin_activation_service(
        db,
        actor_admin_id=current_admin.id,
        admin_id=admin_id,
        payload=payload,
    )
