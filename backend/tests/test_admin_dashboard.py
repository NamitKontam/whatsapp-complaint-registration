from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.api.routes.admin_dashboard import read_dashboard_summary
from app.models.admin import Admin, AdminRole
from app.models.complaint import Complaint, ComplaintStatus, ConversationState
from app.models.complaint_category import ComplaintCategory
from app.models.department import Department
from app.models.department_category import DepartmentCategory
from app.models.department_membership import DepartmentMembership
from app.models.user import User
from app.schemas.admin_dashboard import DashboardSummaryResponse
from app.services.admin_dashboard_service import (
    get_dashboard_summary as _get_dashboard_summary,
)
from app.services.complaint_access_service import get_complaint_access_scope


def _create_admin(db_session, *, role):
    admin = Admin(
        name=f"Dashboard Admin {uuid4()}",
        email=f"dashboard-{uuid4()}@example.com",
        password_hash="dashboard-test-password-hash",
        role=role,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _super_admin_scope(db_session):
    admin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    return get_complaint_access_scope(db_session, admin)


def get_dashboard_summary(db_session, **kwargs):
    return _get_dashboard_summary(
        db_session,
        access_scope=_super_admin_scope(db_session),
        **kwargs,
    )


def _create_department(db_session, *, is_active=True):
    department = Department(
        name=f"Dashboard Department {uuid4()}",
        is_active=is_active,
    )
    db_session.add(department)
    db_session.flush()
    return department


def _create_dashboard_category(db_session):
    category = ComplaintCategory(
        name=f"Dashboard Category {uuid4()}",
        slug=f"dashboard-category-{uuid4()}",
    )
    db_session.add(category)
    db_session.flush()
    return category


def _add_department_category(db_session, department, category):
    db_session.add(
        DepartmentCategory(
            department_id=department.id,
            category_id=category.id,
        )
    )
    db_session.flush()


def _create_dashboard_complaint(
    db_session,
    *,
    status,
    department=None,
    category=None,
):
    user = User(whatsapp_number=f"91{uuid4().int % 10**10:010d}")
    db_session.add(user)
    db_session.flush()
    complaint = Complaint(
        user_id=user.id,
        complaint_number=f"CMP-DASH-{uuid4().hex[:12]}",
        status=status,
        conversation_state=ConversationState.COMPLETED,
        department_id=department.id if department else None,
        category_id=category.id if category else None,
    )
    db_session.add(complaint)
    db_session.flush()
    return complaint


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
    admin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    summary = read_dashboard_summary(
        recent_limit=5,
        current_admin=admin,
        db=db_session,
    )
    assert isinstance(summary, DashboardSummaryResponse)
    assert summary.total_complaints == 0
    assert summary.recent_complaints == []


def test_dashboard_summary_scopes_all_counts_and_recent_rows_by_department(
    db_session,
):
    admin = _create_admin(db_session, role=AdminRole.ADMIN)
    super_admin = _create_admin(db_session, role=AdminRole.SUPER_ADMIN)
    active_department = _create_department(db_session)
    other_department = _create_department(db_session)
    inactive_department = _create_department(db_session, is_active=False)
    category = _create_dashboard_category(db_session)
    for department in (
        active_department,
        other_department,
        inactive_department,
    ):
        _add_department_category(db_session, department, category)
    db_session.add_all(
        [
            DepartmentMembership(
                department_id=active_department.id,
                admin_id=admin.id,
            ),
            DepartmentMembership(
                department_id=inactive_department.id,
                admin_id=admin.id,
            ),
        ]
    )
    db_session.flush()

    visible_submitted = _create_dashboard_complaint(
        db_session,
        status=ComplaintStatus.SUBMITTED,
        department=active_department,
        category=category,
    )
    visible_under_review = _create_dashboard_complaint(
        db_session,
        status=ComplaintStatus.UNDER_REVIEW,
        department=active_department,
        category=category,
    )
    other_department_complaint = _create_dashboard_complaint(
        db_session,
        status=ComplaintStatus.RESOLVED,
        department=other_department,
        category=category,
    )
    inactive_department_complaint = _create_dashboard_complaint(
        db_session,
        status=ComplaintStatus.REJECTED,
        department=inactive_department,
        category=category,
    )
    unclassified_complaint = _create_dashboard_complaint(
        db_session,
        status=ComplaintStatus.SUBMITTED,
    )

    summary = read_dashboard_summary(
        recent_limit=10,
        current_admin=admin,
        db=db_session,
    )
    assert summary.total_complaints == 2
    assert summary.submitted == 1
    assert summary.under_review == 1
    assert summary.resolved == 0
    assert summary.rejected == 0
    assert {
        item.id for item in summary.recent_complaints
    } == {
        visible_submitted.id,
        visible_under_review.id,
    }

    global_summary = read_dashboard_summary(
        recent_limit=10,
        current_admin=super_admin,
        db=db_session,
    )
    assert global_summary.total_complaints == 5
    assert global_summary.submitted == 2
    assert global_summary.under_review == 1
    assert global_summary.resolved == 1
    assert global_summary.rejected == 1
    assert {
        item.id for item in global_summary.recent_complaints
    } == {
        visible_submitted.id,
        visible_under_review.id,
        other_department_complaint.id,
        inactive_department_complaint.id,
        unclassified_complaint.id,
    }
