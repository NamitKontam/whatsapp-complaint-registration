import asyncio
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app import main
from app.models.complaint import Complaint, ComplaintStatus, ConversationState
from app.models.complaint_message import ComplaintMessage, MessageType
from app.models.inbound_whatsapp_event import (
    InboundEventStatus,
    InboundEventType,
    InboundWhatsAppEvent,
)
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundWhatsAppMessage,
)
from app.models.user import User
from app.schemas.whatsapp_message import IncomingWhatsAppMessage, MessageKind
from app.services import (
    complaint_processing_service,
    whatsapp_inbox_cleanup_worker,
    whatsapp_inbox_worker,
)
from app.services.admin_complaints_service import get_complaint_detail
from app.services.complaint_access_service import ComplaintAccessScope
from app.services.whatsapp_inbox_retention_service import (
    cleanup_completed_inbound_event_payloads,
)
from app.services.whatsapp_inbox_service import persist_webhook_events
from app.services.whatsapp_inbox_worker import process_one_inbound_event
from app.services.whatsapp_payload_service import (
    NormalizedStatus,
    ParsedWebhookPayload,
)


def _event(
    *,
    status=InboundEventStatus.COMPLETED,
    event_type=InboundEventType.MESSAGE,
    message_id=None,
    processed_at=None,
    payload=None,
    sender_identifier="919876543210",
    claimed_by=None,
    lease_expires_at=None,
):
    current_time = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    return InboundWhatsAppEvent(
        event_key=f"{uuid.uuid4().hex}{uuid.uuid4().hex}",
        event_type=event_type,
        status=status,
        whatsapp_message_id=message_id or f"wamid.tombstone-{uuid.uuid4().hex}",
        sender_identifier=sender_identifier,
        provider_timestamp=current_time - timedelta(minutes=1),
        event_payload=(
            payload
            if payload is not None
            else {
                "whatsapp_number": "919876543210",
                "text_content": "private complaint content",
            }
        ),
        attempt_count=2,
        available_at=current_time - timedelta(days=40),
        claimed_by=claimed_by,
        lease_expires_at=lease_expires_at,
        last_error=None,
        created_at=current_time - timedelta(days=40),
        updated_at=current_time - timedelta(days=35),
        processed_at=processed_at or current_time - timedelta(days=35),
    )


def _message(message_id, *, phone_number="919876543210", text="Hi"):
    return IncomingWhatsAppMessage(
        whatsapp_number=phone_number,
        whatsapp_message_id=message_id,
        timestamp=datetime(2026, 12, 1, 12, 0, tzinfo=UTC),
        message_type=MessageKind.TEXT,
        text_content=text,
        raw_type="text",
    )


def _cleanup(db, *, now, retention_days=30, batch_size=100):
    return cleanup_completed_inbound_event_payloads(
        db,
        retention_days=retention_days,
        batch_size=batch_size,
        now=now,
    )


def test_old_completed_event_becomes_tombstone_and_preserves_other_fields(db_session):
    now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    event = _event(processed_at=now - timedelta(days=31))
    event.created_at = now - timedelta(days=50)
    event.updated_at = now - timedelta(days=40)
    db_session.add(event)
    db_session.flush()
    original = {
        "id": event.id,
        "event_key": event.event_key,
        "event_type": event.event_type,
        "status": event.status,
        "whatsapp_message_id": event.whatsapp_message_id,
        "provider_timestamp": event.provider_timestamp,
        "attempt_count": event.attempt_count,
        "available_at": event.available_at,
        "claimed_by": event.claimed_by,
        "lease_expires_at": event.lease_expires_at,
        "last_error": event.last_error,
        "created_at": event.created_at,
        "updated_at": event.updated_at,
        "processed_at": event.processed_at,
    }

    assert _cleanup(db_session, now=now) == 1

    db_session.refresh(event)
    assert event.event_payload is None
    assert event.sender_identifier is None
    assert {key: getattr(event, key) for key in original} == original


