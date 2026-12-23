import uuid
from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from app.models.complaint import ComplaintStatus
from app.models.complaint_message import MessageType
from app.models.outbound_whatsapp_message import OutboundMessageStatus


class ComplaintListItem(BaseModel):
    id: uuid.UUID
    complaint_number: str
    customer_name: str
    whatsapp_profile_name: str | None = None
    whatsapp_number: str
    status: ComplaintStatus
    created_at: datetime
    department_id: uuid.UUID | None = None
    department_name: str | None = None
    category_id: uuid.UUID | None = None
    category_name: str | None = None
    assigned_admin_id: uuid.UUID | None = None
    assigned_admin_name: str | None = None


class ComplaintListResponse(BaseModel):
    items: list[ComplaintListItem]
    total: int
    page: int
    page_size: int


class ComplaintMessageItem(BaseModel):
    id: uuid.UUID
    message_type: MessageType
    text_content: str | None = None
    media_id: str | None = None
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


class ConversationDirection(str, Enum):
    INBOUND = "INBOUND"
    OUTBOUND = "OUTBOUND"


class ConversationTimelineItem(BaseModel):
    id: uuid.UUID
    direction: ConversationDirection
    sender_label: str
    message_type: str
    text: str | None = None
    caption: str | None = None
    raw_type: str | None = None
    media_id: str | None = None
    media_mime_type: str | None = None
    has_media: bool = False
    latitude: Decimal | None = None
    longitude: Decimal | None = None
    location_name: str | None = None
    location_address: str | None = None
    interactive_reply_type: str | None = None
    interactive_reply_id: str | None = None
    interactive_reply_title: str | None = None
    interactive_buttons: list[dict[str, str]] | None = None
    interactive_list: dict[str, object] | None = None
    outbound_status: OutboundMessageStatus | None = None
    provider_status: str | None = None
    provider_status_timestamp: datetime | None = None
    effective_timestamp: datetime
    created_at: datetime


class ComplaintDetailResponse(BaseModel):
    id: uuid.UUID
    complaint_number: str
    customer_name: str
    whatsapp_profile_name: str | None = None
    whatsapp_number: str
    status: ComplaintStatus
    created_at: datetime
    department_id: uuid.UUID | None = None
    department_name: str | None = None
    category_id: uuid.UUID | None = None
    category_name: str | None = None
    assigned_admin_id: uuid.UUID | None = None
    assigned_admin_name: str | None = None
    messages: list[ComplaintMessageItem]
    timeline: list[ConversationTimelineItem] = Field(default_factory=list)


class ComplaintClassificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: uuid.UUID
    category_id: uuid.UUID


class ComplaintClassificationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    complaint_number: str
    department_id: uuid.UUID
    category_id: uuid.UUID
    assigned_admin_id: uuid.UUID | None
    status: ComplaintStatus


class ComplaintAssignmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    admin_id: uuid.UUID


class ComplaintAssignmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    complaint_number: str
    department_id: uuid.UUID
    category_id: uuid.UUID
    assigned_admin_id: uuid.UUID
    status: ComplaintStatus


class ComplaintStatusUpdateRequest(BaseModel):
    status: ComplaintStatus
    remarks: str | None = Field(default=None, max_length=2000)


class ComplaintStatusUpdateResponse(BaseModel):
    id: uuid.UUID
    complaint_number: str
    status: ComplaintStatus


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
