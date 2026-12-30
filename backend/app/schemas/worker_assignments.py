import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.worker_assignment import WorkerAssignmentStatus
from app.schemas.worker_assignment_attachments import (
    WorkerAssignmentAttachmentResponse,
)


class WorkerAssignmentActionEventResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    action_type: WorkerAssignmentStatus
    comments: str | None
    occurred_at: datetime
    worker_id: uuid.UUID
    attachments: list[WorkerAssignmentAttachmentResponse] = []


class WorkerAssignmentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worker_id: uuid.UUID


class WorkerAssignmentReworkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rework_reason: str = Field(min_length=1, max_length=500)
    worker_id: uuid.UUID | None = None

    @field_validator("rework_reason", mode="before")
    @classmethod
    def trim_rework_reason(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value


class WorkerAssignmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    complaint_id: uuid.UUID
    worker_id: uuid.UUID
    worker_name: str
    worker_phone_number: str
    department_id: uuid.UUID
    department_name: str
    assigned_by_admin_id: uuid.UUID
    assigned_by_admin_name: str
    status: WorkerAssignmentStatus
    is_current: bool
    assigned_at: datetime
    accepted_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    issue_reported_at: datetime | None
    issue_description: str | None
    rework_reason: str | None
    rework_requested_at: datetime | None
    created_at: datetime
    updated_at: datetime
    action_events: list[WorkerAssignmentActionEventResponse] = []


class WorkerAssignmentHistoryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[WorkerAssignmentResponse]
    total: int = Field(ge=0)


class WorkerAssignmentListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[WorkerAssignmentResponse]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
