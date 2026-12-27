import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models.email_outbox_message import (
    EmailOutboxMessage,
    EmailOutboxStatus,
)
from app.services import email_outbox_service, email_outbox_worker
from app.services.email_sender_service import (
    EmailDeliveryError,
    EmailDeliveryErrorCategory,
)


class TrackingSession(Session):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.was_closed = False

    def close(self):
        self.was_closed = True
        super().close()


@pytest.fixture
def worker_settings(monkeypatch):
    settings = SimpleNamespace(
        email_outbox_batch_size=10,
        email_outbox_poll_interval_seconds=2,
        email_outbox_max_attempts=5,
        email_outbox_retry_base_seconds=10,
        email_outbox_retry_max_seconds=300,
        email_outbox_lease_seconds=120,
    )
    monkeypatch.setattr(email_outbox_worker, "get_settings", lambda: settings)
    monkeypatch.setattr(email_outbox_service, "get_settings", lambda: settings)
    return settings


@pytest.fixture
def worker_sessions(test_engine, monkeypatch):
    sessions = []

    def create_session():
        session = TrackingSession(bind=test_engine)
        sessions.append(session)
        return session

    monkeypatch.setattr(email_outbox_worker, "SessionLocal", create_session)
    return sessions


@pytest.fixture
def email_rows(test_engine):
    message_ids = []

    def create_message(
        *,
        status=EmailOutboxStatus.PENDING,
        claim_token=None,
        lease_expires_at=None,
        created_at=None,
    ):
        message = EmailOutboxMessage(
            idempotency_key=f"worker-test-{uuid.uuid4()}",
            recipient="worker@example.com",
            subject="Complaint assigned",
            body="A complaint was assigned to you.",
            status=status,
            attempts=1 if status is EmailOutboxStatus.PROCESSING else 0,
            claim_token=claim_token,
            lease_expires_at=lease_expires_at,
            created_at=created_at,
        )
        with Session(test_engine) as session:
            session.add(message)
            session.flush()
            message_id = message.id
            session.commit()
        message_ids.append(message_id)
        return message_id

    try:
        yield create_message
    finally:
        if message_ids:
            with Session(test_engine) as cleanup_session:
                cleanup_session.execute(
                    delete(EmailOutboxMessage).where(
                        EmailOutboxMessage.id.in_(message_ids)
                    )
                )
                cleanup_session.commit()


def _read_message(test_engine, message_id):
    with Session(test_engine) as session:
        return session.get(EmailOutboxMessage, message_id)


def _delivery_error(category):
    messages = {
        EmailDeliveryErrorCategory.RETRYABLE_PRE_SEND: (
            "SMTP connection failed before email submission."
        ),
        EmailDeliveryErrorCategory.PERMANENT: "SMTP authentication failed.",
        EmailDeliveryErrorCategory.UNCERTAIN: (
            "SMTP email submission outcome is uncertain."
        ),
    }
    return EmailDeliveryError(messages[category], category=category)


@pytest.mark.anyio
async def test_worker_sends_email_and_closes_each_operation_session(
    test_engine,
    email_rows,
    worker_sessions,
    worker_settings,
    monkeypatch,
):
    message_id = email_rows()

    async def send_email(**kwargs):
        assert kwargs == {
            "recipient": "worker@example.com",
            "subject": "Complaint assigned",
            "body": "A complaint was assigned to you.",
        }
        assert len(worker_sessions) == 2
        assert all(session.was_closed for session in worker_sessions)

    sender = AsyncMock(side_effect=send_email)
    monkeypatch.setattr(email_outbox_worker, "send_email_async", sender)

    await email_outbox_worker._poll_email_outbox_once()

    stored = _read_message(test_engine, message_id)
    assert stored.status is EmailOutboxStatus.SENT
    assert stored.attempts == 1
    assert sender.await_count == 1
    assert len(worker_sessions) == 4
    assert all(session.was_closed for session in worker_sessions)


