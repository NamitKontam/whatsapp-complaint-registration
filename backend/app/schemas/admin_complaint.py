
import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.models.complaint import ComplaintStatus
from app.models.complaint_message import MessageType


class CustomerSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str | None
    whatsapp_number: str


class ComplaintListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    complaint_number: str | None
    status: ComplaintStatus
    customer: CustomerSummary
    message_count: int
    created_at: datetime
    last_activity_at: datetime | None


class PaginationMetadata(BaseModel):
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    total_pages: int = Field(ge=0)


class ComplaintListResponse(BaseModel):
    items: list[ComplaintListItem]
    pagination: PaginationMetadata



class ComplaintMessageDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    message_type: MessageType

    text_content: str | None = None
    caption: str | None = None

    media_mime_type: str | None = None
    attachment_available: bool

    latitude: Decimal | None = None
    longitude: Decimal | None = None
    location_name: str | None = None
    location_address: str | None = None

    interactive_reply_type: str | None = None
    interactive_reply_id: str | None = None
    interactive_reply_title: str | None = None

    raw_type: str | None = None
    created_at: datetime


class ComplaintDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    complaint_number: str | None
    status: ComplaintStatus
    customer: CustomerSummary

    created_at: datetime
    last_activity_at: datetime | None
    completed_at: datetime | None

    messages: list[ComplaintMessageDetail]


class ComplaintStatusUpdateRequest(BaseModel):
    status: ComplaintStatus
    remarks: str | None = Field(default=None, max_length=2000)


class ComplaintStatusUpdateResponse(BaseModel):
    complaint_id: uuid.UUID
    old_status: ComplaintStatus
    new_status: ComplaintStatus
    remarks: str | None
    updated_at: datetime


class ComplaintStatusHistoryItem(BaseModel):
    id: uuid.UUID
    old_status: ComplaintStatus
    new_status: ComplaintStatus
    changed_by_admin_id: uuid.UUID
    changed_by_admin_name: str
    remarks: str | None
    created_at: datetime


class ComplaintStatusHistoryResponse(BaseModel):
    items: list[ComplaintStatusHistoryItem]


class DashboardSummary(BaseModel):
    total_complaints: int
    submitted: int
    under_review: int
    resolved: int
    rejected: int
