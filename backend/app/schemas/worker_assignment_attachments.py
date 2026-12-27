import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class WorkerAssignmentAttachmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    assignment_id: uuid.UUID
    original_filename: str
    mime_type: str
    file_size_bytes: int = Field(gt=0, le=10 * 1024 * 1024)
    uploader_worker_id: uuid.UUID
    created_at: datetime
