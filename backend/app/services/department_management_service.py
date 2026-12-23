import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.admin import Admin, AdminRole
from app.models.complaint_category import ComplaintCategory
from app.models.department import Department
from app.models.department_category import DepartmentCategory
from app.models.department_membership import DepartmentMembership
from app.schemas.department_management import (
    ComplaintCategoryCreateRequest,
    ComplaintCategoryListResponse,
    ComplaintCategoryResponse,
    ComplaintCategoryUpdateRequest,
    DepartmentCategoryListResponse,
    DepartmentCategoryReplaceRequest,
    DepartmentCategoryResponse,
    DepartmentCreateRequest,
    DepartmentListResponse,
    DepartmentMemberListResponse,
    DepartmentMemberResponse,
    DepartmentResponse,
    DepartmentUpdateRequest,
)

_UNIQUE_CONFLICTS = {
    "uq_departments_name_lower": "A department with this name already exists",
    "complaint_categories_slug_key": "A category with this slug already exists",
    "uq_department_memberships_department_admin": (
        "This Admin is already a member of the department"
    ),
    "uq_department_categories_department_category": (
        "This category is already mapped to the department"
    ),
}


def _abort(
    db: Session,
    *,
    status_code: int,
    detail: str,
) -> None:
    db.rollback()
    raise HTTPException(status_code=status_code, detail=detail)


def _commit_changes(db: Session, *objects: object) -> None:
    try:
        if objects:
            db.add_all(objects)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        constraint_name = getattr(
            getattr(exc.orig, "diag", None),
            "constraint_name",
            None,
        )
        conflict = _UNIQUE_CONFLICTS.get(constraint_name)
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=conflict,
            ) from exc
        raise
    except Exception:
        db.rollback()
        raise


def _get_department(
    db: Session,
    department_id: uuid.UUID,
    *,
    lock: bool = False,
) -> Department:
    query = select(Department).where(Department.id == department_id)
    if lock:
        query = query.with_for_update().execution_options(
            populate_existing=True
        )
    department = db.scalar(query)
    if department is None:
        _abort(
            db,
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Department not found",
        )
    return department


def _get_category(
    db: Session,
    category_id: uuid.UUID,
    *,
    lock: bool = False,
) -> ComplaintCategory:
    query = select(ComplaintCategory).where(
        ComplaintCategory.id == category_id
    )
    if lock:
        query = query.with_for_update().execution_options(
            populate_existing=True
        )
    category = db.scalar(query)
    if category is None:
        _abort(
            db,
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Complaint category not found",
        )
    return category


