from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.dependencies import get_current_admin
from app.core import jwt as jwt_module
from app.core.jwt import create_access_token
from app.db.session import get_db
from app.main import app
from app.models.admin import Admin, AdminRole
from app.models.complaint import Complaint, ComplaintStatus, ConversationState
from app.models.complaint_category import ComplaintCategory
from app.models.complaint_message import ComplaintMessage, MessageType
from app.models.complaint_status_history import ComplaintStatusHistory
from app.models.department import Department
from app.models.department_category import DepartmentCategory
from app.models.department_membership import DepartmentMembership
from app.models.inbound_whatsapp_event import (
    InboundEventStatus,
    InboundEventType,
    InboundWhatsAppEvent,
)
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundWhatsAppMessage,
)
from app.models.unsupported_whatsapp_message import UnsupportedWhatsAppMessage
from app.models.user import User
from app.services import admin_complaints_service
from app.services.admin_complaints_service import (
    get_complaint_detail as _get_complaint_detail,
)
from app.services.admin_complaints_service import (
    get_complaint_status_history as _get_complaint_status_history,
)
from app.services.admin_complaints_service import (
    list_complaints as _list_complaints,
)
from app.services.admin_complaints_service import (
    update_complaint_status as _update_complaint_status,
)
from app.services.complaint_access_service import (
    get_complaint_access_scope,
)
from app.services.supabase_storage_service import SupabaseDownloadResult


@pytest.fixture
def admin_media_client(db_session, monkeypatch, tmp_path):
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    settings = SimpleNamespace(
        jwt_secret_key="test-media-endpoint-secret-value-32-bytes",
        jwt_algorithm="HS256",
        access_token_expire_minutes=30,
        media_storage_dir=media_dir,
    )
    monkeypatch.setattr(jwt_module, "get_settings", lambda: settings)
    monkeypatch.setattr(admin_complaints_service, "get_settings", lambda: settings)

    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        yield TestClient(app), media_dir
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)


