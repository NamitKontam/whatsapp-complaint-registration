import uuid
from datetime import UTC, datetime
from typing import NoReturn

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.admin import Admin, AdminRole
from app.models.department import Department
from app.models.worker import Worker
from app.models.worker_assignment import WorkerAssignment
from app.models.worker_otp_challenge import WorkerOtpChallenge
from app.schemas.department_management import (
    DepartmentListResponse,
    DepartmentResponse,
)
from app.schemas.worker_management import (
    WorkerCreateRequest,
    WorkerListResponse,
    WorkerResponse,
    WorkerUpdateRequest,
)
from app.services.complaint_access_service import get_complaint_access_scope
from app.services.user_service import normalize_whatsapp_number
from app.services.whatsapp_outbox_service import (
    enqueue_worker_invitation_notification,
)

_WORKER_PHONE_UNIQUE_INDEX = "ix_workers_phone_number"
_WORKER_PHONE_CONFLICT = "A worker with this phone number already exists"


def _require_department_admin(admin: Admin) -> None:
    if admin.role is not AdminRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Department Admins can manage Workers",
        )


def _abort(
    *,
    status_code: int,
    detail: str,
) -> NoReturn:
    raise HTTPException(status_code=status_code, detail=detail)


def _commit_worker_changes(db: Session, *objects: object) -> None:
    try:
        if objects:
            db.add_all(objects)
        db.commit()
    except IntegrityError as exc:
        _raise_worker_integrity_error(db, exc)
    except Exception:
        db.rollback()
        raise


def _raise_worker_integrity_error(
    db: Session,
    exc: IntegrityError,
) -> None:
    db.rollback()
    constraint_name = getattr(
        getattr(exc.orig, "diag", None),
        "constraint_name",
        None,
    )
    if constraint_name == _WORKER_PHONE_UNIQUE_INDEX:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=_WORKER_PHONE_CONFLICT,
        ) from exc
    raise exc


def _worker_invitation_settings() -> tuple[str, str]:
    settings = get_settings()
    template_name = settings.worker_invitation_template_name
    language_code = settings.worker_invitation_template_language_code
    if (
        template_name is None
        or language_code is None
        or settings.worker_portal_entry_url is None
    ):
        _abort(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Worker invitation delivery is not configured",
        )
    return template_name, language_code


def _worker_scope_query(db: Session, admin: Admin):
    scope = get_complaint_access_scope(db, admin)
    query = select(Worker)
    if not scope.is_super_admin:
        query = query.where(Worker.department_id.in_(scope.department_ids))
    return scope, query


def _get_worker(
    db: Session,
    *,
    worker_id: uuid.UUID,
    admin: Admin,
    lock: bool = False,
) -> Worker:
    _, query = _worker_scope_query(db, admin)
    query = query.where(Worker.id == worker_id)
    if lock:
        query = query.with_for_update().execution_options(
            populate_existing=True
        )
    worker = db.scalar(query)
    if worker is None:
        _abort(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Worker not found",
        )
    return worker


