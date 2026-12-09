from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.admin_dashboard import DashboardSummaryResponse
from app.services.admin_dashboard_service import get_dashboard_summary

router = APIRouter(prefix="/admin/dashboard", tags=["Admin Dashboard"])


@router.get("/summary", response_model=DashboardSummaryResponse)
def read_dashboard_summary(
    recent_limit: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
) -> DashboardSummaryResponse:
    """Return complaint counts by status and recent complaints."""
    return get_dashboard_summary(db, recent_limit=recent_limit)