def _create_media_admin(db_session, *, role=AdminRole.SUPER_ADMIN):
    admin = Admin(
        name="Media Admin",
        email=f"media-{uuid4()}@example.com",
        password_hash="test-hash",
        role=role,
        is_active=True,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def _super_admin_access_scope(db_session):
    admin = _create_media_admin(db_session, role=AdminRole.SUPER_ADMIN)
    return get_complaint_access_scope(db_session, admin)


def list_complaints(db_session, **kwargs):
    return _list_complaints(
        db_session,
        access_scope=_super_admin_access_scope(db_session),
        **kwargs,
    )


def get_complaint_detail(db_session, **kwargs):
    return _get_complaint_detail(
        db_session,
        access_scope=_super_admin_access_scope(db_session),
        **kwargs,
    )


def update_complaint_status(db_session, **kwargs):
    admin = db_session.get(Admin, kwargs["admin_id"])
    actor_role = admin.role if admin is not None else AdminRole.ADMIN
    return _update_complaint_status(
        db_session,
        access_scope=_super_admin_access_scope(db_session),
        actor_role=actor_role,
        **kwargs,
    )


def get_complaint_status_history(db_session, **kwargs):
    return _get_complaint_status_history(
        db_session,
        access_scope=_super_admin_access_scope(db_session),
        **kwargs,
    )


def _create_department(db_session, *, is_active=True):
    department = Department(
        name=f"Access Department {uuid4()}",
        is_active=is_active,
    )
    db_session.add(department)
    db_session.flush()
    return department


def _create_category(db_session):
    category = ComplaintCategory(
        name=f"Access Category {uuid4()}",
        slug=f"access-category-{uuid4()}",
    )
    db_session.add(category)
    db_session.flush()
    return category


def _create_department_category(db_session, department, category):
    mapping = DepartmentCategory(
        department_id=department.id,
        category_id=category.id,
    )
    db_session.add(mapping)
    db_session.flush()
    return mapping


def _create_membership(db_session, department, admin, *, is_active=True):
    membership = DepartmentMembership(
        department_id=department.id,
        admin_id=admin.id,
        is_active=is_active,
    )
    db_session.add(membership)
    db_session.flush()
    return membership


def _create_routed_complaint(
    db_session,
    department,
    category,
    *,
    assigned_admin=None,
    status=ComplaintStatus.SUBMITTED,
    complaint_number=None,
    profile_name=None,
):
    user = User(
        whatsapp_number=f"91{uuid4().int % 10**10:010d}",
        whatsapp_profile_name=profile_name,
    )
    db_session.add(user)
    db_session.flush()
    complaint = Complaint(
        user_id=user.id,
        complaint_number=complaint_number or f"CMP-ACCESS-{uuid4().hex[:12]}",
        department_id=department.id,
        category_id=category.id,
        assigned_admin_id=assigned_admin.id if assigned_admin else None,
        status=status,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()
    return complaint


def _create_media_message(
    db_session,
    *,
    storage_key,
    mime_type,
    complaint=None,
):
    if complaint is None:
        user = User(
            whatsapp_number=f"91{uuid4().int % 10**10:010d}",
        )
        db_session.add(user)
        db_session.flush()
        complaint = Complaint(
            user_id=user.id,
            complaint_number=f"CMP-MEDIA-{uuid4().hex[:12]}",
            status=ComplaintStatus.SUBMITTED,
            conversation_state=ConversationState.COMPLETED,
        )
        db_session.add(complaint)
        db_session.flush()
    message = ComplaintMessage(
        complaint_id=complaint.id,
        whatsapp_message_id=f"wamid.media-{uuid4()}",
        message_type=(
            MessageType.IMAGE
            if mime_type.startswith("image/")
            else MessageType.AUDIO
        ),
        media_id=f"meta-{uuid4()}",
        media_mime_type=mime_type,
        media_storage_key=storage_key,
    )
    db_session.add(message)
    db_session.flush()
    return message


def _media_auth_headers(admin):
    return {
        "Authorization": (
            f"Bearer {create_access_token(str(admin.id), admin.token_version)}"
        ),
    }


def test_list_complaints_search_filter_and_pagination(db_session):
    user = User(
        whatsapp_number="919876543210",
        whatsapp_profile_name="Alice WhatsApp",
    )
    db_session.add(user)
    db_session.flush()

    c1 = Complaint(
        user_id=user.id,
        complaint_number="CMP-2026-101",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
        created_at=datetime(2026, 12, 9, 10, 0, tzinfo=UTC),
    )
    c2 = Complaint(
        user_id=user.id,
        complaint_number="CMP-2026-102",
        status=ComplaintStatus.RESOLVED,
        conversation_state=ConversationState.COMPLETED,
        created_at=datetime(2026, 12, 9, 11, 0, tzinfo=UTC),
    )
    db_session.add_all([c1, c2])
    db_session.flush()

    all_res = list_complaints(db_session, page=1, page_size=10)
    assert all_res.total == 2
    assert all_res.items[0].complaint_number == "CMP-2026-102"
    assert all_res.items[0].customer_name == "Alice WhatsApp"
    assert all_res.items[0].whatsapp_profile_name == "Alice WhatsApp"

    profile_search = list_complaints(db_session, q="Alice WhatsApp")
    assert profile_search.total == 2
    assert all(item.customer_name == "Alice WhatsApp" for item in profile_search.items)

    number_search = list_complaints(db_session, q="9876543210")
    assert number_search.total == 2

    filtered = list_complaints(
        db_session,
        q="101",
        status_filter=ComplaintStatus.SUBMITTED,
    )
    assert filtered.total == 1
    assert filtered.items[0].complaint_number == "CMP-2026-101"


def test_missing_profile_name_falls_back_to_whatsapp_number(db_session):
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

    complaints = list_complaints(db_session)
    detail = get_complaint_detail(db_session, complaint_id=complaint.id)

    assert complaints.items[0].customer_name == user.whatsapp_number
    assert detail.customer_name == user.whatsapp_number
    for item in (complaints.items[0], detail):
        assert item.department_id is None
        assert item.department_name is None
        assert item.category_id is None
        assert item.category_name is None
        assert item.assigned_admin_id is None
        assert item.assigned_admin_name is None


def test_complaint_list_and_detail_include_routing_display_fields(db_session):
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_department_category(db_session, department, category)
    assigned_admin = _create_media_admin(db_session, role=AdminRole.ADMIN)
    _create_membership(db_session, department, assigned_admin)
    complaint = _create_routed_complaint(
        db_session,
        department,
        category,
        assigned_admin=assigned_admin,
    )

    listed = list_complaints(db_session)
    detail = get_complaint_detail(db_session, complaint_id=complaint.id)

    for item in (listed.items[0], detail):
        assert item.department_id == department.id
        assert item.department_name == department.name
        assert item.category_id == category.id
        assert item.category_name == category.name
        assert item.assigned_admin_id == assigned_admin.id
        assert item.assigned_admin_name == assigned_admin.name


def test_list_complaints_sorts_before_pagination_with_stable_ties(db_session):
    user = User(
        whatsapp_number=f"91{uuid4().int % 10**10:010d}",
    )
    db_session.add(user)
    db_session.flush()

    suffix = uuid4().hex[:8]
    older = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    newer = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
    complaints = [
        Complaint(
            user_id=user.id,
            complaint_number=f"CMP-C-{suffix}",
            status=ComplaintStatus.SUBMITTED,
            conversation_state=ConversationState.COMPLETED,
            created_at=older,
        ),
        Complaint(
            user_id=user.id,
            complaint_number=f"CMP-A-{suffix}",
            status=ComplaintStatus.SUBMITTED,
            conversation_state=ConversationState.COMPLETED,
            created_at=newer,
        ),
        Complaint(
            user_id=user.id,
            complaint_number=f"CMP-B-{suffix}",
            status=ComplaintStatus.SUBMITTED,
            conversation_state=ConversationState.COMPLETED,
            created_at=newer,
        ),
    ]
    db_session.add_all(complaints)
    db_session.flush()

    by_number = {
        complaint.complaint_number[4]: complaint
        for complaint in complaints
    }
    tied_ids = sorted(
        (by_number["A"].id, by_number["B"].id),
        key=str,
    )

    created_ascending = list_complaints(
        db_session,
        sort_by="created_at",
        sort_order="asc",
    )
    assert [
        item.complaint_number
        for item in created_ascending.items
    ] == [
        f"CMP-C-{suffix}",
        *[
            by_number[letter].complaint_number
            for complaint_id in tied_ids
            for letter in ("A", "B")
            if by_number[letter].id == complaint_id
        ],
    ]

    created_descending = list_complaints(
        db_session,
        sort_by="created_at",
        sort_order="desc",
    )
    assert [
        item.complaint_number
        for item in created_descending.items
    ] == [
        *[
            by_number[letter].complaint_number
            for complaint_id in tied_ids
            for letter in ("A", "B")
            if by_number[letter].id == complaint_id
        ],
        f"CMP-C-{suffix}",
    ]

    first_page = list_complaints(
        db_session,
        page=1,
        page_size=2,
        sort_by="complaint_number",
        sort_order="asc",
    )
    second_page = list_complaints(
        db_session,
        page=2,
        page_size=2,
        sort_by="complaint_number",
        sort_order="asc",
    )
    assert [item.complaint_number for item in first_page.items] == [
        f"CMP-A-{suffix}",
        f"CMP-B-{suffix}",
    ]
    assert [item.complaint_number for item in second_page.items] == [
        f"CMP-C-{suffix}",
    ]
    assert first_page.total == second_page.total == 3


def test_complaint_list_sort_query_only_accepts_supported_values(
    admin_media_client,
    db_session,
):
    client, _ = admin_media_client
    admin = _create_media_admin(db_session)
    headers = _media_auth_headers(admin)

    for sort_by in ("created_at", "complaint_number"):
        response = client.get(
            "/api/admin/complaints",
            params={"sort_by": sort_by, "sort_order": "asc"},
            headers=headers,
        )
        assert response.status_code == 200

    invalid = client.get(
        "/api/admin/complaints",
        params={"sort_by": "whatsapp_number"},
        headers=headers,
    )
    assert invalid.status_code == 422

    invalid_order = client.get(
        "/api/admin/complaints",
        params={"sort_order": "newest"},
        headers=headers,
    )
    assert invalid_order.status_code == 422


def test_get_complaint_detail_and_update_status(db_session):
    user = User(whatsapp_number="919876543211")
    admin = Admin(
        name="Status Admin",
        email="status.admin@example.com",
        password_hash="test-hash",
        role=AdminRole.ADMIN,
    )
    db_session.add_all([user, admin])
    db_session.flush()

    complaint = Complaint(
        user_id=user.id,
        complaint_number="CMP-2026-103",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()

    msg = ComplaintMessage(
        complaint_id=complaint.id,
        whatsapp_message_id="wamid.detail-1",
        message_type=MessageType.TEXT,
        text_content="Streetlight is broken",
    )
    db_session.add(msg)
    db_session.flush()

    detail = get_complaint_detail(db_session, complaint_id=complaint.id)
    assert detail.complaint_number == "CMP-2026-103"
    assert len(detail.messages) == 1
    assert detail.messages[0].text_content == "Streetlight is broken"
    assert len(detail.timeline) == 1
    assert detail.timeline[0].direction.value == "INBOUND"
    assert detail.timeline[0].text == "Streetlight is broken"

    updated = update_complaint_status(
        db_session,
        complaint_id=complaint.id,
        new_status=ComplaintStatus.UNDER_REVIEW,
        admin_id=admin.id,
    )
    assert updated.status == ComplaintStatus.UNDER_REVIEW


def test_complaint_detail_api_serializes_existing_and_interactive_message_fields(
    db_session,
):
    user = User(
        whatsapp_number="919876543219",
        whatsapp_profile_name="Taylor WhatsApp",
    )
    admin = Admin(
        name="Detail Admin",
        email="detail.admin@example.com",
        password_hash="test-hash",
        role=AdminRole.SUPER_ADMIN,
    )
    db_session.add_all([user, admin])
    db_session.flush()

    complaint = Complaint(
        user_id=user.id,
        complaint_number="CMP-DETAIL-MESSAGES",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()

    db_session.add_all(
        [
            ComplaintMessage(
                complaint_id=complaint.id,
                whatsapp_message_id="wamid.detail-text",
                message_type=MessageType.TEXT,
                text_content="Water is leaking.",
                raw_type="text",
            ),
            ComplaintMessage(
                complaint_id=complaint.id,
                whatsapp_message_id="wamid.detail-yes",
                message_type=MessageType.OTHER,
                interactive_reply_type="BUTTON",
                interactive_reply_id="complaint_add_more",
                interactive_reply_title="Yes",
                raw_type="interactive",
            ),
            ComplaintMessage(
                complaint_id=complaint.id,
                whatsapp_message_id="wamid.detail-no",
                message_type=MessageType.OTHER,
                interactive_reply_type="BUTTON",
                interactive_reply_id="complaint_submit",
                interactive_reply_title="No",
                raw_type="interactive",
            ),
            ComplaintMessage(
                complaint_id=complaint.id,
                whatsapp_message_id="wamid.detail-unsupported",
                message_type=MessageType.OTHER,
                raw_type="sticker",
            ),
        ]
    )
    db_session.flush()

    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_admin] = lambda: admin
    try:
        response = TestClient(app).get(
            f"/api/admin/complaints/{complaint.id}"
        )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)

    assert response.status_code == 200
    assert response.json()["customer_name"] == "Taylor WhatsApp"
    assert response.json()["whatsapp_profile_name"] == "Taylor WhatsApp"
    messages = response.json()["messages"]
    text_message = next(item for item in messages if item["text_content"])
    yes_reply = next(
        item for item in messages if item["interactive_reply_title"] == "Yes"
    )
    no_reply = next(
        item for item in messages if item["interactive_reply_title"] == "No"
    )
    unsupported_message = next(
        item for item in messages if item["raw_type"] == "sticker"
    )
    assert text_message["text_content"] == "Water is leaking."
    assert text_message["message_type"] == "TEXT"
    assert text_message["raw_type"] == "text"
    assert yes_reply["interactive_reply_type"] == "BUTTON"
    assert yes_reply["interactive_reply_id"] == "complaint_add_more"
    assert no_reply["interactive_reply_type"] == "BUTTON"
    assert no_reply["interactive_reply_id"] == "complaint_submit"
    assert unsupported_message["text_content"] is None


def test_complaint_media_endpoint_retrieves_supabase_media(
    admin_media_client,
    db_session,
    monkeypatch,
):
    client, _ = admin_media_client
    admin = _create_media_admin(db_session)
    message = _create_media_message(
        db_session,
        storage_key="whatsapp/complaint-id/generated.jpg",
        mime_type="image/jpeg",
    )

    class MockStorage:
        async def download(self, storage_key):
            assert storage_key == "whatsapp/complaint-id/generated.jpg"
            return SupabaseDownloadResult(
                content=b"supabase-image",
                size_bytes=15,
            )

    monkeypatch.setattr(
        admin_complaints_service,
        "get_supabase_storage_service",
        lambda: MockStorage(),
    )

    response = client.get(
        f"/api/admin/complaints/media/{message.id}",
        headers=_media_auth_headers(admin),
    )

    assert response.status_code == 200
    assert response.content == b"supabase-image"
    assert response.headers["content-type"] == "image/jpeg"


def test_complaint_media_endpoint_requires_admin_authentication(
    admin_media_client,
    db_session,
):
    client, _ = admin_media_client
    message = _create_media_message(
        db_session,
        storage_key="image.jpg",
        mime_type="image/jpeg",
    )

    response = client.get(f"/api/admin/complaints/media/{message.id}")

    assert response.status_code == 401


def test_complaint_status_history_endpoint_requires_admin_authentication(
    admin_media_client,
    db_session,
):
    client, _ = admin_media_client
    complaint, _, _ = _create_status_history_subject(db_session)

    response = client.get(
        f"/api/admin/complaints/{complaint.id}/history",
    )

    assert response.status_code == 401


def test_super_admin_can_access_complaints_across_departments_and_unclassified(
    admin_media_client,
    db_session,
):
    client, media_dir = admin_media_client
    admin = _create_media_admin(db_session, role=AdminRole.SUPER_ADMIN)
    first_department = _create_department(db_session)
    second_department = _create_department(db_session)
    category = _create_category(db_session)
    _create_department_category(db_session, first_department, category)
    _create_department_category(db_session, second_department, category)
    assigned_admin = _create_media_admin(db_session, role=AdminRole.ADMIN)
    _create_membership(db_session, first_department, assigned_admin)
    first_complaint = _create_routed_complaint(
        db_session,
        first_department,
        category,
        assigned_admin=assigned_admin,
        profile_name="First Department Customer",
    )
    second_complaint = _create_routed_complaint(
        db_session,
        second_department,
        category,
        profile_name="Second Department Customer",
    )
    db_session.add(
        ComplaintStatusHistory(
            complaint_id=second_complaint.id,
            old_status=ComplaintStatus.SUBMITTED.value,
            new_status=ComplaintStatus.UNDER_REVIEW.value,
            changed_by_admin_id=admin.id,
        )
    )
    unclassified_user = User(
        whatsapp_number=f"91{uuid4().int % 10**10:010d}",
        whatsapp_profile_name="Unclassified Customer",
    )
    db_session.add(unclassified_user)
    db_session.flush()
    unclassified_complaint = Complaint(
        user_id=unclassified_user.id,
        complaint_number=f"CMP-UNCLASSIFIED-{uuid4().hex[:8]}",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(unclassified_complaint)
    db_session.flush()

    storage_key = f"{uuid4().hex}.jpg"
    media_bytes = b"operational-image"
    message = _create_media_message(
        db_session,
        storage_key=storage_key,
        mime_type="image/jpeg",
        complaint=second_complaint,
    )
    (media_dir / storage_key).write_bytes(media_bytes)
    headers = _media_auth_headers(admin)

    dashboard = client.get(
        "/api/admin/dashboard/summary",
        headers=headers,
    )
    complaint_list = client.get(
        "/api/admin/complaints",
        headers=headers,
    )

    assert dashboard.status_code == 200
    assert complaint_list.status_code == 200
    assert complaint_list.json()["total"] == 3
    assert {
        item["id"] for item in complaint_list.json()["items"]
    } == {
        str(first_complaint.id),
        str(second_complaint.id),
        str(unclassified_complaint.id),
    }
    assert dashboard.json()["total_complaints"] == 3
    assert {
        item["id"] for item in dashboard.json()["recent_complaints"]
    } == {
        str(first_complaint.id),
        str(second_complaint.id),
        str(unclassified_complaint.id),
    }
    for complaint in (
        first_complaint,
        second_complaint,
        unclassified_complaint,
    ):
        detail = client.get(
            f"/api/admin/complaints/{complaint.id}",
            headers=headers,
        )
        assert detail.status_code == 200
    cross_department_history = client.get(
        f"/api/admin/complaints/{second_complaint.id}/history",
        headers=headers,
    )
    assert cross_department_history.status_code == 200
    assert len(cross_department_history.json()["items"]) == 1

    status_update = client.patch(
        f"/api/admin/complaints/{unclassified_complaint.id}/status",
        headers=headers,
        json={"status": ComplaintStatus.UNDER_REVIEW.value},
    )
    assert status_update.status_code == 403

    history = client.get(
        f"/api/admin/complaints/{unclassified_complaint.id}/history",
        headers=headers,
    )
    assert history.status_code == 200
    assert history.json()["items"] == []

    media = client.get(
        f"/api/admin/complaints/media/{message.id}",
        headers=headers,
    )
    assert media.status_code == 200
    assert media.content == media_bytes
    assert media.headers["content-type"] == "image/jpeg"

@pytest.mark.parametrize(
    "target_status",
    [ComplaintStatus.RESOLVED, ComplaintStatus.REJECTED],
)
def test_super_admin_cannot_resolve_or_reject_complaints(
    admin_media_client,
    db_session,
    target_status,
):
    client, _ = admin_media_client
    superadmin = _create_media_admin(db_session, role=AdminRole.SUPER_ADMIN)
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_department_category(db_session, department, category)
    complaint = _create_routed_complaint(
        db_session,
        department,
        category,
        status=ComplaintStatus.UNDER_REVIEW,
    )

    response = client.patch(
        f"/api/admin/complaints/{complaint.id}/status",
        headers=_media_auth_headers(superadmin),
        json={"status": target_status.value},
    )

    assert response.status_code == 403
    db_session.refresh(complaint)
    assert complaint.status is ComplaintStatus.UNDER_REVIEW


def test_regular_admin_list_scopes_all_active_memberships_before_pagination(
    admin_media_client,
    db_session,
):
    client, _ = admin_media_client
    admin = _create_media_admin(db_session, role=AdminRole.ADMIN)
    assigned_admin = _create_media_admin(db_session, role=AdminRole.ADMIN)
    first_department = _create_department(db_session)
    second_department = _create_department(db_session)
    other_department = _create_department(db_session)
    inactive_department = _create_department(db_session, is_active=False)
    category = _create_category(db_session)
    for department in (
        first_department,
        second_department,
        other_department,
        inactive_department,
    ):
        _create_department_category(db_session, department, category)
    _create_membership(db_session, first_department, admin)
    _create_membership(db_session, second_department, admin)
    _create_membership(db_session, inactive_department, admin)
    _create_membership(db_session, first_department, assigned_admin)
    first_complaint = _create_routed_complaint(
        db_session,
        first_department,
        category,
        assigned_admin=assigned_admin,
        complaint_number="CMP-SCOPE-A",
        profile_name="Visible Scope A",
    )
    second_complaint = _create_routed_complaint(
        db_session,
        second_department,
        category,
        status=ComplaintStatus.UNDER_REVIEW,
        complaint_number="CMP-SCOPE-B",
        profile_name="Visible Scope B",
    )
    other_complaint = _create_routed_complaint(
        db_session,
        other_department,
        category,
        complaint_number="CMP-SCOPE-C",
        profile_name="Visible Scope C",
    )
    inactive_complaint = _create_routed_complaint(
        db_session,
        inactive_department,
        category,
        complaint_number="CMP-SCOPE-D",
        profile_name="Visible Scope D",
    )
    unclassified_user = User(
        whatsapp_number=f"91{uuid4().int % 10**10:010d}",
        whatsapp_profile_name="Visible Scope E",
    )
    db_session.add(unclassified_user)
    db_session.flush()
    unclassified_complaint = Complaint(
        user_id=unclassified_user.id,
        complaint_number="CMP-SCOPE-E",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(unclassified_complaint)
    db_session.flush()

    headers = _media_auth_headers(admin)
    first_page = client.get(
        "/api/admin/complaints",
        params={
            "q": "Visible Scope",
            "page": 1,
            "page_size": 1,
            "sort_by": "complaint_number",
            "sort_order": "asc",
            "department_id": str(other_department.id),
        },
        headers=headers,
    )
    second_page = client.get(
        "/api/admin/complaints",
        params={
            "q": "Visible Scope",
            "page": 2,
            "page_size": 1,
            "sort_by": "complaint_number",
            "sort_order": "asc",
        },
        headers=headers,
    )
    filtered = client.get(
        "/api/admin/complaints",
        params={"status": ComplaintStatus.UNDER_REVIEW.value},
        headers=headers,
    )

    assert first_page.status_code == second_page.status_code == 200
    assert first_page.json()["total"] == second_page.json()["total"] == 2
    assert first_page.json()["items"][0]["id"] == str(first_complaint.id)
    assert second_page.json()["items"][0]["id"] == str(second_complaint.id)
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["id"] == str(second_complaint.id)
    assert other_complaint.id not in {
        UUID(item["id"]) for item in first_page.json()["items"]
    }
    assert inactive_complaint.id not in {
        UUID(item["id"]) for item in first_page.json()["items"]
    }
    assert unclassified_complaint.id not in {
        UUID(item["id"]) for item in first_page.json()["items"]
    }


def test_regular_admin_cannot_read_or_update_out_of_scope_complaints_and_membership_changes_apply(
    admin_media_client,
    db_session,
):
    client, media_dir = admin_media_client
    admin = _create_media_admin(db_session, role=AdminRole.ADMIN)
    assigned_admin = _create_media_admin(db_session, role=AdminRole.ADMIN)
    active_department = _create_department(db_session)
    other_department = _create_department(db_session)
    inactive_department = _create_department(db_session, is_active=False)
    category = _create_category(db_session)
    for department in (
        active_department,
        other_department,
        inactive_department,
    ):
        _create_department_category(db_session, department, category)
    active_membership = _create_membership(
        db_session,
        active_department,
        admin,
    )
    _create_membership(db_session, inactive_department, admin)
    _create_membership(db_session, active_department, assigned_admin)
    visible_complaint = _create_routed_complaint(
        db_session,
        active_department,
        category,
        assigned_admin=assigned_admin,
    )
    visible_storage_key = f"{uuid4().hex}.jpg"
    visible_message = _create_media_message(
        db_session,
        storage_key=visible_storage_key,
        mime_type="image/jpeg",
        complaint=visible_complaint,
    )
    visible_media = b"visible-department-media"
    (media_dir / visible_storage_key).write_bytes(visible_media)
    foreign_complaint = _create_routed_complaint(
        db_session,
        other_department,
        category,
    )
    inactive_complaint = _create_routed_complaint(
        db_session,
        inactive_department,
        category,
    )
    unclassified_user = User(
        whatsapp_number=f"91{uuid4().int % 10**10:010d}",
    )
    db_session.add(unclassified_user)
    db_session.flush()
    unclassified_complaint = Complaint(
        user_id=unclassified_user.id,
        complaint_number=f"CMP-UNCLASSIFIED-{uuid4().hex[:8]}",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(unclassified_complaint)
    db_session.flush()
    db_session.add(
        ComplaintStatusHistory(
            complaint_id=foreign_complaint.id,
            old_status=ComplaintStatus.SUBMITTED.value,
            new_status=ComplaintStatus.UNDER_REVIEW.value,
            changed_by_admin_id=admin.id,
        )
    )
    storage_key = f"{uuid4().hex}.jpg"
    foreign_message = _create_media_message(
        db_session,
        storage_key=storage_key,
        mime_type="image/jpeg",
        complaint=foreign_complaint,
    )
    secret_media = b"foreign-department-media"
    (media_dir / storage_key).write_bytes(secret_media)
    headers = _media_auth_headers(admin)

    visible_detail = client.get(
        f"/api/admin/complaints/{visible_complaint.id}",
        headers=headers,
    )
    assert visible_detail.status_code == 200
    for complaint in (foreign_complaint, inactive_complaint, unclassified_complaint):
        response = client.get(
            f"/api/admin/complaints/{complaint.id}",
            headers=headers,
        )
        assert response.status_code == 404

    status_update = client.patch(
        f"/api/admin/complaints/{foreign_complaint.id}/status",
        headers=headers,
        json={"status": ComplaintStatus.UNDER_REVIEW.value},
    )
    history = client.get(
        f"/api/admin/complaints/{foreign_complaint.id}/history",
        headers=headers,
    )
    media = client.get(
        f"/api/admin/complaints/media/{foreign_message.id}",
        headers=headers,
    )
    assert status_update.status_code == history.status_code == media.status_code == 404
    assert secret_media not in media.content
    db_session.refresh(foreign_complaint)
    assert foreign_complaint.status == ComplaintStatus.SUBMITTED

    authorized_update = client.patch(
        f"/api/admin/complaints/{visible_complaint.id}/status",
        headers=headers,
        json={"status": ComplaintStatus.UNDER_REVIEW.value},
    )
    authorized_history = client.get(
        f"/api/admin/complaints/{visible_complaint.id}/history",
        headers=headers,
    )
    authorized_media = client.get(
        f"/api/admin/complaints/media/{visible_message.id}",
        headers=headers,
    )
    assert authorized_update.status_code == 200
    assert authorized_history.status_code == 200
    assert len(authorized_history.json()["items"]) == 1
    assert authorized_media.status_code == 200
    assert authorized_media.content == visible_media

    active_membership.is_active = False
    db_session.flush()
    assert client.get(
        f"/api/admin/complaints/{visible_complaint.id}",
        headers=headers,
    ).status_code == 404

    active_membership.is_active = True
    db_session.flush()
    assert client.get(
        f"/api/admin/complaints/{visible_complaint.id}",
        headers=headers,
    ).status_code == 200

    active_department.is_active = False
    db_session.flush()
    assert client.get(
        f"/api/admin/complaints/{visible_complaint.id}",
        headers=headers,
    ).status_code == 404

    active_department.is_active = True
    db_session.flush()
    assert client.get(
        f"/api/admin/complaints/{visible_complaint.id}",
        headers=headers,
    ).status_code == 200


@pytest.mark.parametrize(
    ("mime_type", "storage_key", "content"),
    [
        ("image/jpeg", "image.jpg", b"\xff\xd8image-bytes\xff\xd9"),
        ("audio/ogg", "audio.ogg", b"OggS-audio-bytes"),
    ],
)
def test_authenticated_admin_can_retrieve_media_bytes_with_stored_mime_type(
    admin_media_client,
    db_session,
    mime_type,
    storage_key,
    content,
):
    client, media_dir = admin_media_client
    admin = _create_media_admin(db_session)
    message = _create_media_message(
        db_session,
        storage_key=storage_key,
        mime_type=mime_type,
    )
    (media_dir / storage_key).write_bytes(content)

    response = client.get(
        f"/api/admin/complaints/media/{message.id}",
        headers=_media_auth_headers(admin),
    )

    assert response.status_code == 200
    assert response.content == content
    assert response.headers["content-type"] == mime_type


def test_supabase_complaint_media_endpoint_supports_byte_range_requests(
    admin_media_client,
    db_session,
    monkeypatch,
):
    client, _ = admin_media_client
    admin = _create_media_admin(db_session)
    content = b"0123456789"
    message = _create_media_message(
        db_session,
        storage_key="whatsapp/complaint-id/range.ogg",
        mime_type="audio/ogg",
    )

    class MockStorage:
        async def download(self, storage_key):
            assert storage_key == "whatsapp/complaint-id/range.ogg"
            return SupabaseDownloadResult(
                content=content,
                size_bytes=len(content),
            )

    monkeypatch.setattr(
        admin_complaints_service,
        "get_supabase_storage_service",
        lambda: MockStorage(),
    )

    response = client.get(
        f"/api/admin/complaints/media/{message.id}",
        headers={
            **_media_auth_headers(admin),
            "Range": "bytes=2-5",
        },
    )

    assert response.status_code == 206
    assert response.content == content[2:6]
    assert response.headers["content-type"] == "audio/ogg"
    assert response.headers["content-range"] == "bytes 2-5/10"
    assert response.headers["accept-ranges"] == "bytes"
    assert "range.ogg" not in response.headers["content-disposition"]
    assert f"complaint-{message.id}.ogg" in response.headers["content-disposition"]


def test_complaint_media_endpoint_supports_byte_range_requests(
    admin_media_client,
    db_session,
):
    client, media_dir = admin_media_client
    admin = _create_media_admin(db_session)
    content = b"0123456789"
    message = _create_media_message(
        db_session,
        storage_key="range-image.jpg",
        mime_type="image/jpeg",
    )
    (media_dir / "range-image.jpg").write_bytes(content)

    response = client.get(
        f"/api/admin/complaints/media/{message.id}",
        headers={
            **_media_auth_headers(admin),
            "Range": "bytes=2-5",
        },
    )

    assert response.status_code == 206
    assert response.content == content[2:6]
    assert response.headers["content-range"] == "bytes 2-5/10"
    assert response.headers["accept-ranges"] == "bytes"


def test_complaint_media_endpoint_returns_404_for_unknown_message(
    admin_media_client,
    db_session,
):
    client, _ = admin_media_client
    admin = _create_media_admin(db_session)

    response = client.get(
        f"/api/admin/complaints/media/{uuid4()}",
        headers=_media_auth_headers(admin),
    )

    assert response.status_code == 404


def test_complaint_media_endpoint_returns_404_without_storage_key(
    admin_media_client,
    db_session,
):
    client, _ = admin_media_client
    admin = _create_media_admin(db_session)
    message = _create_media_message(
        db_session,
        storage_key=None,
        mime_type="image/jpeg",
    )

    response = client.get(
        f"/api/admin/complaints/media/{message.id}",
        headers=_media_auth_headers(admin),
    )

    assert response.status_code == 404


def test_complaint_media_endpoint_returns_404_when_file_is_missing(
    admin_media_client,
    db_session,
):
    client, _ = admin_media_client
    admin = _create_media_admin(db_session)
    message = _create_media_message(
        db_session,
        storage_key="missing-image.jpg",
        mime_type="image/jpeg",
    )

    response = client.get(
        f"/api/admin/complaints/media/{message.id}",
        headers=_media_auth_headers(admin),
    )

    assert response.status_code == 404


def test_complaint_media_endpoint_rejects_traversal_storage_key(
    admin_media_client,
    db_session,
):
    client, media_dir = admin_media_client
    admin = _create_media_admin(db_session)
    outside_file = media_dir.parent / "outside-image.jpg"
    outside_file.write_bytes(b"private-outside-bytes")
    message = _create_media_message(
        db_session,
        storage_key="../outside-image.jpg",
        mime_type="image/jpeg",
    )

    response = client.get(
        f"/api/admin/complaints/media/{message.id}",
        headers=_media_auth_headers(admin),
    )

    assert response.status_code == 404
    assert outside_file.read_bytes() == b"private-outside-bytes"


def _create_timeline_event(
    db_session,
    *,
    message_id,
    event_type=InboundEventType.MESSAGE,
    provider_timestamp=None,
):
    event = InboundWhatsAppEvent(
        event_key=f"timeline:{uuid4()}",
        event_type=event_type,
        status=InboundEventStatus.COMPLETED,
        whatsapp_message_id=message_id,
        sender_identifier="919876543219",
        provider_timestamp=provider_timestamp,
        event_payload={},
    )
    db_session.add(event)
    db_session.flush()
    return event


def _create_timeline_subject(db_session):
    user = User(whatsapp_number="919876543220")
    db_session.add(user)
    db_session.flush()
    complaint = Complaint(
        user_id=user.id,
        complaint_number="CMP-TIMELINE",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()
    return user, complaint


def test_timeline_builds_inbound_and_all_supported_outbound_associations(
    db_session,
):
    user, complaint = _create_timeline_subject(db_session)
    base_time = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
    inbound_direct = ComplaintMessage(
        complaint_id=complaint.id,
        whatsapp_message_id="wamid.timeline-direct",
        message_type=MessageType.IMAGE,
        text_content=None,
        caption="Road damage",
        media_id="meta-media-id",
        media_mime_type="image/jpeg",
        media_storage_key="internal-private-key.jpg",
        latitude=None,
        longitude=None,
        created_at=base_time + timedelta(minutes=2),
    )
    inbound_event_linked = ComplaintMessage(
        complaint_id=complaint.id,
        whatsapp_message_id="wamid.timeline-event",
        message_type=MessageType.TEXT,
        text_content="Streetlight is out",
        raw_type="text",
        created_at=base_time + timedelta(minutes=4),
    )
    db_session.add_all([inbound_direct, inbound_event_linked])
    db_session.flush()
    inbound_event = _create_timeline_event(
        db_session,
        message_id=inbound_event_linked.whatsapp_message_id,
        provider_timestamp=base_time + timedelta(minutes=1),
    )
    list_event = _create_timeline_event(
        db_session,
        message_id="wamid.timeline-list-selection",
        provider_timestamp=base_time + timedelta(minutes=7),
    )

    linked_message_outbound = OutboundWhatsAppMessage(
        inbound_message_id=inbound_direct.id,
        complaint_id=None,
        recipient=user.whatsapp_number,
        body="I received your photo.",
        status=OutboundMessageStatus.SENT,
        sent_at=base_time + timedelta(minutes=3),
        created_at=base_time + timedelta(minutes=2),
        provider_status="delivered",
        provider_status_timestamp=base_time + timedelta(minutes=4),
        whatsapp_message_id="wamid.outbound-linked-message",
    )
    linked_event_outbound = OutboundWhatsAppMessage(
        inbound_event_id=inbound_event.id,
        complaint_id=None,
        recipient=user.whatsapp_number,
        body="We have received the report.",
        status=OutboundMessageStatus.PENDING,
        created_at=base_time + timedelta(minutes=5),
    )
    multiply_linked_outbound = OutboundWhatsAppMessage(
        inbound_message_id=inbound_event_linked.id,
        complaint_id=complaint.id,
        recipient=user.whatsapp_number,
        body="Please provide more details.",
        interactive_buttons=[{"id": "yes", "title": "Yes"}],
        status=OutboundMessageStatus.UNCERTAIN,
        created_at=base_time + timedelta(minutes=6),
    )
    unsupported = UnsupportedWhatsAppMessage(
        user_id=user.id,
        whatsapp_message_id="wamid.timeline-unsupported",
        raw_type="sticker",
    )
    db_session.add(unsupported)
    db_session.flush()
    unlinked_unsupported_outbound = OutboundWhatsAppMessage(
        unsupported_inbound_message_id=unsupported.id,
        complaint_id=None,
        recipient=user.whatsapp_number,
        body="Please send a supported message.",
        status=OutboundMessageStatus.SENT,
        created_at=base_time + timedelta(minutes=7),
    )
    list_outbound = OutboundWhatsAppMessage(
        inbound_event_id=list_event.id,
        complaint_id=complaint.id,
        recipient=user.whatsapp_number,
        body="Select a complaint to view its current status and details.",
        interactive_buttons={
            "type": "list",
            "header_title": "Recent complaints",
            "button_title": "View complaints",
            "section_title": "Latest complaints",
            "rows": [
                {
                    "id": str(complaint.id),
                    "title": complaint.complaint_number,
                    "description": "Road damage",
                }
            ],
        },
        status=OutboundMessageStatus.SENT,
        created_at=base_time + timedelta(minutes=8),
    )

    db_session.add_all(
        [
            linked_message_outbound,
            linked_event_outbound,
            multiply_linked_outbound,
            unlinked_unsupported_outbound,
            list_outbound,
        ]
    )
    db_session.flush()

    detail = get_complaint_detail(db_session, complaint_id=complaint.id)
    inbound_items = [
        item for item in detail.timeline if item.direction.value == "INBOUND"
    ]
    outbound_items = [
        item for item in detail.timeline if item.direction.value == "OUTBOUND"
    ]

    assert len(detail.messages) == 2
    assert len(inbound_items) == 2
    assert len(outbound_items) == 4
    assert all(
        item.id != unlinked_unsupported_outbound.id for item in detail.timeline
    )

    direct_item = next(item for item in inbound_items if item.id == inbound_direct.id)
    assert direct_item.sender_label == "Customer"
    assert direct_item.caption == "Road damage"
    assert direct_item.media_id == "meta-media-id"
    assert direct_item.media_mime_type == "image/jpeg"
    assert direct_item.has_media is True
    assert "media_storage_key" not in direct_item.model_dump()

    event_item = next(
        item for item in inbound_items if item.id == inbound_event_linked.id
    )
    assert event_item.effective_timestamp == base_time + timedelta(minutes=1)

    linked_message_item = next(
        item for item in outbound_items if item.id == linked_message_outbound.id
    )
    assert linked_message_item.text == "I received your photo."
    assert linked_message_item.effective_timestamp == linked_message_outbound.sent_at
    assert linked_message_item.outbound_status == OutboundMessageStatus.SENT
    assert linked_message_item.provider_status == "delivered"
    assert (
        linked_message_item.provider_status_timestamp
        == linked_message_outbound.provider_status_timestamp
    )

    linked_event_item = next(
        item for item in outbound_items if item.id == linked_event_outbound.id
    )
    assert linked_event_item.text == "We have received the report."
    assert linked_event_item.effective_timestamp == linked_event_outbound.created_at

    multi_link_item = next(
        item for item in outbound_items if item.id == multiply_linked_outbound.id
    )
    assert multi_link_item.message_type == "INTERACTIVE"
    assert multi_link_item.interactive_buttons == [{"id": "yes", "title": "Yes"}]
    assert sum(item.id == multiply_linked_outbound.id for item in detail.timeline) == 1

    list_item = next(item for item in outbound_items if item.id == list_outbound.id)
    assert list_item.message_type == "INTERACTIVE"
    assert list_item.interactive_buttons is None
    assert list_item.interactive_list["button_title"] == "View complaints"
    assert list_item.interactive_list["rows"][0]["title"] == "CMP-TIMELINE"


def test_timeline_includes_status_notifications_and_outbound_statuses(db_session):
    user, complaint = _create_timeline_subject(db_session)
    admin = Admin(
        name="Timeline Admin",
        email="timeline.admin@example.com",
        password_hash="test-hash",
        role=AdminRole.ADMIN,
    )
    db_session.add(admin)
    db_session.flush()

    history = ComplaintStatusHistory(
        complaint_id=complaint.id,
        old_status=ComplaintStatus.SUBMITTED.value,
        new_status=ComplaintStatus.UNDER_REVIEW.value,
        changed_by_admin_id=admin.id,
    )
    db_session.add(history)
    db_session.flush()

    status_notification = OutboundWhatsAppMessage(
        complaint_status_history_id=history.id,
        complaint_id=complaint.id,
        recipient=user.whatsapp_number,
        body="Complaint status updated.",
        status=OutboundMessageStatus.SENT,
        created_at=datetime(2026, 12, 12, 10, 0, tzinfo=UTC),
    )
    states = [
        OutboundMessageStatus.PENDING,
        OutboundMessageStatus.SENT,
        OutboundMessageStatus.FAILED,
        OutboundMessageStatus.UNCERTAIN,
    ]
    state_messages = []
    for index, outbound_status in enumerate(states):
        source_event = _create_timeline_event(
            db_session,
            message_id=f"wamid.timeline-state-{index}",
            event_type=InboundEventType.STATUS_CALLBACK,
        )
        state_messages.append(
            OutboundWhatsAppMessage(
                inbound_event_id=source_event.id,
                complaint_id=complaint.id,
                recipient=user.whatsapp_number,
                body=f"Outbound {outbound_status.value}",
                status=outbound_status,
                created_at=datetime(2026, 12, 12, 10, index + 1, tzinfo=UTC),
            )
        )

    db_session.add_all([status_notification, *state_messages])
    db_session.flush()

    detail = get_complaint_detail(db_session, complaint_id=complaint.id)
    notification = next(
        item for item in detail.timeline if item.id == status_notification.id
    )
    assert notification.sender_label == "System"
    assert notification.message_type == "STATUS_NOTIFICATION"
    assert notification.text == "Complaint status updated."
    assert {
        item.outbound_status for item in detail.timeline if item.direction.value == "OUTBOUND"
    } == set(states) | {OutboundMessageStatus.SENT}


def test_timeline_falls_back_to_created_at_and_sorts_deterministically(db_session):
    _, complaint = _create_timeline_subject(db_session)
    first_time = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
    later_time = datetime(2026, 12, 12, 10, 1, tzinfo=UTC)
    later_message = ComplaintMessage(
        complaint_id=complaint.id,
        whatsapp_message_id="wamid.timeline-later",
        message_type=MessageType.TEXT,
        text_content="Later",
        created_at=later_time,
    )
    earlier_message = ComplaintMessage(
        complaint_id=complaint.id,
        whatsapp_message_id="wamid.timeline-earlier",
        message_type=MessageType.TEXT,
        text_content="Earlier",
        created_at=first_time,
    )
    db_session.add_all([later_message, earlier_message])
    db_session.flush()

    first = get_complaint_detail(db_session, complaint_id=complaint.id)
    second = get_complaint_detail(db_session, complaint_id=complaint.id)

    assert [item.id for item in first.timeline] == [
        item.id for item in second.timeline
    ]
    assert [item.text for item in first.timeline] == ["Earlier", "Later"]
    assert first.timeline[0].effective_timestamp == first_time
    assert first.timeline[0].created_at == first_time


def _create_status_history_subject(
    db_session,
    *,
    status=ComplaintStatus.SUBMITTED,
):
    user = User(whatsapp_number="919876543212")
    first_admin = Admin(
        name="First Admin",
        email="first.admin@example.com",
        password_hash="test-hash",
        role=AdminRole.ADMIN,
    )
    second_admin = Admin(
        name="Second Admin",
        email="second.admin@example.com",
        password_hash="test-hash",
        role=AdminRole.ADMIN,
    )
    db_session.add_all([user, first_admin, second_admin])
    db_session.flush()
    complaint = Complaint(
        user_id=user.id,
        complaint_number="CMP-2026-HISTORY",
        status=status,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()
    return complaint, first_admin, second_admin


def test_get_complaint_status_history_orders_records_and_attributes_admins(
    db_session,
):
    complaint, first_admin, second_admin = _create_status_history_subject(
        db_session
    )
    first_time = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)
    later_time = datetime(2026, 12, 10, 11, 0, tzinfo=UTC)
    later_id = UUID(int=3)
    second_id = UUID(int=2)
    first_id = UUID(int=1)

    db_session.add_all(
        [
            ComplaintStatusHistory(
                id=later_id,
                complaint_id=complaint.id,
                old_status=ComplaintStatus.UNDER_REVIEW.value,
                new_status=ComplaintStatus.RESOLVED.value,
                changed_by_admin_id=first_admin.id,
                created_at=later_time,
            ),
            ComplaintStatusHistory(
                id=second_id,
                complaint_id=complaint.id,
                old_status=ComplaintStatus.SUBMITTED.value,
                new_status=ComplaintStatus.UNDER_REVIEW.value,
                changed_by_admin_id=second_admin.id,
                created_at=first_time,
            ),
            ComplaintStatusHistory(
                id=first_id,
                complaint_id=complaint.id,
                old_status=ComplaintStatus.SUBMITTED.value,
                new_status=ComplaintStatus.UNDER_REVIEW.value,
                changed_by_admin_id=first_admin.id,
                created_at=first_time,
            ),
        ]
    )
    unrelated_complaint = Complaint(
        user_id=complaint.user_id,
        complaint_number="CMP-2026-HISTORY-OTHER",
        status=ComplaintStatus.RESOLVED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(unrelated_complaint)
    db_session.flush()
    db_session.add(
        ComplaintStatusHistory(
            id=UUID(int=4),
            complaint_id=unrelated_complaint.id,
            old_status=ComplaintStatus.UNDER_REVIEW.value,
            new_status=ComplaintStatus.RESOLVED.value,
            changed_by_admin_id=second_admin.id,
            created_at=first_time,
        )
    )
    db_session.flush()

    result = get_complaint_status_history(
        db_session,
        complaint_id=complaint.id,
    )

    assert [item.id for item in result.items] == [first_id, second_id, later_id]
    assert [item.changed_by_admin_name for item in result.items] == [
        "First Admin",
        "Second Admin",
        "First Admin",
    ]
    assert result.items[0].old_status == ComplaintStatus.SUBMITTED
    assert result.items[0].new_status == ComplaintStatus.UNDER_REVIEW
    assert result.items[2].new_status == ComplaintStatus.RESOLVED


def test_get_complaint_status_history_returns_empty_items(db_session):
    complaint, _, _ = _create_status_history_subject(db_session)

    result = get_complaint_status_history(
        db_session,
        complaint_id=complaint.id,
    )

    assert result.items == []


def test_get_complaint_status_history_raises_404_for_missing_complaint(
    db_session,
):
    with pytest.raises(HTTPException) as exc_info:
        get_complaint_status_history(
            db_session,
            complaint_id=uuid4(),
        )

    assert exc_info.value.status_code == 404


def test_submitted_to_under_review_records_admin_and_trimmed_remarks(db_session):
    complaint, admin, _ = _create_status_history_subject(db_session)

    updated = update_complaint_status(
        db_session,
        complaint_id=complaint.id,
        new_status=ComplaintStatus.UNDER_REVIEW,
        admin_id=admin.id,
        remarks="  Reviewing the details  ",
    )

    history = (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint.id)
        .one()
    )
    assert updated.status == ComplaintStatus.UNDER_REVIEW
    assert history.old_status == ComplaintStatus.SUBMITTED.value
    assert history.new_status == ComplaintStatus.UNDER_REVIEW.value
    assert history.changed_by_admin_id == admin.id
    assert history.remarks == "Reviewing the details"

    outbound = (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(complaint_id=complaint.id)
        .one()
    )
    assert outbound.complaint_status_history_id == history.id
    assert outbound.complaint_id == complaint.id
    assert outbound.recipient == "919876543212"
    assert outbound.body == (
        "Complaint CMP-2026-HISTORY status updated to Under Review."
    )
    assert outbound.inbound_message_id is None
    assert outbound.unsupported_inbound_message_id is None
    assert outbound.inbound_event_id is None


def test_under_review_to_resolved_records_history(db_session):
    complaint, _, admin = _create_status_history_subject(
        db_session,
        status=ComplaintStatus.UNDER_REVIEW,
    )

    updated = update_complaint_status(
        db_session,
        complaint_id=complaint.id,
        new_status=ComplaintStatus.RESOLVED,
        admin_id=admin.id,
    )

    history = (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint.id)
        .one()
    )
    assert updated.status == ComplaintStatus.RESOLVED
    assert history.old_status == ComplaintStatus.UNDER_REVIEW.value
    assert history.new_status == ComplaintStatus.RESOLVED.value
    assert history.changed_by_admin_id == admin.id


def test_under_review_to_rejected_records_history_and_null_blank_remarks(
    db_session,
):
    complaint, admin, _ = _create_status_history_subject(
        db_session,
        status=ComplaintStatus.UNDER_REVIEW,
    )

    updated = update_complaint_status(
        db_session,
        complaint_id=complaint.id,
        new_status=ComplaintStatus.REJECTED,
        admin_id=admin.id,
        remarks=" \t\n ",
    )

    history = (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint.id)
        .one()
    )
    assert updated.status == ComplaintStatus.REJECTED
    assert history.old_status == ComplaintStatus.UNDER_REVIEW.value
    assert history.new_status == ComplaintStatus.REJECTED.value
    assert history.changed_by_admin_id == admin.id
    assert history.remarks is None


@pytest.mark.parametrize(
    ("old_status", "new_status"),
    [
        (ComplaintStatus.DRAFT, ComplaintStatus.SUBMITTED),
        (ComplaintStatus.SUBMITTED, ComplaintStatus.RESOLVED),
        (ComplaintStatus.RESOLVED, ComplaintStatus.REJECTED),
        (ComplaintStatus.REJECTED, ComplaintStatus.UNDER_REVIEW),
    ],
)
def test_invalid_status_transition_returns_409_without_history(
    db_session,
    old_status,
    new_status,
):
    complaint, admin, _ = _create_status_history_subject(
        db_session,
        status=old_status,
    )

    with pytest.raises(HTTPException) as exc_info:
        update_complaint_status(
            db_session,
            complaint_id=complaint.id,
            new_status=new_status,
            admin_id=admin.id,
        )

    assert exc_info.value.status_code == 409
    assert complaint.status == old_status
    assert (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint.id)
        .count()
        == 0
    )
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(complaint_id=complaint.id)
        .count()
        == 0
    )


@pytest.mark.parametrize(
    "current_status",
    [
        ComplaintStatus.SUBMITTED,
        ComplaintStatus.UNDER_REVIEW,
        ComplaintStatus.RESOLVED,
        ComplaintStatus.REJECTED,
    ],
)
def test_repeating_current_status_returns_409_without_history(
    db_session,
    current_status,
):
    complaint, admin, _ = _create_status_history_subject(
        db_session,
        status=current_status,
    )

    with pytest.raises(HTTPException) as exc_info:
        update_complaint_status(
            db_session,
            complaint_id=complaint.id,
            new_status=current_status,
            admin_id=admin.id,
        )

    assert exc_info.value.status_code == 409
    assert (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint.id)
        .count()
        == 0
    )
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(complaint_id=complaint.id)
        .count()
        == 0
    )


