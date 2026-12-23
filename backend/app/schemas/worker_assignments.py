import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.worker_assignment import WorkerAssignmentStatus


class WorkerAssignmentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worker_id: uuid.UUID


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
    created_at: datetime
    updated_at: datetime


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