def test_cleanup_preserves_recent_unfinished_failed_and_leased_events(db_session):
    now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    old = now - timedelta(days=40)
    events = [
        _event(status=InboundEventStatus.PENDING, processed_at=old),
        _event(status=InboundEventStatus.PROCESSING, processed_at=old),
        _event(status=InboundEventStatus.RETRY_SCHEDULED, processed_at=old),
        _event(status=InboundEventStatus.FAILED, processed_at=old),
        _event(
            status=InboundEventStatus.PROCESSING,
            processed_at=old,
            claimed_by="active-worker",
            lease_expires_at=now + timedelta(minutes=5),
        ),
        _event(
            processed_at=old,
            claimed_by="unexpected-owner",
            lease_expires_at=now + timedelta(minutes=5),
        ),
        _event(processed_at=now - timedelta(days=2)),
    ]
    db_session.add_all(events)
    db_session.flush()

    assert _cleanup(db_session, now=now) == 0

    for event in events:
        db_session.refresh(event)
        assert event.event_payload is not None
        assert event.sender_identifier is not None


def test_cleanup_respects_batch_size_and_is_idempotent(db_session):
    now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    events = [
        _event(processed_at=now - timedelta(days=31, minutes=index))
        for index in range(5)
    ]
    db_session.add_all(events)
    db_session.flush()

    assert _cleanup(db_session, now=now, batch_size=2) == 2
    db_session.expire_all()
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(InboundWhatsAppEvent)
            .where(InboundWhatsAppEvent.event_payload.is_(None))
        )
        == 2
    )
    assert _cleanup(db_session, now=now, batch_size=2) == 2
    assert _cleanup(db_session, now=now, batch_size=2) == 1
    assert _cleanup(db_session, now=now, batch_size=2) == 0


def test_message_and_status_duplicates_are_suppressed_after_tombstoning(db_session):
    now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    message = _message("wamid.tombstone-message")
    status = NormalizedStatus(
        status="delivered",
        whatsapp_message_id="wamid.tombstone-outbound",
        recipient_id="919876543210",
        timestamp="1795694400",
    )
    payload = ParsedWebhookPayload(messages=[message], statuses=[status])
    assert persist_webhook_events(db_session, payload) == 2
    events = list(db_session.scalars(select(InboundWhatsAppEvent)))
    for event in events:
        event.status = InboundEventStatus.COMPLETED
        event.processed_at = now - timedelta(days=31)
        event.claimed_by = None
        event.lease_expires_at = None
    db_session.commit()

    assert _cleanup(db_session, now=now, batch_size=2) == 2
    db_session.expire_all()
    tombstones = list(db_session.scalars(select(InboundWhatsAppEvent)))
    assert len(tombstones) == 2
    assert all(event.event_key for event in tombstones)
    assert all(event.event_payload is None for event in tombstones)
    assert persist_webhook_events(db_session, payload) == 0
    assert len(list(db_session.scalars(select(InboundWhatsAppEvent)))) == 2


def test_message_id_unique_index_still_applies_to_tombstones(db_session):
    now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    message_id = "wamid.tombstone-unique-message"
    event = _event(
        message_id=message_id,
        processed_at=now - timedelta(days=31),
    )
    db_session.add(event)
    db_session.flush()
    assert _cleanup(db_session, now=now) == 1

    conflicting_event = _event(message_id=message_id)
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(conflicting_event)
        db_session.flush()

    db_session.refresh(event)
    assert event.event_payload is None
    assert event.whatsapp_message_id == message_id