def list_departments(
    db: Session,
    *,
    page: int,
    page_size: int,
    search: str | None,
    is_active: bool | None,
) -> DepartmentListResponse:
    filters = []
    search_term = search.strip() if search is not None else ""
    if search_term:
        pattern = f"%{search_term}%"
        filters.append(Department.name.ilike(pattern))
    if is_active is not None:
        filters.append(Department.is_active.is_(is_active))

    total = db.scalar(
        select(func.count(Department.id)).where(*filters)
    ) or 0
    rows = db.scalars(
        select(Department)
        .where(*filters)
        .order_by(Department.name.asc(), Department.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return DepartmentListResponse(
        items=[DepartmentResponse.model_validate(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


def create_department(
    db: Session,
    *,
    payload: DepartmentCreateRequest,
) -> DepartmentResponse:
    department = Department(
        name=payload.name,
        description=payload.description,
    )
    _commit_changes(db, department)
    db.refresh(department)
    return DepartmentResponse.model_validate(department)


def update_department(
    db: Session,
    *,
    department_id: uuid.UUID,
    payload: DepartmentUpdateRequest,
) -> DepartmentResponse:
    department = _get_department(db, department_id, lock=True)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(department, field, value)
    _commit_changes(db)
    db.refresh(department)
    return DepartmentResponse.model_validate(department)


def list_department_members(
    db: Session,
    *,
    department_id: uuid.UUID,
    page: int,
    page_size: int,
) -> DepartmentMemberListResponse:
    _get_department(db, department_id)
    total = db.scalar(
        select(func.count(DepartmentMembership.id)).where(
            DepartmentMembership.department_id == department_id
        )
    ) or 0
    rows = db.execute(
        select(DepartmentMembership, Admin)
        .join(Admin, Admin.id == DepartmentMembership.admin_id)
        .where(DepartmentMembership.department_id == department_id)
        .order_by(Admin.name.asc(), Admin.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return DepartmentMemberListResponse(
        items=[
            _department_member_response(membership, admin)
            for membership, admin in rows
        ],
        total=int(total),
        page=page,
        page_size=page_size,
    )


def _department_member_response(
    membership: DepartmentMembership,
    admin: Admin,
) -> DepartmentMemberResponse:
    return DepartmentMemberResponse(
        id=membership.id,
        department_id=membership.department_id,
        admin_id=admin.id,
        name=admin.name,
        email=admin.email,
        role=admin.role,
        admin_is_active=admin.is_active,
        is_active=membership.is_active,
        created_by_admin_id=membership.created_by_admin_id,
        created_at=membership.created_at,
    )


def _load_admin_for_membership(
    db: Session,
    admin_id: uuid.UUID,
) -> Admin:
    admin = db.scalar(
        select(Admin)
        .where(Admin.id == admin_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if admin is None:
        _abort(
            db,
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Admin not found",
        )
    if admin.role is not AdminRole.ADMIN:
        _abort(
            db,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Only regular Admin accounts can join departments",
        )
    if not admin.is_active:
        _abort(
            db,
            status_code=status.HTTP_409_CONFLICT,
            detail="Inactive Admin accounts cannot join departments",
        )
    return admin


def _get_department_member(
    db: Session,
    *,
    department_id: uuid.UUID,
    admin_id: uuid.UUID,
    lock: bool = False,
) -> tuple[DepartmentMembership, Admin]:
    query = (
        select(DepartmentMembership, Admin)
        .join(Admin, Admin.id == DepartmentMembership.admin_id)
        .where(
            DepartmentMembership.department_id == department_id,
            DepartmentMembership.admin_id == admin_id,
        )
    )
    if lock:
        query = query.with_for_update(of=DepartmentMembership)
    row = db.execute(query).one_or_none()
    if row is None:
        _abort(
            db,
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Department membership not found",
        )
    return row


def add_department_member(
    db: Session,
    *,
    department_id: uuid.UUID,
    admin_id: uuid.UUID,
    created_by_admin_id: uuid.UUID,
) -> DepartmentMemberResponse:
    department = _get_department(db, department_id, lock=True)
    if not department.is_active:
        _abort(
            db,
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot add members to an inactive department",
        )
    admin = _load_admin_for_membership(db, admin_id)
    existing = db.scalar(
        select(DepartmentMembership)
        .where(
            DepartmentMembership.department_id == department_id,
            DepartmentMembership.admin_id == admin_id,
        )
        .with_for_update()
    )
    if existing is not None:
        _abort(
            db,
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This Admin already has a membership; "
                "use PATCH to change its active status"
            ),
        )

    membership = DepartmentMembership(
        department_id=department_id,
        admin_id=admin.id,
        created_by_admin_id=created_by_admin_id,
    )
    _commit_changes(db, membership)
    db.refresh(membership)
    return _department_member_response(membership, admin)


def update_department_member(
    db: Session,
    *,
    department_id: uuid.UUID,
    admin_id: uuid.UUID,
    is_active: bool,
) -> DepartmentMemberResponse:
    department = _get_department(db, department_id, lock=True)
    membership, admin = _get_department_member(
        db,
        department_id=department_id,
        admin_id=admin_id,
        lock=True,
    )
    if is_active:
        if not department.is_active:
            _abort(
                db,
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot activate membership in an inactive department",
            )
        admin = _load_admin_for_membership(db, admin_id)
    membership.is_active = is_active
    _commit_changes(db)
    db.refresh(membership)
    db.refresh(admin)
    return _department_member_response(membership, admin)


def list_complaint_categories(
    db: Session,
    *,
    page: int,
    page_size: int,
    search: str | None,
    is_active: bool | None,
) -> ComplaintCategoryListResponse:
    filters = []
    search_term = search.strip() if search is not None else ""
    if search_term:
        pattern = f"%{search_term}%"
        filters.append(
            or_(
                ComplaintCategory.name.ilike(pattern),
                ComplaintCategory.slug.ilike(pattern),
            )
        )
    if is_active is not None:
        filters.append(ComplaintCategory.is_active.is_(is_active))

    total = db.scalar(
        select(func.count(ComplaintCategory.id)).where(*filters)
    ) or 0
    rows = db.scalars(
        select(ComplaintCategory)
        .where(*filters)
        .order_by(ComplaintCategory.name.asc(), ComplaintCategory.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return ComplaintCategoryListResponse(
        items=[
            ComplaintCategoryResponse.model_validate(row) for row in rows
        ],
        total=int(total),
        page=page,
        page_size=page_size,
    )


def create_complaint_category(
    db: Session,
    *,
    payload: ComplaintCategoryCreateRequest,
) -> ComplaintCategoryResponse:
    category = ComplaintCategory(
        name=payload.name,
        slug=payload.slug,
        description=payload.description,
        is_active=payload.is_active,
    )
    _commit_changes(db, category)
    db.refresh(category)
    return ComplaintCategoryResponse.model_validate(category)


def update_complaint_category(
    db: Session,
    *,
    category_id: uuid.UUID,
    payload: ComplaintCategoryUpdateRequest,
) -> ComplaintCategoryResponse:
    category = _get_category(db, category_id, lock=True)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(category, field, value)
    _commit_changes(db)
    db.refresh(category)
    return ComplaintCategoryResponse.model_validate(category)


def _department_category_responses(
    db: Session,
    *,
    department_id: uuid.UUID,
    active_only: bool,
) -> DepartmentCategoryListResponse:
    query = (
        select(DepartmentCategory, ComplaintCategory)
        .join(
            ComplaintCategory,
            ComplaintCategory.id == DepartmentCategory.category_id,
        )
        .where(DepartmentCategory.department_id == department_id)
    )
    if active_only:
        query = query.where(DepartmentCategory.is_active.is_(True))
    rows = db.execute(
        query.order_by(
            ComplaintCategory.name.asc(),
            ComplaintCategory.id.asc(),
        )
    ).all()
    return DepartmentCategoryListResponse(
        department_id=department_id,
        items=[
            DepartmentCategoryResponse(
                id=mapping.id,
                department_id=mapping.department_id,
                category_id=category.id,
                category_name=category.name,
                category_slug=category.slug,
                category_is_active=category.is_active,
                is_active=mapping.is_active,
                created_at=mapping.created_at,
            )
            for mapping, category in rows
        ],
    )


def list_department_categories(
    db: Session,
    *,
    department_id: uuid.UUID,
) -> DepartmentCategoryListResponse:
    _get_department(db, department_id)
    return _department_category_responses(
        db,
        department_id=department_id,
        active_only=False,
    )


def replace_department_categories(
    db: Session,
    *,
    department_id: uuid.UUID,
    payload: DepartmentCategoryReplaceRequest,
) -> DepartmentCategoryListResponse:
    department = _get_department(db, department_id, lock=True)
    category_ids = list(dict.fromkeys(payload.category_ids))
    if category_ids and not department.is_active:
        _abort(
            db,
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot map categories to an inactive department",
        )

    categories = []
    if category_ids:
        categories = db.scalars(
            select(ComplaintCategory)
            .where(ComplaintCategory.id.in_(category_ids))
            .order_by(ComplaintCategory.id.asc())
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    found_category_ids = {category.id for category in categories}
    missing_category_ids = [
        category_id
        for category_id in category_ids
        if category_id not in found_category_ids
    ]
    if missing_category_ids:
        _abort(
            db,
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One or more complaint categories were not found",
        )
    if any(not category.is_active for category in categories):
        _abort(
            db,
            status_code=status.HTTP_409_CONFLICT,
            detail="Inactive complaint categories cannot be mapped",
        )

    existing_mappings = db.scalars(
        select(DepartmentCategory)
        .where(DepartmentCategory.department_id == department_id)
        .with_for_update()
    ).all()
    mappings_by_category = {
        mapping.category_id: mapping for mapping in existing_mappings
    }
    requested_ids = set(category_ids)
    for mapping in existing_mappings:
        if mapping.category_id not in requested_ids:
            mapping.is_active = False

    new_mappings = []
    for category in categories:
        mapping = mappings_by_category.get(category.id)
        if mapping is None:
            new_mappings.append(
                DepartmentCategory(
                    department_id=department_id,
                    category_id=category.id,
                )
            )
        else:
            mapping.is_active = True

    _commit_changes(db, *new_mappings)
    return _department_category_responses(
        db,
        department_id=department_id,
        active_only=True,
    )