@pytest.mark.anyio
async def test_worker_does_not_lease_later_emails_while_sending(
    test_engine,
    email_rows,
    worker_sessions,
    worker_settings,
    monkeypatch,
):
    worker_settings.email_outbox_batch_size = 10
    first_id = email_rows(created_at=datetime.now(UTC) - timedelta(seconds=2))
    second_id = email_rows(created_at=datetime.now(UTC) - timedelta(seconds=1))
    send_started = asyncio.Event()
    finish_send = asyncio.Event()
    call_count = 0

    async def send_email(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            send_started.set()
            await finish_send.wait()

    sender = AsyncMock(side_effect=send_email)
    monkeypatch.setattr(email_outbox_worker, "send_email_async", sender)
    poll_task = asyncio.create_task(
        email_outbox_worker._poll_email_outbox_once()
    )

    try:
        await asyncio.wait_for(send_started.wait(), timeout=5)
        first_during_send = _read_message(test_engine, first_id)
        second_during_send = _read_message(test_engine, second_id)
        assert first_during_send.status is EmailOutboxStatus.PROCESSING
        assert second_during_send.status is EmailOutboxStatus.PENDING
        assert second_during_send.claim_token is None
        assert second_during_send.lease_expires_at is None

        finish_send.set()
        await poll_task
    finally:
        finish_send.set()
        if not poll_task.done():
            poll_task.cancel()
            await asyncio.gather(poll_task, return_exceptions=True)

    assert _read_message(test_engine, first_id).status is EmailOutboxStatus.SENT
    assert _read_message(test_engine, second_id).status is EmailOutboxStatus.SENT
    assert sender.await_count == 2
    assert all(session.was_closed for session in worker_sessions)


@pytest.mark.anyio
async def test_worker_schedules_retryable_pre_send_failure(
    test_engine,
    email_rows,
    worker_sessions,
    worker_settings,
    monkeypatch,
):
    message_id = email_rows()
    monkeypatch.setattr(
        email_outbox_worker,
        "send_email_async",
        AsyncMock(
            side_effect=_delivery_error(
                EmailDeliveryErrorCategory.RETRYABLE_PRE_SEND
            )
        ),
    )

    await email_outbox_worker._poll_email_outbox_once()

    stored = _read_message(test_engine, message_id)
    assert stored.status is EmailOutboxStatus.RETRY_SCHEDULED
    assert stored.next_attempt_at is not None
    assert stored.last_error_code == "RETRYABLE_PRE_SEND"
    assert stored.claim_token is None
    assert stored.lease_expires_at is None
    assert all(session.was_closed for session in worker_sessions)


@pytest.mark.anyio
async def test_worker_marks_permanent_failure(
    test_engine,
    email_rows,
    worker_sessions,
    worker_settings,
    monkeypatch,
):
    message_id = email_rows()
    monkeypatch.setattr(
        email_outbox_worker,
        "send_email_async",
        AsyncMock(
            side_effect=_delivery_error(EmailDeliveryErrorCategory.PERMANENT)
        ),
    )

    await email_outbox_worker._poll_email_outbox_once()

    stored = _read_message(test_engine, message_id)
    assert stored.status is EmailOutboxStatus.FAILED
    assert stored.next_attempt_at is None
    assert stored.last_error_code == "PERMANENT"
    assert stored.claim_token is None
    assert stored.lease_expires_at is None
    assert all(session.was_closed for session in worker_sessions)


@pytest.mark.anyio
async def test_worker_marks_uncertain_delivery_without_retry(
    test_engine,
    email_rows,
    worker_sessions,
    worker_settings,
    monkeypatch,
):
    message_id = email_rows()
    monkeypatch.setattr(
        email_outbox_worker,
        "send_email_async",
        AsyncMock(
            side_effect=_delivery_error(EmailDeliveryErrorCategory.UNCERTAIN)
        ),
    )

    await email_outbox_worker._poll_email_outbox_once()

    stored = _read_message(test_engine, message_id)
    assert stored.status is EmailOutboxStatus.UNCERTAIN
    assert stored.next_attempt_at is None
    assert stored.last_error_code == "UNCERTAIN"
    assert stored.claim_token is None
    assert stored.lease_expires_at is None
    assert all(session.was_closed for session in worker_sessions)


@pytest.mark.anyio
async def test_worker_recovers_expired_lease_as_uncertain_without_sending(
    test_engine,
    email_rows,
    worker_sessions,
    worker_settings,
    monkeypatch,
):
    old_claim_token = uuid.uuid4()
    message_id = email_rows(
        status=EmailOutboxStatus.PROCESSING,
        claim_token=old_claim_token,
        lease_expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    sender = AsyncMock()
    monkeypatch.setattr(email_outbox_worker, "send_email_async", sender)

    await email_outbox_worker._poll_email_outbox_once()

    stored = _read_message(test_engine, message_id)
    assert stored.status is EmailOutboxStatus.UNCERTAIN
    assert stored.last_error_code == "LEASE_EXPIRED"
    assert stored.next_attempt_at is None
    assert stored.claim_token is None
    assert stored.lease_expires_at is None
    sender.assert_not_awaited()

    with Session(test_engine) as session:
        assert not email_outbox_service.mark_email_sent(
            session,
            message_id,
            old_claim_token,
        )
    assert all(session.was_closed for session in worker_sessions)


@pytest.mark.anyio
async def test_stale_claim_cannot_finalize_after_claim_token_changes(
    test_engine,
    email_rows,
    worker_sessions,
    worker_settings,
    monkeypatch,
):
    message_id = email_rows()
    replacement_token = uuid.uuid4()
    send_started = asyncio.Event()
    finish_send = asyncio.Event()

    async def send_email(**kwargs):
        assert all(session.was_closed for session in worker_sessions)
        with Session(test_engine) as session:
            message = session.get(EmailOutboxMessage, message_id)
            assert message.status is EmailOutboxStatus.PROCESSING
            assert message.claim_token != replacement_token
            message.claim_token = replacement_token
            message.lease_expires_at = datetime.now(UTC) + timedelta(minutes=2)
            session.commit()
        send_started.set()
        await finish_send.wait()

    monkeypatch.setattr(
        email_outbox_worker,
        "send_email_async",
        AsyncMock(side_effect=send_email),
    )
    poll_task = asyncio.create_task(
        email_outbox_worker._poll_email_outbox_once()
    )

    try:
        await asyncio.wait_for(send_started.wait(), timeout=5)
        finish_send.set()
        await poll_task
    finally:
        finish_send.set()
        if not poll_task.done():
            poll_task.cancel()
            await asyncio.gather(poll_task, return_exceptions=True)

    stored = _read_message(test_engine, message_id)
    assert stored.status is EmailOutboxStatus.PROCESSING
    assert stored.claim_token == replacement_token
    assert stored.sent_at is None
    assert all(session.was_closed for session in worker_sessions)


@pytest.mark.anyio
async def test_one_email_failure_does_not_stop_the_claimed_batch(
    test_engine,
    email_rows,
    worker_sessions,
    worker_settings,
    monkeypatch,
):
    first_id = email_rows(created_at=datetime.now(UTC) - timedelta(seconds=2))
    second_id = email_rows(created_at=datetime.now(UTC) - timedelta(seconds=1))
    sender = AsyncMock(
        side_effect=[
            _delivery_error(EmailDeliveryErrorCategory.PERMANENT),
            None,
        ]
    )
    monkeypatch.setattr(email_outbox_worker, "send_email_async", sender)

    await email_outbox_worker._poll_email_outbox_once()

    assert sender.await_count == 2
    assert _read_message(test_engine, first_id).status is EmailOutboxStatus.FAILED
    assert _read_message(test_engine, second_id).status is EmailOutboxStatus.SENT
    assert all(session.was_closed for session in worker_sessions)


@pytest.mark.anyio
async def test_unexpected_finalization_error_stops_claiming_batch(
    test_engine,
    email_rows,
    worker_sessions,
    worker_settings,
    monkeypatch,
):
    first_id = email_rows(created_at=datetime.now(UTC) - timedelta(seconds=2))
    second_id = email_rows(created_at=datetime.now(UTC) - timedelta(seconds=1))
    sender = AsyncMock()
    monkeypatch.setattr(email_outbox_worker, "send_email_async", sender)

    def fail_finalization(*args, **kwargs):
        raise RuntimeError("database finalization failed")

    monkeypatch.setattr(email_outbox_worker, "mark_email_sent", fail_finalization)

    await email_outbox_worker._poll_email_outbox_once()

    first = _read_message(test_engine, first_id)
    second = _read_message(test_engine, second_id)
    assert sender.await_count == 1
    assert first.status is EmailOutboxStatus.PROCESSING
    assert first.claim_token is not None
    assert first.lease_expires_at is not None
    assert second.status is EmailOutboxStatus.PENDING
    assert second.claim_token is None
    assert all(session.was_closed for session in worker_sessions)


@pytest.mark.anyio
async def test_worker_cancellation_propagates_and_leaves_claim_for_recovery(
    test_engine,
    email_rows,
    worker_sessions,
    worker_settings,
    monkeypatch,
):
    message_id = email_rows()
    send_started = asyncio.Event()
    sender = AsyncMock()

    async def wait_for_shutdown(**kwargs):
        send_started.set()
        await asyncio.Event().wait()

    sender.side_effect = wait_for_shutdown
    monkeypatch.setattr(email_outbox_worker, "send_email_async", sender)
    task = asyncio.create_task(email_outbox_worker._poll_email_outbox_once())

    try:
        await asyncio.wait_for(send_started.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    stored = _read_message(test_engine, message_id)
    assert stored.status is EmailOutboxStatus.PROCESSING
    assert stored.claim_token is not None
    assert all(session.was_closed for session in worker_sessions)


@pytest.mark.anyio
async def test_worker_shutdown_cancellation_is_not_swallowed(
    monkeypatch,
    worker_settings,
):
    poll_started = asyncio.Event()

    async def one_poll():
        return None

    async def wait_for_shutdown(_):
        poll_started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(email_outbox_worker, "_poll_email_outbox_once", one_poll)
    monkeypatch.setattr(
        email_outbox_worker,
        "asyncio",
        SimpleNamespace(
            CancelledError=asyncio.CancelledError,
            sleep=wait_for_shutdown,
        ),
    )
    task = asyncio.create_task(email_outbox_worker.run_email_outbox_worker())

    await asyncio.wait_for(poll_started.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
