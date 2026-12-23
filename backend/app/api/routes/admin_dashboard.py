from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin
from app.db.session import get_db
from app.models.admin import Admin
from app.schemas.admin_dashboard import DashboardSummaryResponse
from app.services.admin_dashboard_service import get_dashboard_summary
from app.services.complaint_access_service import get_complaint_access_scope

router = APIRouter(prefix="/admin/dashboard", tags=["Admin Dashboard"])


@router.get("/summary", response_model=DashboardSummaryResponse)
def read_dashboard_summary(
    recent_limit: int = Query(default=10, ge=1, le=50),
    current_admin: Admin = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> DashboardSummaryResponse:
    """Return complaint counts by status and recent complaints."""
    return get_dashboard_summary(
        db,
        access_scope=get_complaint_access_scope(db, current_admin),
        recent_limit=recent_limit,
    )
