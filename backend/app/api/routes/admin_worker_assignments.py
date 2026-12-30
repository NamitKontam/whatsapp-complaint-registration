import uuid
from re import sub
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin, require_admin_role
from app.db.session import get_db
from app.models.admin import Admin, AdminRole
from app.schemas.worker_assignment_attachments import (
    WorkerAssignmentAttachmentResponse,
)
from app.schemas.worker_assignments import (
    WorkerAssignmentCreateRequest,
    WorkerAssignmentHistoryResponse,
    WorkerAssignmentListResponse,
    WorkerAssignmentResponse,
    WorkerAssignmentStatus,
    WorkerAssignmentReworkRequest,
)
from app.services.worker_assignment_service import (
    assign_worker_to_complaint,
    get_worker_assignment_attachment_data,
    list_complaint_worker_assignments,
    list_worker_assignment_attachments,
    list_worker_assignments,
    request_worker_assignment_rework,
)

router = APIRouter(prefix="/admin", tags=["Worker Assignments"])


@router.post(
    "/complaints/{complaint_id}/worker-assignments",
    response_model=WorkerAssignmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_complaint_worker_assignment(
    complaint_id: uuid.UUID,
    payload: WorkerAssignmentCreateRequest,
    response: Response,
    current_admin: Admin = Depends(
        require_admin_role(AdminRole.ADMIN)
    ),
    db: Session = Depends(get_db),
) -> WorkerAssignmentResponse:
    assignment, created = assign_worker_to_complaint(
        db,
        complaint_id=complaint_id,
        worker_id=payload.worker_id,
        admin=current_admin,
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return assignment


@router.get(
    "/complaints/{complaint_id}/worker-assignments",
    response_model=WorkerAssignmentHistoryResponse,
)
def read_complaint_worker_assignments(
    complaint_id: uuid.UUID,
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> WorkerAssignmentHistoryResponse:
    return list_complaint_worker_assignments(
        db,
        complaint_id=complaint_id,
        admin=current_admin,
    )


@router.get(
    "/complaints/{complaint_id}/worker-assignments/{assignment_id}/attachments",
    response_model=list[WorkerAssignmentAttachmentResponse],
)
def read_worker_assignment_attachments(
    complaint_id: uuid.UUID,
    assignment_id: uuid.UUID,
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> list[WorkerAssignmentAttachmentResponse]:
    return list_worker_assignment_attachments(
        db,
        complaint_id=complaint_id,
        assignment_id=assignment_id,
        admin=current_admin,
    )


@router.get(
    "/complaints/{complaint_id}/worker-assignments/{assignment_id}"
    "/attachments/{attachment_id}/download",
    response_model=None,
)
async def read_worker_assignment_attachment(
    complaint_id: uuid.UUID,
    assignment_id: uuid.UUID,
    attachment_id: uuid.UUID,
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> Response:
    content, mime_type, filename = await get_worker_assignment_attachment_data(
        db,
        complaint_id=complaint_id,
        assignment_id=assignment_id,
        attachment_id=attachment_id,
        admin=current_admin,
    )
    safe_filename = _safe_attachment_filename(filename)
    return Response(
        content=content,
        media_type=mime_type,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": (
                f'attachment; filename="{safe_filename[0]}"; '
                f"filename*=UTF-8''{safe_filename[1]}"
            ),
        },
    )


@router.patch(
    "/complaints/{complaint_id}/worker-assignments/{assignment_id}/request-rework",
    response_model=WorkerAssignmentResponse,
)
def patch_worker_assignment_request_rework(
    complaint_id: uuid.UUID,
    assignment_id: uuid.UUID,
    payload: WorkerAssignmentReworkRequest,
    current_admin: Admin = Depends(
        require_admin_role(AdminRole.ADMIN)
    ),
    db: Session = Depends(get_db),
) -> WorkerAssignmentResponse:
    return request_worker_assignment_rework(
        db,
        complaint_id=complaint_id,
        assignment_id=assignment_id,
        admin=current_admin,
        rework_reason=payload.rework_reason,
        worker_id=payload.worker_id,
    )


@router.get(
    "/worker-assignments",
    response_model=WorkerAssignmentListResponse,
)
def read_worker_assignments(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    department_id: uuid.UUID | None = Query(default=None),
    worker_id: uuid.UUID | None = Query(default=None),
    assignment_status: WorkerAssignmentStatus | None = Query(
        default=None,
        alias="status",
    ),
    is_current: bool | None = Query(default=None),
    current_admin: Admin = Depends(
        require_admin_role(AdminRole.ADMIN)
    ),
    db: Session = Depends(get_db),
) -> WorkerAssignmentListResponse:
    return list_worker_assignments(
        db,
        admin=current_admin,
        page=page,
        page_size=page_size,
        department_id=department_id,
        worker_id=worker_id,
        assignment_status=assignment_status,
        is_current=is_current,
    )


def _safe_attachment_filename(filename: str) -> tuple[str, str]:
    clean_filename = "".join(
        character
        for character in filename
        if ord(character) >= 32 and ord(character) != 127
    )
    clean_filename = clean_filename.replace("\\", "/").rsplit("/", 1)[-1]
    clean_filename = clean_filename.strip() or "attachment"
    fallback = sub(r"[^A-Za-z0-9._-]", "_", clean_filename)
    if not fallback.strip("._"):
        fallback = "attachment"
    return fallback, quote(clean_filename, safe="")
