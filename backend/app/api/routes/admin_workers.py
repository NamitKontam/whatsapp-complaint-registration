import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin, require_admin_role
from app.db.session import get_db
from app.models.admin import Admin, AdminRole
from app.schemas.department_management import DepartmentListResponse
from app.schemas.worker_management import (
    WorkerCreateRequest,
    WorkerListResponse,
    WorkerResponse,
    WorkerStatusUpdateRequest,
    WorkerUpdateRequest,
)
from app.services.worker_management_service import (
    create_worker,
    get_worker,
    list_worker_departments,
    list_workers,
    update_worker,
    update_worker_status,
)

router = APIRouter(
    prefix="/admin/workers",
    tags=["Worker Management"],
    dependencies=[Depends(require_admin_role(AdminRole.ADMIN))],
)


@router.post(
    "",
    response_model=WorkerResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_worker(
    payload: WorkerCreateRequest,
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> WorkerResponse:
    return create_worker(db, admin=current_admin, payload=payload)


@router.get("", response_model=WorkerListResponse)
def read_workers(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    department_id: uuid.UUID | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    search: str | None = Query(default=None),
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> WorkerListResponse:
    return list_workers(
        db,
        admin=current_admin,
        page=page,
        page_size=page_size,
        department_id=department_id,
        is_active=is_active,
        search=search,
    )


@router.get("/departments", response_model=DepartmentListResponse)
def read_worker_departments(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> DepartmentListResponse:
    return list_worker_departments(
        db,
        admin=current_admin,
        page=page,
        page_size=page_size,
    )


@router.get("/{worker_id}", response_model=WorkerResponse)
def read_worker(
    worker_id: uuid.UUID,
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> WorkerResponse:
    return get_worker(db, worker_id=worker_id, admin=current_admin)


@router.patch("/{worker_id}", response_model=WorkerResponse)
def patch_worker(
    worker_id: uuid.UUID,
    payload: WorkerUpdateRequest,
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> WorkerResponse:
    return update_worker(
        db,
        worker_id=worker_id,
        admin=current_admin,
        payload=payload,
    )


@router.patch(
    "/{worker_id}/status",
    response_model=WorkerResponse,
)
def patch_worker_status(
    worker_id: uuid.UUID,
    payload: WorkerStatusUpdateRequest,
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> WorkerResponse:
    return update_worker_status(
        db,
        worker_id=worker_id,
        admin=current_admin,
        is_active=payload.is_active,
    )
