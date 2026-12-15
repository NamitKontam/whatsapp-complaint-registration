import uuid
from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.admin_validation import normalize_admin_email
from app.core.security import hash_password
from app.models.admin import Admin, AdminRole
from app.models.admin_activity_log import (
    AdminActivityAction,
    AdminActivityLog,
    AdminActivitySource,
)
from app.schemas.admin_management import (
    AdminAccountResponse,
    AdminCreateRequest,
    AdminListResponse,
    AdminProfileUpdateRequest,
)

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
_ADMIN_EMAIL_UNIQUE_INDEX = "ix_admins_email"


def _is_admin_email_conflict(error: IntegrityError) -> bool:
    diagnostics = getattr(error.orig, "diag", None)
    return (
        getattr(diagnostics, "constraint_name", None)
        == _ADMIN_EMAIL_UNIQUE_INDEX
    )


def _ensure_email_available(
    db: Session,
    email: str,
    *,
    excluding_admin_id: uuid.UUID | None = None,
) -> None:
    query = select(Admin.id).where(Admin.email == email)
    if excluding_admin_id is not None:
        query = query.where(Admin.id != excluding_admin_id)
    if db.scalar(query) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An Admin with this email already exists",
        )


def _commit_admin_changes(db: Session, *objects: object) -> None:
    try:
        if objects:
            db.add_all(objects)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if _is_admin_email_conflict(exc):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An Admin with this email already exists",
            ) from exc
        raise
    except Exception:
        db.rollback()
        raise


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


def create_admin_account(
    db: Session,
    *,
    actor_admin_id: uuid.UUID,
    payload: AdminCreateRequest,
) -> AdminAccountResponse:
    """Create an Admin and its activity record in one transaction."""
    email = normalize_admin_email(str(payload.email))
    _ensure_email_available(db, email)

    admin_id = uuid.uuid4()
    admin = Admin(
        id=admin_id,
        name=payload.name,
        email=email,
        password_hash=hash_password(payload.initial_password),
        role=payload.role,
        is_active=True,
    )
    activity = AdminActivityLog(
        actor_admin_id=actor_admin_id,
        target_admin_id=admin_id,
        action=AdminActivityAction.ADMIN_CREATED,
        source=AdminActivitySource.API,
        before_values=None,
        after_values={
            "name": admin.name,
            "email": admin.email,
            "role": admin.role.value,
            "is_active": admin.is_active,
        },
    )

    _commit_admin_changes(db, admin, activity)
    return get_admin_account(db, admin_id=admin_id)


def update_admin_profile(
    db: Session,
    *,
    actor_admin_id: uuid.UUID,
    admin_id: uuid.UUID,
    payload: AdminProfileUpdateRequest,
) -> AdminAccountResponse:
    """Update supplied profile fields and audit only actual changes."""
    admin = db.scalar(
        select(Admin)
        .where(Admin.id == admin_id)
        .with_for_update()
    )
    if admin is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Admin not found",
        )

    requested_values = payload.model_dump(exclude_unset=True)
    if "email" in requested_values:
        requested_values["email"] = normalize_admin_email(
            str(requested_values["email"])
        )

    changed_values = {
        field: value
        for field, value in requested_values.items()
        if getattr(admin, field) != value
    }

    if "email" in changed_values:
        _ensure_email_available(
            db,
            changed_values["email"],
            excluding_admin_id=admin.id,
        )

    if not changed_values:
        _commit_admin_changes(db)
        return get_admin_account(db, admin_id=admin.id)

    before_values = {
        field: getattr(admin, field)
        for field in changed_values
    }
    activity = AdminActivityLog(
        actor_admin_id=actor_admin_id,
        target_admin_id=admin.id,
        action=AdminActivityAction.PROFILE_UPDATED,
        source=AdminActivitySource.API,
        before_values=before_values,
        after_values=changed_values,
    )
    for field, value in changed_values.items():
        setattr(admin, field, value)

    _commit_admin_changes(db, activity)
    return get_admin_account(db, admin_id=admin.id)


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