def test_outbox_reference_and_complaint_provider_timestamp_survive_tombstone(
    db_session,
):
    now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    provider_timestamp = now - timedelta(days=45)
    user = User(whatsapp_number="+919876543220")
    db_session.add(user)
    db_session.flush()
    complaint = Complaint(
        user_id=user.id,
        complaint_number=f"CMP-TOMBSTONE-{uuid.uuid4().hex[:8]}",
        status=ComplaintStatus.SUBMITTED,
        conversation_state=ConversationState.COMPLETED,
    )
    db_session.add(complaint)
    db_session.flush()
    message = ComplaintMessage(
        complaint_id=complaint.id,
        whatsapp_message_id="wamid.tombstone-timeline",
        message_type=MessageType.TEXT,
        text_content="Streetlight is out.",
        created_at=now - timedelta(days=44),
    )
    event = _event(
        message_id=message.whatsapp_message_id,
        processed_at=now - timedelta(days=31),
    )
    event.id = uuid.uuid4()
    event.provider_timestamp = provider_timestamp
    outbound = OutboundWhatsAppMessage(
        inbound_event_id=event.id,
        complaint_id=complaint.id,
        recipient=user.whatsapp_number,
        body="We received your report.",
        status=OutboundMessageStatus.PENDING,
    )
    db_session.add_all([message, event, outbound])
    db_session.flush()

    assert _cleanup(db_session, now=now) == 1
    db_session.refresh(event)
    db_session.refresh(outbound)
    detail = get_complaint_detail(
        db_session,
        complaint_id=complaint.id,
        access_scope=ComplaintAccessScope(
            is_super_admin=True,
            department_ids=frozenset(),
        ),
    )

    inbound_item = next(item for item in detail.timeline if item.id == message.id)
    assert event.event_payload is None
    assert event.provider_timestamp == provider_timestamp
    assert outbound.inbound_event_id == event.id
    assert inbound_item.effective_timestamp == provider_timestamp
    assert any(item.text == outbound.body for item in detail.timeline)


@pytest.mark.anyio
async def test_event_only_greeting_duplicate_remains_suppressed_after_tombstone(
    db_session,
    monkeypatch,
):
    settings = SimpleNamespace(
        whatsapp_inbox_max_attempts=3,
        whatsapp_inbox_retry_base_seconds=10,
        whatsapp_inbox_retry_max_seconds=60,
        whatsapp_inbox_lease_seconds=30,
        whatsapp_inbox_poll_interval_seconds=1,
        whatsapp_greeting_cooldown_seconds=60,
    )
    monkeypatch.setattr(whatsapp_inbox_worker, "get_settings", lambda: settings)
    monkeypatch.setattr(complaint_processing_service, "get_settings", lambda: settings)
    phone_number = f"+919{uuid.uuid4().int % 10**9:09d}"
    first_timestamp = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    first = _message(
        f"wamid.greeting-first-{uuid.uuid4().hex}",
        phone_number=phone_number,
    ).model_copy(update={"timestamp": first_timestamp})
    repeated = _message(
        f"wamid.greeting-suppressed-{uuid.uuid4().hex}",
        phone_number=phone_number,
    ).model_copy(update={"timestamp": first_timestamp + timedelta(seconds=1)})
    first_payload = ParsedWebhookPayload(messages=[first])
    repeated_payload = ParsedWebhookPayload(messages=[repeated])
    assert persist_webhook_events(db_session, first_payload) == 1
    assert persist_webhook_events(db_session, repeated_payload) == 1

    assert await process_one_inbound_event(db_session, worker_id="greeting-worker")
    assert await process_one_inbound_event(db_session, worker_id="greeting-worker")
    suppressed = db_session.scalar(
        select(InboundWhatsAppEvent).where(
            InboundWhatsAppEvent.whatsapp_message_id == repeated.whatsapp_message_id
        )
    )
    assert suppressed is not None
    assert suppressed.status is InboundEventStatus.COMPLETED
    assert (
        db_session.scalar(
            select(ComplaintMessage.id).where(
                ComplaintMessage.whatsapp_message_id == repeated.whatsapp_message_id
            )
        )
        is None
    )
    assert (
        db_session.scalar(
            select(OutboundWhatsAppMessage.id).where(
                OutboundWhatsAppMessage.inbound_event_id == suppressed.id
            )
        )
        is None
    )

    now = datetime.now(UTC) + timedelta(days=31)
    db_session.execute(
        update(InboundWhatsAppEvent)
        .where(InboundWhatsAppEvent.id == suppressed.id)
        .values(processed_at=now - timedelta(days=31))
    )
    db_session.commit()
    assert _cleanup(db_session, now=now) == 2
    assert persist_webhook_events(db_session, repeated_payload) == 0
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(OutboundWhatsAppMessage)
            .where(OutboundWhatsAppMessage.inbound_event_id == suppressed.id)
        )
        == 0
    )


