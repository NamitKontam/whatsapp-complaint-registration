import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin, require_admin_role
from app.db.session import get_db
from app.models.admin import Admin, AdminRole
from app.schemas.department_management import (
    ComplaintCategoryCreateRequest,
    ComplaintCategoryListResponse,
    ComplaintCategoryResponse,
    ComplaintCategoryUpdateRequest,
    ComplaintDistributionResponse,
    DepartmentCategoryListResponse,
    DepartmentCategoryReplaceRequest,
    DepartmentCreateRequest,
    DepartmentListResponse,
    DepartmentMemberActivationRequest,
    DepartmentMemberCreateRequest,
    DepartmentMemberListResponse,
    DepartmentMemberResponse,
    DepartmentResponse,
    DepartmentUpdateRequest,
)
from app.services.admin_complaint_distribution_service import (
    distribute_department_complaints,
)
from app.services.department_management_service import (
    add_department_member,
    create_complaint_category,
    create_department,
    list_complaint_categories,
    list_department_categories,
    list_department_members,
    list_departments,
    replace_department_categories,
    update_complaint_category,
    update_department,
    update_department_member,
)

router = APIRouter(
    prefix="/admin",
    tags=["Department Management"],
    dependencies=[
        Depends(require_admin_role(AdminRole.SUPER_ADMIN)),
    ],
)


@router.post(
    "/departments/{department_id}/distribute-complaints",
    response_model=ComplaintDistributionResponse,
)
def post_distribute_department_complaints(
    department_id: uuid.UUID,
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> ComplaintDistributionResponse:
    return distribute_department_complaints(
        db,
        department_id=department_id,
        changed_by_admin_id=current_admin.id,
    )


@router.post(
    "/departments",
    response_model=DepartmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_department(
    payload: DepartmentCreateRequest,
    db: Session = Depends(get_db),
) -> DepartmentResponse:
    return create_department(db, payload=payload)


@router.get(
    "/departments",
    response_model=DepartmentListResponse,
)
def get_departments(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    db: Session = Depends(get_db),
) -> DepartmentListResponse:
    return list_departments(
        db,
        page=page,
        page_size=page_size,
        search=search,
        is_active=is_active,
    )


@router.patch(
    "/departments/{department_id}",
    response_model=DepartmentResponse,
)
def patch_department(
    department_id: uuid.UUID,
    payload: DepartmentUpdateRequest,
    db: Session = Depends(get_db),
) -> DepartmentResponse:
    return update_department(
        db,
        department_id=department_id,
        payload=payload,
    )


@router.get(
    "/departments/{department_id}/members",
    response_model=DepartmentMemberListResponse,
)
def get_department_members(
    department_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> DepartmentMemberListResponse:
    return list_department_members(
        db,
        department_id=department_id,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/departments/{department_id}/members",
    response_model=DepartmentMemberResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_department_member(
    department_id: uuid.UUID,
    payload: DepartmentMemberCreateRequest,
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> DepartmentMemberResponse:
    return add_department_member(
        db,
        department_id=department_id,
        admin_id=payload.admin_id,
        created_by_admin_id=current_admin.id,
    )


@router.patch(
    "/departments/{department_id}/members/{admin_id}",
    response_model=DepartmentMemberResponse,
)
def patch_department_member(
    department_id: uuid.UUID,
    admin_id: uuid.UUID,
    payload: DepartmentMemberActivationRequest,
    db: Session = Depends(get_db),
) -> DepartmentMemberResponse:
    return update_department_member(
        db,
        department_id=department_id,
        admin_id=admin_id,
        is_active=payload.is_active,
    )


@router.post(
    "/categories",
    response_model=ComplaintCategoryResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_complaint_category(
    payload: ComplaintCategoryCreateRequest,
    db: Session = Depends(get_db),
) -> ComplaintCategoryResponse:
    return create_complaint_category(db, payload=payload)


@router.get(
    "/categories",
    response_model=ComplaintCategoryListResponse,
)
def get_complaint_categories(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    db: Session = Depends(get_db),
) -> ComplaintCategoryListResponse:
    return list_complaint_categories(
        db,
        page=page,
        page_size=page_size,
        search=search,
        is_active=is_active,
    )


@router.patch(
    "/categories/{category_id}",
    response_model=ComplaintCategoryResponse,
)
def patch_complaint_category(
    category_id: uuid.UUID,
    payload: ComplaintCategoryUpdateRequest,
    db: Session = Depends(get_db),
) -> ComplaintCategoryResponse:
    return update_complaint_category(
        db,
        category_id=category_id,
        payload=payload,
    )


@router.get(
    "/departments/{department_id}/categories",
    response_model=DepartmentCategoryListResponse,
)
def get_department_categories(
    department_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> DepartmentCategoryListResponse:
    return list_department_categories(
        db,
        department_id=department_id,
    )


@router.put(
    "/departments/{department_id}/categories",
    response_model=DepartmentCategoryListResponse,
)
def put_department_categories(
    department_id: uuid.UUID,
    payload: DepartmentCategoryReplaceRequest,
    db: Session = Depends(get_db),
) -> DepartmentCategoryListResponse:
    return replace_department_categories(
        db,
        department_id=department_id,
        payload=payload,
    )