def test_missing_complaint_status_update_returns_404(db_session):
    with pytest.raises(HTTPException) as exc_info:
        update_complaint_status(
            db_session,
            complaint_id=uuid4(),
            new_status=ComplaintStatus.UNDER_REVIEW,
            admin_id=uuid4(),
        )

    assert exc_info.value.status_code == 404


def test_status_update_commit_failure_rolls_back_complaint_and_history(
    db_session,
    monkeypatch,
):
    complaint, admin, _ = _create_status_history_subject(db_session)
    complaint_id = complaint.id
    db_session.commit()

    def fail_commit_after_flush():
        db_session.flush()
        raise RuntimeError("simulated commit failure")

    monkeypatch.setattr(db_session, "commit", fail_commit_after_flush)

    with pytest.raises(RuntimeError, match="simulated commit failure"):
        update_complaint_status(
            db_session,
            complaint_id=complaint_id,
            new_status=ComplaintStatus.UNDER_REVIEW,
            admin_id=admin.id,
        )

    db_session.expire_all()
    persisted_complaint = db_session.get(Complaint, complaint_id)
    assert persisted_complaint.status == ComplaintStatus.SUBMITTED
    assert (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint_id)
        .count()
        == 0
    )
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(complaint_id=complaint_id)
        .count()
        == 0
    )