@pytest.mark.anyio
async def test_missing_payload_fails_noncompleted_event_without_logging_content(
    db_session,
    monkeypatch,
    caplog,
):
    settings = SimpleNamespace(
        whatsapp_inbox_max_attempts=3,
        whatsapp_inbox_retry_base_seconds=10,
        whatsapp_inbox_retry_max_seconds=60,
        whatsapp_inbox_lease_seconds=30,
        whatsapp_inbox_poll_interval_seconds=1,
    )
    monkeypatch.setattr(whatsapp_inbox_worker, "get_settings", lambda: settings)
    event = _event(status=InboundEventStatus.PENDING)
    db_session.add(event)
    db_session.flush()
    original_get = db_session.get

    def missing_payload(entity, identity, *args, **kwargs):
        stored = original_get(entity, identity, *args, **kwargs)
        if entity is InboundWhatsAppEvent and identity == event.id:
            return SimpleNamespace(
                id=stored.id,
                event_type=stored.event_type,
                event_payload=None,
                attempt_count=stored.attempt_count,
            )
        return stored

    monkeypatch.setattr(db_session, "get", missing_payload)
    with caplog.at_level(logging.WARNING):
        assert await process_one_inbound_event(
            db_session,
            worker_id="missing-payload-worker",
        )

    db_session.refresh(event)
    assert event.status is InboundEventStatus.FAILED
    assert event.event_payload == {}
    assert event.last_error == "MissingInboundEventPayloadError"
    assert "private complaint content" not in caplog.text
    assert "MissingInboundEventPayloadError" in caplog.text


def test_cleanup_rejects_invalid_retention_and_batch_sizes(db_session):
    now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    for retention_days, batch_size in ((0, 1), (-1, 1), (30, 0), (30, 5001)):
        with pytest.raises(ValueError):
            _cleanup(
                db_session,
                now=now,
                retention_days=retention_days,
                batch_size=batch_size,
            )


def test_database_rejects_null_payload_for_non_completed_event(db_session):
    event = _event(status=InboundEventStatus.PENDING)
    db_session.add(event)
    db_session.flush()

    with pytest.raises(IntegrityError), db_session.begin_nested():
        event.event_payload = None
        db_session.flush()

    db_session.refresh(event)
    assert event.event_payload is not None


def test_cleanup_rolls_back_payload_when_commit_fails(db_session, monkeypatch):
    now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    event = _event(processed_at=now - timedelta(days=31))
    db_session.add(event)
    db_session.commit()

    def fail_commit():
        raise RuntimeError("database contains sensitive details")

    monkeypatch.setattr(db_session, "commit", fail_commit)
    with pytest.raises(RuntimeError, match="sensitive details"):
        _cleanup(db_session, now=now)

    db_session.expire_all()
    persisted = db_session.get(InboundWhatsAppEvent, event.id)
    assert persisted is not None
    assert persisted.event_payload is not None
    assert persisted.sender_identifier is not None


def test_concurrent_cleanup_instances_do_not_tombstone_an_event_twice(test_engine):
    event_id = uuid.uuid4()
    now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    event = _event(processed_at=now - timedelta(days=31))
    event.id = event_id
    event_key = event.event_key
    with Session(test_engine) as session:
        session.add(event)
        session.commit()

    barrier = threading.Barrier(2)

    def cleanup():
        with Session(test_engine) as session:
            barrier.wait(timeout=5)
            return _cleanup(session, now=now, batch_size=1)

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            counts = list(executor.map(lambda _: cleanup(), range(2)))
        assert sum(counts) == 1
        with Session(test_engine) as session:
            tombstone = session.get(InboundWhatsAppEvent, event_id)
            assert tombstone is not None
            assert tombstone.event_payload is None
            assert tombstone.event_key == event_key
    finally:
        with Session(test_engine) as session:
            session.execute(
                delete(InboundWhatsAppEvent).where(InboundWhatsAppEvent.id == event_id)
            )
            session.commit()


