import asyncio
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.complaint import Complaint, ComplaintStatus, ConversationState
from app.models.complaint_message import ComplaintMessage, MessageType
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundWhatsAppMessage,
)
from app.models.pending_whatsapp_status import PendingWhatsAppStatus
from app.models.user import User
from app.services import pending_whatsapp_status_cleanup_worker
from app.services.pending_whatsapp_status_retention_service import (
    cleanup_unreconcilable_pending_whatsapp_statuses,
)
from app.services.whatsapp_status_service import reconcile_pending_whatsapp_statuses


def _create_outbound(db_session, *, provider_id, recipient=None):
    phone_number = recipient or f"+1{uuid.uuid4().int % 10**10:010d}"
    user = User(whatsapp_number=phone_number)
    db_session.add(user)
    db_session.flush()

    complaint = Complaint(
        user_id=user.id,
        status=ComplaintStatus.DRAFT,
        conversation_state=ConversationState.AWAITING_COMPLAINT,
    )
    db_session.add(complaint)
    db_session.flush()

    inbound_message = ComplaintMessage(
        complaint_id=complaint.id,
        whatsapp_message_id=f"wamid.retention-inbound-{uuid.uuid4()}",
        message_type=MessageType.TEXT,
        text_content="Water leak.",
    )
    db_session.add(inbound_message)
    db_session.flush()

    outbound = OutboundWhatsAppMessage(
        inbound_message_id=inbound_message.id,
        complaint_id=complaint.id,
        recipient=phone_number,
        body="Your complaint has been received.",
        status=(
            OutboundMessageStatus.SENT
            if provider_id
            else OutboundMessageStatus.UNCERTAIN
        ),
        attempts=1,
        whatsapp_message_id=provider_id,
    )
    db_session.add(outbound)
    db_session.flush()
    return user, complaint, inbound_message, outbound


def _add_pending(
    db_session,
    *,
    provider_id,
    recipient,
    received_at,
    status="delivered",
):
    event = PendingWhatsAppStatus(
        whatsapp_message_id=provider_id,
        recipient_id=recipient,
        status=status,
        provider_timestamp="1795694400",
        received_at=received_at,
    )
    db_session.add(event)
    db_session.flush()
    return event


def test_cleanup_deletes_only_old_callbacks_proven_unreconcilable(db_session):
    now = datetime.now(UTC)
    _, _, _, mismatched_outbound = _create_outbound(
        db_session,
        provider_id="wamid.retention-mismatch",
    )
    old_mismatch = _add_pending(
        db_session,
        provider_id="wamid.retention-mismatch",
        recipient="+12025550124",
        received_at=now - timedelta(days=31),
    )

    _, _, _, recent_outbound = _create_outbound(
        db_session,
        provider_id="wamid.retention-recent",
    )
    recent_mismatch = _add_pending(
        db_session,
        provider_id="wamid.retention-recent",
        recipient="+12025550124",
        received_at=now - timedelta(days=1),
    )

    _, _, _, matching_outbound = _create_outbound(
        db_session,
        provider_id="wamid.retention-match",
    )
    matching_event = _add_pending(
        db_session,
        provider_id="wamid.retention-match",
        recipient=matching_outbound.recipient,
        received_at=now - timedelta(days=31),
    )

    deleted = cleanup_unreconcilable_pending_whatsapp_statuses(
        db_session,
        retention_days=30,
        batch_size=10,
        now=now,
    )

    assert deleted == 1
    assert db_session.get(PendingWhatsAppStatus, old_mismatch.id) is None
    assert db_session.get(PendingWhatsAppStatus, recent_mismatch.id) is not None
    assert db_session.get(PendingWhatsAppStatus, matching_event.id) is not None
    assert mismatched_outbound.whatsapp_message_id == "wamid.retention-mismatch"
    assert recent_outbound.whatsapp_message_id == "wamid.retention-recent"


