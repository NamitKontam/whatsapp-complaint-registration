import logging
import uuid

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.worker_assignment import (
    WorkerAssignment,
    WorkerAssignmentStatus,
)
from app.models.worker_assignment_attachment import WorkerAssignmentAttachment
from app.schemas.worker_assignment_attachments import (
    WorkerAssignmentAttachmentResponse,
)
from app.services.supabase_storage_service import (
    SupabaseStorageError,
    SupabaseStorageHTTPError,
    get_supabase_storage_service,
)

MAX_WORKER_ATTACHMENT_SIZE_BYTES = 10 * 1024 * 1024
_MIME_TYPE_EXTENSIONS = {
    "application/pdf": ".pdf",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}

logger = logging.getLogger(__name__)


def _detect_attachment_mime_type(content: bytes) -> str | None:
    if (
        content.startswith(b"%PDF-")
        and b"%%EOF" in content[-1024:]
    ):
        return "application/pdf"

    if (
        len(content) >= 4
        and content.startswith(b"\xff\xd8\xff")
        and content.endswith(b"\xff\xd9")
    ):
        return "image/jpeg"

    png_signature = b"\x89PNG\r\n\x1a\n"
    if (
        len(content) >= 45
        and content.startswith(png_signature)
        and content[12:16] == b"IHDR"
        and b"IDAT" in content[33:-12]
        and content[-12:-8] == b"\x00\x00\x00\x00"
        and content[-8:-4] == b"IEND"
    ):
        return "image/png"

    if (
        len(content) >= 20
        and content[:4] == b"RIFF"
        and content[8:12] == b"WEBP"
        and int.from_bytes(content[4:8], "little") == len(content) - 8
        and content[12:16] in {b"VP8 ", b"VP8L", b"VP8X"}
        and int.from_bytes(content[16:20], "little") <= len(content) - 20
    ):
        return "image/webp"

    return None


def _original_filename(filename: str | None) -> str:
    normalized = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    if (
        not normalized
        or len(normalized) > 255
        or any(ord(character) < 32 or ord(character) == 127 for character in normalized)
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The attachment filename is invalid",
        )
    return normalized


def _attachment_response(
    attachment: WorkerAssignmentAttachment,
) -> WorkerAssignmentAttachmentResponse:
    return WorkerAssignmentAttachmentResponse(
        id=attachment.id,
        assignment_id=attachment.assignment_id,
        original_filename=attachment.original_filename,
        mime_type=attachment.mime_type,
        file_size_bytes=attachment.file_size_bytes,
        uploader_worker_id=attachment.uploader_worker_id,
        action_event_id=attachment.action_event_id,
        created_at=attachment.created_at,
    )


async def upload_worker_assignment_attachment(
    db: Session,
    *,
    assignment_id: uuid.UUID,
    worker_id: uuid.UUID,
    file: UploadFile,
) -> WorkerAssignmentAttachmentResponse:
    assignment = db.scalar(
        select(WorkerAssignment)
        .where(
            WorkerAssignment.id == assignment_id,
            WorkerAssignment.worker_id == worker_id,
        )
        .with_for_update()
    )
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Worker assignment not found",
        )
    if assignment.status not in {
        WorkerAssignmentStatus.ACCEPTED,
        WorkerAssignmentStatus.IN_PROGRESS,
    }:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Attachments can only be uploaded to active work",
        )

    original_filename = _original_filename(file.filename)
    content = await file.read(MAX_WORKER_ATTACHMENT_SIZE_BYTES + 1)
    if len(content) > MAX_WORKER_ATTACHMENT_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Attachments must be 10 MB or smaller",
        )
    if not content:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The attachment file is empty",
        )

    mime_type = _detect_attachment_mime_type(content)
    if mime_type is None:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only PDF, JPEG, PNG, and WebP attachments are supported",
        )

    storage = get_supabase_storage_service()
    storage_key = (
        f"worker/{assignment_id}/{uuid.uuid4().hex}"
        f"{_MIME_TYPE_EXTENSIONS[mime_type]}"
    )
    try:
        upload_result = await storage.upload(
            storage_key,
            content,
            content_type=mime_type,
        )
    except SupabaseStorageHTTPError as error:
        logger.warning(
            "Worker attachment storage upload failed: assignment_id=%s "
            "worker_id=%s status_code=%s",
            assignment_id,
            worker_id,
            error.status_code,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Attachment storage is unavailable",
        ) from None
    except SupabaseStorageError as error:
        logger.warning(
            "Worker attachment storage upload failed: assignment_id=%s "
            "worker_id=%s error_type=%s",
            assignment_id,
            worker_id,
            type(error).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Attachment storage is unavailable",
        ) from None

    attachment = WorkerAssignmentAttachment(
        assignment_id=assignment.id,
        storage_key=upload_result.storage_key,
        original_filename=original_filename,
        mime_type=mime_type,
        file_size_bytes=len(content),
        uploader_worker_id=worker_id,
    )
    db.add(attachment)
    try:
        db.flush()
        db.commit()
    except Exception as persistence_error:
        try:
            db.rollback()
        except Exception:
            logger.exception(
                "Worker attachment transaction rollback failed: "
                "assignment_id=%s worker_id=%s",
                assignment_id,
                worker_id,
            )
        try:
            await storage.delete(upload_result.storage_key)
        except Exception:
            logger.exception(
                "Worker attachment cleanup failed after persistence error: "
                "assignment_id=%s worker_id=%s",
                assignment_id,
                worker_id,
            )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save attachment metadata",
        ) from persistence_error

    return _attachment_response(attachment)
