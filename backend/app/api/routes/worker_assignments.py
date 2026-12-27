import uuid

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.api.worker_dependencies import get_current_worker
from app.db.session import get_db
from app.models.worker import Worker
from app.models.worker_assignment import WorkerAssignmentStatus
from app.schemas.worker_assignment_attachments import (
    WorkerAssignmentAttachmentResponse,
)
from app.schemas.worker_self_assignments import (
    WorkerAssignmentIssueReportRequest,
    WorkerSelfAssignmentListResponse,
    WorkerSelfAssignmentResponse,
)
from app.services.worker_assignment_attachment_service import (
    upload_worker_assignment_attachment,
)
from app.services.worker_self_assignment_service import (
    accept_worker_assignment,
    complete_worker_assignment,
    get_worker_self_assignment,
    list_worker_self_assignments,
    report_worker_assignment_issue,
    start_worker_assignment,
)

router = APIRouter(
    prefix="/worker/assignments",
    tags=["Worker Assignments"],
)


@router.get("", response_model=WorkerSelfAssignmentListResponse)
def read_worker_assignments(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    assignment_status: WorkerAssignmentStatus | None = Query(
        default=None,
        alias="status",
    ),
    is_current: bool | None = Query(default=None),
    current_worker: Worker = Depends(get_current_worker),
    db: Session = Depends(get_db),
) -> WorkerSelfAssignmentListResponse:
    return list_worker_self_assignments(
        db,
        worker_id=current_worker.id,
        page=page,
        page_size=page_size,
        assignment_status=assignment_status,
        is_current=is_current,
    )


@router.get(
    "/{assignment_id}",
    response_model=WorkerSelfAssignmentResponse,
)
def read_worker_assignment(
    assignment_id: uuid.UUID,
    current_worker: Worker = Depends(get_current_worker),
    db: Session = Depends(get_db),
) -> WorkerSelfAssignmentResponse:
    return get_worker_self_assignment(
        db,
        worker_id=current_worker.id,
        assignment_id=assignment_id,
    )


@router.post(
    "/{assignment_id}/attachments",
    response_model=WorkerAssignmentAttachmentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_worker_assignment_attachment(
    assignment_id: uuid.UUID,
    file: UploadFile = File(...),
    current_worker: Worker = Depends(get_current_worker),
    db: Session = Depends(get_db),
) -> WorkerAssignmentAttachmentResponse:
    try:
        return await upload_worker_assignment_attachment(
            db,
            assignment_id=assignment_id,
            worker_id=current_worker.id,
            file=file,
        )
    finally:
        await file.close()


@router.patch(
    "/{assignment_id}/accept",
    response_model=WorkerSelfAssignmentResponse,
)
def patch_accept_worker_assignment(
    assignment_id: uuid.UUID,
    current_worker: Worker = Depends(get_current_worker),
    db: Session = Depends(get_db),
) -> WorkerSelfAssignmentResponse:
    return accept_worker_assignment(
        db,
        worker_id=current_worker.id,
        expected_token_version=current_worker.token_version,
        assignment_id=assignment_id,
    )


@router.patch(
    "/{assignment_id}/start",
    response_model=WorkerSelfAssignmentResponse,
)
def patch_start_worker_assignment(
    assignment_id: uuid.UUID,
    current_worker: Worker = Depends(get_current_worker),
    db: Session = Depends(get_db),
) -> WorkerSelfAssignmentResponse:
    return start_worker_assignment(
        db,
        worker_id=current_worker.id,
        expected_token_version=current_worker.token_version,
        assignment_id=assignment_id,
    )


@router.patch(
    "/{assignment_id}/complete",
    response_model=WorkerSelfAssignmentResponse,
)
def patch_complete_worker_assignment(
    assignment_id: uuid.UUID,
    current_worker: Worker = Depends(get_current_worker),
    db: Session = Depends(get_db),
) -> WorkerSelfAssignmentResponse:
    return complete_worker_assignment(
        db,
        worker_id=current_worker.id,
        expected_token_version=current_worker.token_version,
        assignment_id=assignment_id,
    )


@router.patch(
    "/{assignment_id}/report-issue",
    response_model=WorkerSelfAssignmentResponse,
)
def patch_report_worker_assignment_issue(
    assignment_id: uuid.UUID,
    payload: WorkerAssignmentIssueReportRequest,
    current_worker: Worker = Depends(get_current_worker),
    db: Session = Depends(get_db),
) -> WorkerSelfAssignmentResponse:
    return report_worker_assignment_issue(
        db,
        worker_id=current_worker.id,
        expected_token_version=current_worker.token_version,
        assignment_id=assignment_id,
        description=payload.description,
    )
