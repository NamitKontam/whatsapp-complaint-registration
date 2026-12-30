import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.complaint import ComplaintStatus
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


class WorkerAssignmentIssueReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1, max_length=500)

    @field_validator("description", mode="before")
    @classmethod
    def trim_description(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value


class WorkerSelfAssignmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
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
    complaint_id: uuid.UUID
    complaint_description: str
    complaint_category: str | None
    complaint_status: ComplaintStatus
    department_id: uuid.UUID
    department_name: str
    location_name: str | None
    location_address: str | None
    action_events: list[WorkerAssignmentActionEventResponse] = []


class WorkerSelfAssignmentListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[WorkerSelfAssignmentResponse]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