@pytest.mark.parametrize("recipient", ["", "123"])
def test_invalid_whatsapp_recipient_rolls_back_status_history_and_notification(
    db_session,
    recipient,
):
    complaint, admin, _ = _create_status_history_subject(db_session)
    complaint_id = complaint.id
    complaint.user.whatsapp_number = recipient
    db_session.commit()

    with pytest.raises(ValueError, match="no usable WhatsApp recipient"):
        update_complaint_status(
            db_session,
            complaint_id=complaint_id,
            new_status=ComplaintStatus.UNDER_REVIEW,
            admin_id=admin.id,
        )

    db_session.expire_all()
    persisted_complaint = db_session.get(Complaint, complaint_id)
    assert persisted_complaint.status == ComplaintStatus.SUBMITTED
    assert (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint_id)
        .count()
        == 0
    )
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(complaint_id=complaint_id)
        .count()
        == 0
    )


def test_status_update_api_returns_422_and_rolls_back_for_invalid_recipient(
    db_session,
):
    complaint, admin, _ = _create_status_history_subject(db_session)
    department = _create_department(db_session)
    category = _create_category(db_session)
    _create_department_category(db_session, department, category)
    _create_membership(db_session, department, admin)
    complaint.department_id = department.id
    complaint.category_id = category.id
    complaint_id = complaint.id
    complaint.user.whatsapp_number = "123"
    db_session.commit()

    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_admin] = lambda: admin
    try:
        response = TestClient(app).patch(
            f"/api/admin/complaints/{complaint_id}/status",
            json={"status": ComplaintStatus.UNDER_REVIEW.value},
        )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)

    assert response.status_code == 422
    assert response.json() == {
        "detail": "Complaint owner has no usable WhatsApp recipient"
    }

    db_session.expire_all()
    persisted_complaint = db_session.get(Complaint, complaint_id)
    assert persisted_complaint.status == ComplaintStatus.SUBMITTED
    assert (
        db_session.query(ComplaintStatusHistory)
        .filter_by(complaint_id=complaint_id)
        .count()
        == 0
    )
    assert (
        db_session.query(OutboundWhatsAppMessage)
        .filter_by(complaint_id=complaint_id)
        .count()
        == 0
    )
