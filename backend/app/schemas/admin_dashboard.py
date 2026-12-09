from datetime import datetime

from pydantic import BaseModel

from app.models.complaint import ComplaintStatus


class RecentComplaintItem(BaseModel):
    complaint_number: str
    customer_name: str
    status: ComplaintStatus
    created_at: datetime


class DashboardSummaryResponse(BaseModel):
    total_complaints: int
    submitted: int
    under_review: int
    resolved: int
    rejected: int
    recent_complaints: list[RecentComplaintItem]
