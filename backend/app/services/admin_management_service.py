import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, aliased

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
    AdminActivationUpdateRequest,
    AdminActivityListResponse,
    AdminActivityResponse,
    AdminCreateRequest,
    AdminListResponse,
    AdminProfileUpdateRequest,
    AdminRoleUpdateRequest,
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
_ADMIN_INVARIANT_LOCK_NAMESPACE = 0x57414353
_ADMIN_INVARIANT_LOCK_KEY = 0x53555052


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


def _is_serialization_failure(error: DBAPIError) -> bool:
    return (
        getattr(error.orig, "sqlstate", None) == "40001"
        or getattr(error.orig, "pgcode", None) == "40001"
    )


def _acquire_admin_invariant_lock(db: Session) -> None:
    db.execute(
        select(
            func.pg_advisory_xact_lock(
                _ADMIN_INVARIANT_LOCK_NAMESPACE,
                _ADMIN_INVARIANT_LOCK_KEY,
            )
        )
    )


def _abort_admin_change(
    db: Session,
    *,
    status_code: int,
    detail: str,
) -> None:
    db.rollback()
    raise HTTPException(status_code=status_code, detail=detail)


def _load_admin_for_change(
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
        _abort_admin_change(
            db,
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Admin not found",
        )
    return admin


def _lock_active_superadmin_ids(db: Session) -> set[uuid.UUID]:
    return set(
        db.scalars(
            select(Admin.id)
            .where(
                Admin.role == AdminRole.SUPER_ADMIN,
                Admin.is_active.is_(True),
            )
            .order_by(Admin.id)
            .with_for_update()
        ).all()
    )


def _ensure_active_superadmin_remains(
    db: Session,
    *,
    admin: Admin,
    active_superadmin_ids: set[uuid.UUID],
) -> None:
    if (
        admin.role is AdminRole.SUPER_ADMIN
        and admin.is_active
        and admin.id in active_superadmin_ids
        and len(active_superadmin_ids) <= 1
    ):
        _abort_admin_change(
            db,
            status_code=status.HTTP_409_CONFLICT,
            detail="At least one active Superadmin must remain",
        )


def _raise_if_serialization_failure(db: Session, error: DBAPIError) -> None:
    db.rollback()
    if _is_serialization_failure(error):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Admin account state changed concurrently; retry the request",
        ) from error
    raise error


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


def update_admin_role(
    db: Session,
    *,
    actor_admin_id: uuid.UUID,
    admin_id: uuid.UUID,
    payload: AdminRoleUpdateRequest,
) -> AdminAccountResponse:
    """Change an Admin role while preserving an active Superadmin."""
    try:
        _acquire_admin_invariant_lock(db)
        admin = _load_admin_for_change(db, admin_id)

        if (
            admin.id == actor_admin_id
            and payload.role is AdminRole.ADMIN
        ):
            _abort_admin_change(
                db,
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Superadmins cannot demote their own account",
            )

        active_superadmin_ids = _lock_active_superadmin_ids(db)

        if admin.role is payload.role:
            _commit_admin_changes(db)
            return get_admin_account(db, admin_id=admin.id)

        if payload.role is AdminRole.ADMIN:
            _ensure_active_superadmin_remains(
                db,
                admin=admin,
                active_superadmin_ids=active_superadmin_ids,
            )

        before_values = {"role": admin.role.value}
        after_values = {"role": payload.role.value}
        admin.role = payload.role
        activity = AdminActivityLog(
            actor_admin_id=actor_admin_id,
            target_admin_id=admin.id,
            action=AdminActivityAction.ROLE_CHANGED,
            source=AdminActivitySource.API,
            before_values=before_values,
            after_values=after_values,
        )

        _commit_admin_changes(db, activity)
        return get_admin_account(db, admin_id=admin.id)
    except DBAPIError as exc:
        _raise_if_serialization_failure(db, exc)