def test_cleanup_preserves_unknown_callback_until_outbound_id_is_linked(db_session):
    now = datetime.now(UTC)
    _, _, _, outbound = _create_outbound(
        db_session,
        provider_id=None,
        recipient="+12025550123",
    )
    event = _add_pending(
        db_session,
        provider_id="wamid.retention-late-link",
        recipient=outbound.recipient,
        received_at=now - timedelta(days=60),
    )

    assert (
        cleanup_unreconcilable_pending_whatsapp_statuses(
            db_session,
            retention_days=30,
            batch_size=10,
            now=now,
        )
        == 0
    )
    assert db_session.get(PendingWhatsAppStatus, event.id) is not None

    outbound.whatsapp_message_id = event.whatsapp_message_id
    db_session.commit()
    assert (
        reconcile_pending_whatsapp_statuses(
            db_session,
            event.whatsapp_message_id,
        )
        == 1
    )
    assert db_session.get(PendingWhatsAppStatus, event.id) is None
    assert outbound.provider_status == "delivered"


def test_cleanup_respects_batch_limit_and_is_idempotent(db_session):
    now = datetime.now(UTC)
    pending_ids = []
    for index in range(5):
        provider_id = f"wamid.retention-batch-{index}"
        _create_outbound(db_session, provider_id=provider_id)
        event = _add_pending(
            db_session,
            provider_id=provider_id,
            recipient="+12025550124",
            received_at=now - timedelta(days=31),
        )
        pending_ids.append(event.id)

    first_batch = cleanup_unreconcilable_pending_whatsapp_statuses(
        db_session,
        retention_days=30,
        batch_size=2,
        now=now,
    )
    remaining = db_session.scalar(
        select(func.count())
        .select_from(PendingWhatsAppStatus)
        .where(PendingWhatsAppStatus.id.in_(pending_ids))
    )
    assert first_batch == 2
    assert remaining == 3

    second_batch = cleanup_unreconcilable_pending_whatsapp_statuses(
        db_session,
        retention_days=30,
        batch_size=10,
        now=now,
    )
    repeated_cleanup = cleanup_unreconcilable_pending_whatsapp_statuses(
        db_session,
        retention_days=30,
        batch_size=10,
        now=now,
    )
    assert second_batch == 3
    assert repeated_cleanup == 0


def test_concurrent_cleanup_does_not_delete_or_count_a_callback_twice(test_engine):
    unique = uuid.uuid4().hex
    provider_id = f"wamid.concurrent-retention-{unique}"
    phone_number = f"+1{uuid.uuid4().int % 10**10:010d}"
    pending_id = uuid.uuid4()

    with Session(test_engine) as db_session:
        user, complaint, inbound, outbound = _create_outbound(
            db_session,
            provider_id=provider_id,
            recipient=phone_number,
        )
        pending = PendingWhatsAppStatus(
            id=pending_id,
            whatsapp_message_id=provider_id,
            recipient_id="+12025550124",
            status="delivered",
            received_at=datetime.now(UTC) - timedelta(days=31),
        )
        db_session.add(pending)
        user_id = user.id
        complaint_id = complaint.id
        inbound_id = inbound.id
        outbound_id = outbound.id
        db_session.commit()

    def cleanup():
        with Session(test_engine) as db_session:
            return cleanup_unreconcilable_pending_whatsapp_statuses(
                db_session,
                retention_days=30,
                batch_size=10,
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: cleanup(), range(2)))

        assert sum(results) == 1
        with Session(test_engine) as db_session:
            assert db_session.get(PendingWhatsAppStatus, pending_id) is None
    finally:
        with Session(test_engine) as db_session:
            db_session.execute(
                delete(PendingWhatsAppStatus).where(
                    PendingWhatsAppStatus.whatsapp_message_id == provider_id
                )
            )
            db_session.execute(
                delete(OutboundWhatsAppMessage).where(
                    OutboundWhatsAppMessage.id == outbound_id
                )
            )
            db_session.execute(
                delete(ComplaintMessage).where(ComplaintMessage.id == inbound_id)
            )
            db_session.execute(delete(Complaint).where(Complaint.id == complaint_id))
            db_session.execute(delete(User).where(User.id == user_id))
            db_session.commit()


