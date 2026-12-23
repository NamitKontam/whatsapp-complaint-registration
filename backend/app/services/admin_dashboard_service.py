from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.complaint import Complaint, ComplaintStatus
from app.models.user import User
from app.schemas.admin_dashboard import (
    DashboardSummaryResponse,
    RecentComplaintItem,
)
from app.services.complaint_access_service import ComplaintAccessScope

_DASHBOARD_STATUSES = (
    ComplaintStatus.SUBMITTED,
    ComplaintStatus.UNDER_REVIEW,
    ComplaintStatus.RESOLVED,
    ComplaintStatus.REJECTED,
)


def get_dashboard_summary(
    db: Session,
    *,
    access_scope: ComplaintAccessScope,
    recent_limit: int = 10,
) -> DashboardSummaryResponse:
    """Calculate complaint statistics and retrieve recent complaints."""
    rows = db.execute(
        access_scope.apply(
            select(Complaint.status, func.count(Complaint.id))
            .where(Complaint.status.in_(_DASHBOARD_STATUSES))
        ).group_by(Complaint.status)
    ).all()

    counts = {status: 0 for status in _DASHBOARD_STATUSES}
    for status, count in rows:
        counts[status] = int(count)

    total_complaints = sum(counts.values())

    recent_rows = db.execute(
        access_scope.apply(
            select(Complaint, User)
            .join(User, Complaint.user_id == User.id)
            .where(Complaint.status.in_(_DASHBOARD_STATUSES))
        )
        .order_by(Complaint.created_at.desc())
        .limit(recent_limit)
    ).all()

    recent_complaints = [
        RecentComplaintItem(
            id=complaint.id,
            complaint_number=complaint.complaint_number or str(complaint.id),
            customer_name=user.whatsapp_profile_name or user.whatsapp_number,
            whatsapp_profile_name=user.whatsapp_profile_name,
            status=complaint.status,
            created_at=complaint.created_at,
        )
        for complaint, user in recent_rows
    ]

    return DashboardSummaryResponse(
        total_complaints=total_complaints,
        submitted=counts[ComplaintStatus.SUBMITTED],
        under_review=counts[ComplaintStatus.UNDER_REVIEW],
        resolved=counts[ComplaintStatus.RESOLVED],
        rejected=counts[ComplaintStatus.REJECTED],
        recent_complaints=recent_complaints,
    )
