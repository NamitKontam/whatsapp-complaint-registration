import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from app.models.complaint import ComplaintStatus
from app.models.complaint_message import MessageType


class ComplaintListItem(BaseModel):
    id: uuid.UUID
    complaint_number: str
    customer_name: str
    whatsapp_number: str
    status: ComplaintStatus
    message_count: int
    created_at: datetime
    last_activity_at: datetime | None = None


class ComplaintListResponse(BaseModel):
    items: list[ComplaintListItem]
    total: int
    page: int
    page_size: int


class ComplaintMessageItem(BaseModel):
    id: uuid.UUID
    message_type: MessageType

    text_content: str | None = None
    caption: str | None = None

    media_mime_type: str | None = None
    has_media: bool = False

    latitude: Decimal | None = None
    longitude: Decimal | None = None
    location_name: str | None = None
    location_address: str | None = None

    interactive_reply_type: str | None = None
    interactive_reply_id: str | None = None
    interactive_reply_title: str | None = None

    raw_type: str | None = None
    created_at: datetime


class ComplaintDetailResponse(BaseModel):
    id: uuid.UUID
    complaint_number: str
    customer_name: str
    whatsapp_number: str
    status: ComplaintStatus
    created_at: datetime
    last_activity_at: datetime | None = None
    completed_at: datetime | None = None
    messages: list[ComplaintMessageItem]


class ComplaintStatusUpdateRequest(BaseModel):
    status: ComplaintStatus
    remarks: str | None = Field(default=None, max_length=2000)


class ComplaintStatusUpdateResponse(BaseModel):
    id: uuid.UUID
    complaint_number: str
    status: ComplaintStatus
    old_status: ComplaintStatus
    remarks: str | None = None
    updated_at: datetime


class ComplaintStatusHistoryItem(BaseModel):
    id: uuid.UUID
    old_status: ComplaintStatus
    new_status: ComplaintStatus
    changed_by_admin_id: uuid.UUID
    changed_by_admin_name: str
    remarks: str | None = None
    created_at: datetime


class ComplaintStatusHistoryResponse(BaseModel):
    items: list[ComplaintStatusHistoryItem]