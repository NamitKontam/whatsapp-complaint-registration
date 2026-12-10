import uuid

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin
from app.db.session import get_db
from app.models.admin import Admin
from app.models.complaint import ComplaintStatus
from app.schemas.admin_complaints import (
    ComplaintDetailResponse,
    ComplaintListResponse,
    ComplaintStatusHistoryResponse,
    ComplaintStatusUpdateRequest,
    ComplaintStatusUpdateResponse,
)
from app.services.admin_complaints_service import (
    get_complaint_detail,
    get_complaint_media_path,
    get_complaint_status_history,
    list_complaints,
    update_complaint_status,
)

router = APIRouter(prefix="/admin/complaints", tags=["Admin Complaints"])


@router.get("", response_model=ComplaintListResponse)
def read_complaints(
    q: str | None = Query(default=None),
    status: ComplaintStatus | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    _: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> ComplaintListResponse:
    """List complaints with search, status filter, and pagination."""
    return list_complaints(
        db,
        q=q,
        status_filter=status,
        page=page,
        page_size=page_size,
    )


@router.get("/{complaint_id}", response_model=ComplaintDetailResponse)
def read_complaint_detail(
    complaint_id: uuid.UUID,
    _: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> ComplaintDetailResponse:
    """Return full details and messages for a single complaint."""
    return get_complaint_detail(db, complaint_id=complaint_id)


@router.patch("/{complaint_id}/status", response_model=ComplaintStatusUpdateResponse)
def patch_complaint_status(
    complaint_id: uuid.UUID,
    payload: ComplaintStatusUpdateRequest,
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> ComplaintStatusUpdateResponse:
    """Update a complaint's status."""
    return update_complaint_status(
        db,
        complaint_id=complaint_id,
        new_status=payload.status,
        admin_id=current_admin.id,
        remarks=payload.remarks,
    )


@router.get(
    "/{complaint_id}/history",
    response_model=ComplaintStatusHistoryResponse,
)
def read_complaint_status_history(
    complaint_id: uuid.UUID,
    _: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> ComplaintStatusHistoryResponse:
    """Return the status change history for a complaint."""
    return get_complaint_status_history(
        db,
        complaint_id=complaint_id,
    )


@router.get("/{complaint_id}/attachments/{message_id}")
def read_complaint_media(
    complaint_id: uuid.UUID,
    message_id: uuid.UUID,
    _: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Securely stream an attachment belonging to a complaint."""
    file_path, mime_type = get_complaint_media_path(
        db,
        complaint_id=complaint_id,
        message_id=message_id,
    )
    return FileResponse(path=file_path, media_type=mime_type)
