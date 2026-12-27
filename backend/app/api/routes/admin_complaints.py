import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin, require_admin_role
from app.db.session import get_db
from app.models.admin import Admin, AdminRole
from app.models.complaint import ComplaintStatus
from app.schemas.admin_complaints import (
    ComplaintAssignmentRequest,
    ComplaintAssignmentResponse,
    ComplaintClassificationRequest,
    ComplaintClassificationResponse,
    ComplaintDetailResponse,
    ComplaintListResponse,
    ComplaintStatusHistoryResponse,
    ComplaintStatusUpdateRequest,
    ComplaintStatusUpdateResponse,
)
from app.services.admin_complaints_service import (
    ComplaintSortField,
    ComplaintSortOrder,
    assign_complaint_admin,
    classify_complaint,
    get_complaint_detail,
    get_complaint_media_data,
    get_complaint_status_history,
    list_complaints,
    update_complaint_status,
)
from app.services.complaint_access_service import get_complaint_access_scope
from app.services.complaint_status_notification_service import (
    UnusableWhatsAppRecipientError,
)

router = APIRouter(prefix="/admin/complaints", tags=["Admin Complaints"])


@router.patch(
    "/{complaint_id}/assignment",
    response_model=ComplaintAssignmentResponse,
)
def patch_complaint_assignment(
    complaint_id: uuid.UUID,
    payload: ComplaintAssignmentRequest,
    current_admin: Admin = Depends(
        require_admin_role(AdminRole.SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
) -> ComplaintAssignmentResponse:
    """Assign or reassign a complaint to a department Admin."""
    return assign_complaint_admin(
        db,
        complaint_id=complaint_id,
        admin_id=payload.admin_id,
        changed_by_admin_id=current_admin.id,
    )


@router.patch(
    "/{complaint_id}/classification",
    response_model=ComplaintClassificationResponse,
)
def patch_complaint_classification(
    complaint_id: uuid.UUID,
    payload: ComplaintClassificationRequest,
    current_admin: Admin = Depends(
        require_admin_role(AdminRole.SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
) -> ComplaintClassificationResponse:
    """Classify or reclassify a complaint."""
    return classify_complaint(
        db,
        complaint_id=complaint_id,
        department_id=payload.department_id,
        category_id=payload.category_id,
        changed_by_admin_id=current_admin.id,
    )


@router.get("", response_model=ComplaintListResponse)
def read_complaints(
    q: str | None = Query(default=None),
    status: ComplaintStatus | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    sort_by: ComplaintSortField = Query(default="created_at"),
    sort_order: ComplaintSortOrder = Query(default="desc"),
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> ComplaintListResponse:
    """List complaints with search, status filter, sorting, and pagination."""
    return list_complaints(
        db,
        access_scope=get_complaint_access_scope(db, current_admin),
        q=q,
        status_filter=status,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.get("/{complaint_id}", response_model=ComplaintDetailResponse)
def read_complaint_detail(
    complaint_id: uuid.UUID,
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> ComplaintDetailResponse:
    """Return full details and messages for a single complaint."""
    return get_complaint_detail(
        db,
        complaint_id=complaint_id,
        access_scope=get_complaint_access_scope(db, current_admin),
    )


@router.patch("/{complaint_id}/status", response_model=ComplaintStatusUpdateResponse)
def patch_complaint_status(
    complaint_id: uuid.UUID,
    payload: ComplaintStatusUpdateRequest,
    current_admin: Admin = Depends(
        require_admin_role(AdminRole.ADMIN)
    ),
    db: Session = Depends(get_db),
) -> ComplaintStatusUpdateResponse:
    """Update a complaint's status."""
    try:
        return update_complaint_status(
            db,
            complaint_id=complaint_id,
            new_status=payload.status,
            admin_id=current_admin.id,
            actor_role=current_admin.role,
            access_scope=get_complaint_access_scope(db, current_admin),
            remarks=payload.remarks,
        )
    except UnusableWhatsAppRecipientError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get(
    "/{complaint_id}/history",
    response_model=ComplaintStatusHistoryResponse,
)
def read_complaint_status_history(
    complaint_id: uuid.UUID,
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> ComplaintStatusHistoryResponse:
    """Return the status change history for a complaint."""
    return get_complaint_status_history(
        db,
        complaint_id=complaint_id,
        access_scope=get_complaint_access_scope(db, current_admin),
    )


@router.get("/media/{message_id}", response_model=None)
async def read_complaint_media(
    message_id: uuid.UUID,
    request: Request,
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> FileResponse | Response:
    """Securely stream a complaint attachment."""
    media, mime_type = await get_complaint_media_data(
        db,
        message_id=message_id,
        access_scope=get_complaint_access_scope(db, current_admin),
    )
    if isinstance(media, Path):
        return FileResponse(path=media, media_type=mime_type)

    extension_by_mime_type = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "audio/aac": ".aac",
        "audio/amr": ".amr",
        "audio/mp4": ".m4a",
        "audio/mpeg": ".mp3",
        "audio/ogg": ".ogg",
    }
    extension = extension_by_mime_type.get(mime_type or "", "")
    filename = f"complaint-{message_id}{extension}"
    headers = {
        "Accept-Ranges": "bytes",
        "Content-Disposition": f'inline; filename="{filename}"',
    }

    range_header = request.headers.get("range")
    if range_header:
        range_value = range_header.strip()
        if not range_value.startswith("bytes="):
            raise HTTPException(
                status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
                headers={"Content-Range": f"bytes */{len(media)}"},
            )
        requested_range = range_value[6:]
        if "," in requested_range:
            raise HTTPException(
                status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
                headers={"Content-Range": f"bytes */{len(media)}"},
            )

        total = len(media)
        try:
            start_text, end_text = requested_range.split("-", 1)
            if start_text:
                start = int(start_text)
                end = int(end_text) if end_text else total - 1
            else:
                if not end_text:
                    raise ValueError
                suffix_length = int(end_text)
                if suffix_length <= 0:
                    raise ValueError
                start = max(total - suffix_length, 0)
                end = total - 1
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
                headers={"Content-Range": f"bytes */{len(media)}"},
            ) from None

        if start < 0 or end < start or start >= total:
            raise HTTPException(
                status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
                headers={"Content-Range": f"bytes */{total}"},
            )
        end = min(end, total - 1)
        range_headers = {
            **headers,
            "Content-Range": f"bytes {start}-{end}/{total}",
        }
        return Response(
            content=media[start:end + 1],
            status_code=status.HTTP_206_PARTIAL_CONTENT,
            media_type=mime_type,
            headers=range_headers,
        )

    return Response(
        content=media,
        media_type=mime_type,
        headers=headers,
    )