def _get_active_department(
    db: Session,
    *,
    department_id: uuid.UUID,
    admin: Admin,
) -> Department:
    scope = get_complaint_access_scope(db, admin)
    department = db.scalar(
        select(Department)
        .where(Department.id == department_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if department is None:
        _abort(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Department not found",
        )
    if (
        not scope.is_super_admin
        and department_id not in scope.department_ids
    ):
        _abort(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Department not found",
        )
    if not department.is_active:
        _abort(
            status_code=status.HTTP_409_CONFLICT,
            detail="Workers cannot be assigned to an inactive department",
        )
    return department


def _ensure_phone_available(
    db: Session,
    *,
    phone_number: str,
    excluding_worker_id: uuid.UUID | None = None,
) -> None:
    query = select(Worker.id).where(Worker.phone_number == phone_number)
    if excluding_worker_id is not None:
        query = query.where(Worker.id != excluding_worker_id)
    if db.scalar(query) is not None:
        _abort(
            status_code=status.HTTP_409_CONFLICT,
            detail=_WORKER_PHONE_CONFLICT,
        )


def _worker_has_current_assignments(
    db: Session,
    worker_id: uuid.UUID,
) -> bool:
    return (
        db.scalar(
            select(WorkerAssignment.id)
            .where(
                WorkerAssignment.worker_id == worker_id,
                WorkerAssignment.is_current.is_(True),
            )
            .limit(1)
        )
        is not None
    )


def _worker_response(worker: Worker) -> WorkerResponse:
    return WorkerResponse.model_validate(worker)


def create_worker(
    db: Session,
    *,
    admin: Admin,
    payload: WorkerCreateRequest,
) -> WorkerResponse:
    _require_department_admin(admin)
    department = _get_active_department(
        db,
        department_id=payload.department_id,
        admin=admin,
    )
    _ensure_phone_available(db, phone_number=payload.phone_number)
    invitation_template = (
        _worker_invitation_settings() if payload.whatsapp_notification_consent else None
    )

    consent_at = datetime.now(UTC) if payload.whatsapp_notification_consent else None
    worker = Worker(
        name=payload.name,
        phone_number=payload.phone_number,
        email=payload.email,
        department_id=department.id,
        whatsapp_notification_consent=payload.whatsapp_notification_consent,
        whatsapp_notification_consent_at=consent_at,
        whatsapp_notification_consent_source=(
            (payload.whatsapp_notification_consent_source or "ADMIN_RECORDED")
            if payload.whatsapp_notification_consent
            else None
        ),
    )
    try:
        db.add(worker)
        db.flush()
        if payload.whatsapp_notification_consent:
            if invitation_template is None:
                raise RuntimeError("Worker invitation configuration is missing.")
            enqueue_worker_invitation_notification(
                db,
                worker=worker,
                template_name=invitation_template[0],
                language_code=invitation_template[1],
            )
        db.commit()
    except IntegrityError as exc:
        _raise_worker_integrity_error(db, exc)
    except Exception:
        db.rollback()
        raise
    db.refresh(worker)
    return _worker_response(worker)


def list_workers(
    db: Session,
    *,
    admin: Admin,
    page: int,
    page_size: int,
    department_id: uuid.UUID | None,
    is_active: bool | None,
    search: str | None,
) -> WorkerListResponse:
    _require_department_admin(admin)
    _, query = _worker_scope_query(db, admin)
    filters = []
    if department_id is not None:
        filters.append(Worker.department_id == department_id)
    if is_active is not None:
        filters.append(Worker.is_active.is_(is_active))

    search_term = search.strip() if search is not None else ""
    if search_term:
        try:
            phone_search = normalize_whatsapp_number(search_term)
        except ValueError:
            digits = "".join(
                character
                for character in search_term
                if character.isdigit()
            )
            phone_search = digits or search_term
        filters.append(
            or_(
                Worker.name.ilike(f"%{search_term}%"),
                Worker.phone_number.ilike(f"%{phone_search}%"),
            )
        )

    scoped_query = query.where(*filters)
    total = db.scalar(
        select(func.count()).select_from(scoped_query.subquery())
    ) or 0
    rows = db.scalars(
        scoped_query
        .order_by(Worker.name.asc(), Worker.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return WorkerListResponse(
        items=[_worker_response(worker) for worker in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


def list_worker_departments(
    db: Session,
    *,
    admin: Admin,
    page: int,
    page_size: int,
) -> DepartmentListResponse:
    _require_department_admin(admin)
    scope = get_complaint_access_scope(db, admin)
    query = select(Department).where(Department.is_active.is_(True))
    if not scope.is_super_admin:
        query = query.where(Department.id.in_(scope.department_ids))

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    departments = db.scalars(
        query.order_by(Department.name.asc(), Department.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return DepartmentListResponse(
        items=[DepartmentResponse.model_validate(row) for row in departments],
        total=int(total),
        page=page,
        page_size=page_size,
    )


def get_worker(
    db: Session,
    *,
    worker_id: uuid.UUID,
    admin: Admin,
) -> WorkerResponse:
    _require_department_admin(admin)
    return _worker_response(
        _get_worker(db, worker_id=worker_id, admin=admin)
    )


def update_worker(
    db: Session,
    *,
    worker_id: uuid.UUID,
    admin: Admin,
    payload: WorkerUpdateRequest,
) -> WorkerResponse:
    _require_department_admin(admin)
    worker = _get_worker(
        db,
        worker_id=worker_id,
        admin=admin,
        lock=True,
    )
    values = payload.model_dump(exclude_unset=True)
    consent_was_granted = worker.whatsapp_notification_consent
    consent_request = values.get("whatsapp_notification_consent")
    target_department = None
    if "department_id" in values:
        scope = get_complaint_access_scope(db, admin)
        if not scope.is_super_admin:
            _abort(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only Super Admins can change a worker's department",
            )
        department = _get_active_department(
            db,
            department_id=values["department_id"],
            admin=admin,
        )
        if (
            department.id != worker.department_id
            and _worker_has_current_assignments(db, worker.id)
        ):
            _abort(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Worker has current assignments; reassign them before "
                    "changing the department"
                ),
            )
        target_department = department

    phone_number = values.get("phone_number")
    phone_number_changed = (
        phone_number is not None and phone_number != worker.phone_number
    )
    new_consent_grant = consent_request is True and (
        not consent_was_granted or phone_number_changed
    )
    invitation_template = _worker_invitation_settings() if new_consent_grant else None
    if (
        consent_request is True
        and consent_was_granted
        and not phone_number_changed
        and values.get("whatsapp_notification_consent_source") is not None
        and values["whatsapp_notification_consent_source"]
        != worker.whatsapp_notification_consent_source
    ):
        _abort(
            status_code=status.HTTP_409_CONFLICT,
            detail="Consent source cannot be changed while consent is active",
        )
    if phone_number is not None:
        _ensure_phone_available(
            db,
            phone_number=phone_number,
            excluding_worker_id=worker.id,
        )

    if target_department is not None:
        worker.department_id = target_department.id
    for field in ("name", "phone_number", "email"):
        if field in values:
            setattr(worker, field, values[field])
    consent_time = datetime.now(UTC)
    if phone_number_changed:
        worker.token_version += 1
        active_challenges = db.scalars(
            select(WorkerOtpChallenge)
            .where(
                WorkerOtpChallenge.worker_id == worker.id,
                WorkerOtpChallenge.consumed_at.is_(None),
                WorkerOtpChallenge.superseded_at.is_(None),
            )
            .with_for_update()
        ).all()
        for challenge in active_challenges:
            challenge.superseded_at = consent_time
            challenge.delivery_ciphertext = None

    if new_consent_grant:
        worker.whatsapp_notification_consent = True
        worker.whatsapp_notification_consent_at = consent_time
        worker.whatsapp_notification_consent_source = (
            values.get("whatsapp_notification_consent_source") or "ADMIN_RECORDED"
        )
    elif consent_was_granted and (consent_request is False or phone_number_changed):
        worker.whatsapp_notification_consent = False
        worker.whatsapp_notification_consent_revoked_at = consent_time

    try:
        if new_consent_grant:
            if invitation_template is None:
                raise RuntimeError("Worker invitation configuration is missing.")
            enqueue_worker_invitation_notification(
                db,
                worker=worker,
                template_name=invitation_template[0],
                language_code=invitation_template[1],
            )
    except Exception:
        db.rollback()
        raise

    _commit_worker_changes(db)
    db.refresh(worker)
    return _worker_response(worker)


def update_worker_status(
    db: Session,
    *,
    worker_id: uuid.UUID,
    admin: Admin,
    is_active: bool,
) -> WorkerResponse:
    _require_department_admin(admin)
    worker = _get_worker(
        db,
        worker_id=worker_id,
        admin=admin,
        lock=True,
    )
    deactivated = worker.is_active and not is_active
    if not is_active and _worker_has_current_assignments(db, worker.id):
        _abort(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Worker has current assignments; reassign them before "
                "deactivation"
            ),
        )
    worker.is_active = is_active
    if deactivated:
        worker.token_version += 1
    _commit_worker_changes(db)
    db.refresh(worker)
    return _worker_response(worker)
