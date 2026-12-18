import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.complaint import ComplaintStatus


class RecentComplaintItem(BaseModel):
    id: uuid.UUID
    complaint_number: str
    customer_name: str
    whatsapp_profile_name: str | None = None
    status: ComplaintStatus
    created_at: datetime


class DashboardSummaryResponse(BaseModel):
    total_complaints: int
    submitted: int
    under_review: int
    resolved: int
    rejected: int
    recent_complaints: list[RecentComplaintItem]
