from datetime import UTC, datetime, timedelta

from app.api.routes.admin_dashboard import read_dashboard_summary
from app.models.complaint import Complaint, ComplaintStatus, ConversationState
from app.models.user import User
from app.schemas.admin_dashboard import DashboardSummaryResponse
from app.services.admin_dashboard_service import get_dashboard_summary


def test_dashboard_summary_counts_and_recent_complaints(db_session):
    user = User(
        whatsapp_number="919876543210",
        whatsapp_profile_name="Example WhatsApp",
    )
    db_session.add(user)
    db_session.flush()

    base_time = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
    complaints = [
        Complaint(
            user_id=user.id,
            complaint_number="CMP-2026-001",
            status=ComplaintStatus.SUBMITTED,
            conversation_state=ConversationState.COMPLETED,
            created_at=base_time,
        ),
        Complaint(
            user_id=user.id,
            complaint_number="CMP-2026-002",
            status=ComplaintStatus.UNDER_REVIEW,
            conversation_state=ConversationState.COMPLETED,
            created_at=base_time + timedelta(minutes=5),
        ),
        Complaint(
            user_id=user.id,
            complaint_number="CMP-2026-003",
            status=ComplaintStatus.RESOLVED,
            conversation_state=ConversationState.COMPLETED,
            created_at=base_time + timedelta(minutes=10),
        ),
        Complaint(
            user_id=user.id,
            complaint_number="CMP-2026-004",
            status=ComplaintStatus.REJECTED,
            conversation_state=ConversationState.COMPLETED,
            created_at=base_time + timedelta(minutes=15),
        ),
        # Draft and abandoned should not be included in dashboard totals
        Complaint(
            user_id=user.id,
            status=ComplaintStatus.DRAFT,
            conversation_state=ConversationState.AWAITING_COMPLAINT,
            created_at=base_time + timedelta(minutes=20),
        ),
    ]
    db_session.add_all(complaints)
    db_session.flush()

    summary = get_dashboard_summary(db_session, recent_limit=2)

    assert isinstance(summary, DashboardSummaryResponse)
    assert summary.total_complaints == 4
    assert summary.submitted == 1
    assert summary.under_review == 1
    assert summary.resolved == 1
    assert summary.rejected == 1
    assert len(summary.recent_complaints) == 2
    assert summary.recent_complaints[0].complaint_number == "CMP-2026-004"
    assert summary.recent_complaints[0].id == complaints[3].id
    assert summary.recent_complaints[0].customer_name == "Example WhatsApp"
    assert (
        summary.recent_complaints[0].whatsapp_profile_name
        == "Example WhatsApp"
    )
    assert summary.recent_complaints[0].status == ComplaintStatus.REJECTED


def test_dashboard_uses_profile_name_as_customer_name(db_session):
    user = User(
        whatsapp_number="919876543210",
        whatsapp_profile_name="WhatsApp Profile",
    )
    db_session.add(user)
    db_session.flush()
    complaint = Complaint(
        user_id=user.id,
        complaint_number="CMP-PROFILE-FALLBACK",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()

    summary = get_dashboard_summary(db_session)

    assert summary.recent_complaints[0].customer_name == "WhatsApp Profile"
    assert (
        summary.recent_complaints[0].whatsapp_profile_name
        == "WhatsApp Profile"
    )


def test_dashboard_falls_back_to_whatsapp_number_without_profile_name(
    db_session,
):
    user = User(
        whatsapp_number="919876543210",
    )
    db_session.add(user)
    db_session.flush()
    complaint = Complaint(
        user_id=user.id,
        complaint_number="CMP-PHONE-FALLBACK",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()

    summary = get_dashboard_summary(db_session)

    assert summary.recent_complaints[0].customer_name == user.whatsapp_number


def test_read_dashboard_summary_route(db_session):
    summary = read_dashboard_summary(recent_limit=5, db=db_session)
    assert isinstance(summary, DashboardSummaryResponse)
    assert summary.total_complaints == 0
    assert summary.recent_complaints == []