def update_admin_activation(
    db: Session,
    *,
    actor_admin_id: uuid.UUID,
    admin_id: uuid.UUID,
    payload: AdminActivationUpdateRequest,
) -> AdminAccountResponse:
    """Change account activation while preserving an active Superadmin."""
    try:
        _acquire_admin_invariant_lock(db)
        admin = _load_admin_for_change(db, admin_id)

        if admin.id == actor_admin_id and not payload.is_active:
            _abort_admin_change(
                db,
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Superadmins cannot deactivate their own account",
            )

        active_superadmin_ids = _lock_active_superadmin_ids(db)

        if admin.is_active is payload.is_active:
            _commit_admin_changes(db)
            return get_admin_account(db, admin_id=admin.id)

        if not payload.is_active:
            _ensure_active_superadmin_remains(
                db,
                admin=admin,
                active_superadmin_ids=active_superadmin_ids,
            )

        before_values = {"is_active": admin.is_active}
        after_values = {"is_active": payload.is_active}
        admin.is_active = payload.is_active
        if not payload.is_active:
            admin.token_version += 1
        activity = AdminActivityLog(
            actor_admin_id=actor_admin_id,
            target_admin_id=admin.id,
            action=(
                AdminActivityAction.ACTIVATED
                if payload.is_active
                else AdminActivityAction.DEACTIVATED
            ),
            source=AdminActivitySource.API,
            before_values=before_values,
            after_values=after_values,
        )

        _commit_admin_changes(db, activity)
        return get_admin_account(db, admin_id=admin.id)
    except DBAPIError as exc:
        _raise_if_serialization_failure(db, exc)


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


def _normalize_activity_datetime(
    value: datetime | None,
    *,
    parameter_name: str,
) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{parameter_name} must include a timezone",
        )
    return value.astimezone(UTC)


def list_admin_activity(
    db: Session,
    *,
    page: int,
    page_size: int,
    action: AdminActivityAction | None,
    actor_admin_id: uuid.UUID | None,
    target_admin_id: uuid.UUID | None,
    start_date: datetime | None,
    end_date: datetime | None,
    sort_order: AdminSortOrder,
) -> AdminActivityListResponse:
    """Return paginated audit records with current Admin names."""
    start_date = _normalize_activity_datetime(
        start_date,
        parameter_name="start_date",
    )
    end_date = _normalize_activity_datetime(
        end_date,
        parameter_name="end_date",
    )
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="start_date must be less than or equal to end_date",
        )

    filters = []
    if action is not None:
        filters.append(AdminActivityLog.action == action)
    if actor_admin_id is not None:
        filters.append(AdminActivityLog.actor_admin_id == actor_admin_id)
    if target_admin_id is not None:
        filters.append(AdminActivityLog.target_admin_id == target_admin_id)
    if start_date is not None:
        filters.append(AdminActivityLog.created_at >= start_date)
    if end_date is not None:
        filters.append(AdminActivityLog.created_at <= end_date)

    total = db.scalar(
        select(func.count(AdminActivityLog.id)).where(*filters)
    ) or 0

    actor_admin = aliased(Admin, name="activity_actor")
    target_admin = aliased(Admin, name="activity_target")
    primary_order = (
        AdminActivityLog.created_at.asc()
        if sort_order == "asc"
        else AdminActivityLog.created_at.desc()
    )
    offset = (page - 1) * page_size
    rows = db.execute(
        select(
            AdminActivityLog.id,
            AdminActivityLog.actor_admin_id,
            actor_admin.name.label("actor_admin_name"),
            AdminActivityLog.target_admin_id,
            target_admin.name.label("target_admin_name"),
            AdminActivityLog.action,
            AdminActivityLog.source,
            AdminActivityLog.before_values,
            AdminActivityLog.after_values,
            AdminActivityLog.created_at,
        )
        .select_from(AdminActivityLog)
        .outerjoin(
            actor_admin,
            actor_admin.id == AdminActivityLog.actor_admin_id,
        )
        .join(
            target_admin,
            target_admin.id == AdminActivityLog.target_admin_id,
        )
        .where(*filters)
        .order_by(primary_order, AdminActivityLog.id.asc())
        .offset(offset)
        .limit(page_size)
    ).all()

    return AdminActivityListResponse(
        items=[
            AdminActivityResponse(
                id=row.id,
                actor_admin_id=row.actor_admin_id,
                actor_admin_name=row.actor_admin_name,
                target_admin_id=row.target_admin_id,
                target_admin_name=row.target_admin_name,
                action=row.action.value,
                source=row.source,
                before_values=row.before_values,
                after_values=row.after_values,
                created_at=row.created_at,
            )
            for row in rows
        ],
        total=int(total),
        page=page,
        page_size=page_size,
    )