def test_cleanup_and_reconciliation_serialize_on_the_outbound_row(test_engine):
    provider_id = f"wamid.cleanup-reconcile-{uuid.uuid4().hex}"
    phone_number = f"+1{uuid.uuid4().int % 10**10:010d}"
    now = datetime.now(UTC)

    with Session(test_engine) as db_session:
        user, complaint, inbound, outbound = _create_outbound(
            db_session,
            provider_id=provider_id,
            recipient=phone_number,
        )
        matching_event = _add_pending(
            db_session,
            provider_id=provider_id,
            recipient=phone_number,
            received_at=now - timedelta(days=31),
        )
        unreconcilable_event = _add_pending(
            db_session,
            provider_id=provider_id,
            recipient="+12025550124",
            received_at=now - timedelta(days=31),
            status="failed",
        )
        user_id = user.id
        complaint_id = complaint.id
        inbound_id = inbound.id
        outbound_id = outbound.id
        matching_event_id = matching_event.id
        unreconcilable_event_id = unreconcilable_event.id
        db_session.commit()

    reconciliation_has_lock = threading.Event()
    allow_reconciliation = threading.Event()

    def reconcile():
        with Session(test_engine) as db_session:
            db_session.scalar(
                select(OutboundWhatsAppMessage)
                .where(OutboundWhatsAppMessage.id == outbound_id)
                .with_for_update()
            )
            reconciliation_has_lock.set()
            if not allow_reconciliation.wait(timeout=10):
                raise TimeoutError("Timed out waiting to reconcile test callback")
            return reconcile_pending_whatsapp_statuses(db_session, provider_id)

    def cleanup():
        with Session(test_engine) as db_session:
            return cleanup_unreconcilable_pending_whatsapp_statuses(
                db_session,
                retention_days=30,
                batch_size=10,
                now=now,
            )

    executor = ThreadPoolExecutor(max_workers=2)
    try:
        reconciliation = executor.submit(reconcile)
        assert reconciliation_has_lock.wait(timeout=10)

        cleanup_attempt = executor.submit(cleanup)
        deleted_while_reconciling = cleanup_attempt.result(timeout=10)

        allow_reconciliation.set()
        reconciled_count = reconciliation.result(timeout=10)

        assert deleted_while_reconciling == 0
        assert reconciled_count == 1
        with Session(test_engine) as db_session:
            assert db_session.get(PendingWhatsAppStatus, matching_event_id) is None
            assert (
                db_session.get(PendingWhatsAppStatus, unreconcilable_event_id)
                is not None
            )
            outbound = db_session.get(OutboundWhatsAppMessage, outbound_id)
            assert outbound is not None
            assert outbound.provider_status == "delivered"

        assert cleanup() == 1
        with Session(test_engine) as db_session:
            assert (
                db_session.get(PendingWhatsAppStatus, unreconcilable_event_id) is None
            )
    finally:
        allow_reconciliation.set()
        executor.shutdown(wait=True)
        with Session(test_engine) as db_session:
            db_session.execute(
                delete(PendingWhatsAppStatus).where(
                    PendingWhatsAppStatus.whatsapp_message_id == provider_id
                )
            )
            db_session.execute(
                delete(OutboundWhatsAppMessage).where(
                    OutboundWhatsAppMessage.id == outbound_id
                )
            )
            db_session.execute(
                delete(ComplaintMessage).where(ComplaintMessage.id == inbound_id)
            )
            db_session.execute(delete(Complaint).where(Complaint.id == complaint_id))
            db_session.execute(delete(User).where(User.id == user_id))
            db_session.commit()


def test_cleanup_worker_recovers_after_database_error(monkeypatch, caplog):
    attempts = 0
    sleeps = 0

    async def fake_to_thread(_):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise SQLAlchemyError("sensitive database details")
        return 0

    async def stop_after_retry(_):
        nonlocal sleeps
        sleeps += 1
        if sleeps == 2:
            raise asyncio.CancelledError

    monkeypatch.setattr(
        pending_whatsapp_status_cleanup_worker,
        "get_settings",
        lambda: SimpleNamespace(
            pending_whatsapp_status_cleanup_interval_seconds=1,
        ),
    )
    monkeypatch.setattr(
        pending_whatsapp_status_cleanup_worker.asyncio,
        "to_thread",
        fake_to_thread,
    )
    monkeypatch.setattr(
        pending_whatsapp_status_cleanup_worker.asyncio,
        "sleep",
        stop_after_retry,
    )

    with (
        caplog.at_level(logging.ERROR),
        pytest.raises(asyncio.CancelledError),
    ):
        asyncio.run(
            pending_whatsapp_status_cleanup_worker.run_pending_whatsapp_status_cleanup_worker()
        )

    assert attempts == 2
    assert "SQLAlchemyError" in caplog.text
    assert "sensitive database details" not in caplog.text