@pytest.mark.anyio
async def test_cleanup_worker_waits_for_inflight_transaction_on_shutdown(monkeypatch):
    started = threading.Event()
    finish = threading.Event()

    def blocking_cleanup(_retention_days, _batch_size):
        started.set()
        if not finish.wait(timeout=10):
            raise TimeoutError("cleanup test did not release its transaction")
        return 0

    monkeypatch.setattr(
        whatsapp_inbox_cleanup_worker,
        "_cleanup_batch",
        blocking_cleanup,
    )
    task = asyncio.create_task(
        whatsapp_inbox_cleanup_worker._cleanup_batch_without_blocking_event_loop(
            30,
            100,
        )
    )
    try:
        assert await asyncio.to_thread(started.wait, 5)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
    finally:
        finish.set()

    with pytest.raises(asyncio.CancelledError):
        await task


def test_cleanup_worker_recovers_from_database_errors_without_sensitive_logs(
    monkeypatch,
    caplog,
):
    attempts = 0
    sleeps = 0

    async def cleanup_batch(_retention_days, _batch_size):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise SQLAlchemyError("phone number and message body")
        return 0

    async def stop_after_retry(_seconds):
        nonlocal sleeps
        sleeps += 1
        if sleeps == 2:
            raise asyncio.CancelledError

    monkeypatch.setattr(
        whatsapp_inbox_cleanup_worker,
        "get_settings",
        lambda: SimpleNamespace(
            whatsapp_inbox_completed_payload_retention_days=30,
            whatsapp_inbox_cleanup_batch_size=100,
            whatsapp_inbox_cleanup_interval_seconds=1,
        ),
    )
    monkeypatch.setattr(
        whatsapp_inbox_cleanup_worker,
        "_cleanup_batch_without_blocking_event_loop",
        cleanup_batch,
    )
    monkeypatch.setattr(
        whatsapp_inbox_cleanup_worker.asyncio, "sleep", stop_after_retry
    )

    with (
        caplog.at_level(logging.ERROR),
        pytest.raises(asyncio.CancelledError),
    ):
        asyncio.run(
            whatsapp_inbox_cleanup_worker.run_inbound_inbox_payload_cleanup_worker()
        )

    assert attempts == 2
    assert "error_type=SQLAlchemyError" in caplog.text
    assert "phone number and message body" not in caplog.text


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("retention_days", "expect_cleanup"),
    [(None, False), (30, True)],
)
async def test_lifespan_starts_cleanup_only_when_retention_is_configured(
    monkeypatch,
    retention_days,
    expect_cleanup,
):
    started = []

    async def fake_worker(name):
        started.append(name)
        await asyncio.Event().wait()

    settings = SimpleNamespace(
        whatsapp_inbox_completed_payload_retention_days=retention_days,
        validate_production_settings=lambda: None,
    )
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(
        main,
        "run_outbox_retry_worker",
        lambda: fake_worker("outbox"),
    )
    monkeypatch.setattr(
        main,
        "run_inbound_inbox_worker",
        lambda: fake_worker("inbox"),
    )
    monkeypatch.setattr(
        main,
        "run_pending_whatsapp_status_cleanup_worker",
        lambda: fake_worker("pending-status"),
    )
    monkeypatch.setattr(
        main,
        "run_email_outbox_worker",
        lambda: fake_worker("email"),
    )
    monkeypatch.setattr(
        main,
        "run_inbound_inbox_payload_cleanup_worker",
        lambda: fake_worker("inbox-payload-cleanup"),
    )

    async with main.lifespan(None):
        await asyncio.sleep(0)

    assert "outbox" in started
    assert "inbox" in started
    assert "pending-status" in started
    assert ("inbox-payload-cleanup" in started) is expect_cleanup
