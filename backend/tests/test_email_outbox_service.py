import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.email_outbox_message import (
    EmailOutboxMessage,
    EmailOutboxStatus,
)
from app.services import email_outbox_service as outbox
from app.services.email_sender_service import (
    EmailDeliveryError,
    EmailDeliveryErrorCategory,
)

NOW = datetime(2026, 2, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def email_outbox_settings(monkeypatch):
    settings = type(
        "EmailOutboxSettings",
        (),
        {
            "email_outbox_batch_size": 3,
            "email_outbox_max_attempts": 3,
            "email_outbox_retry_base_seconds": 10,
            "email_outbox_retry_max_seconds": 25,
            "email_outbox_lease_seconds": 90,
        },
    )()
    monkeypatch.setattr(outbox, "get_settings", lambda: settings)
    return settings


@pytest.fixture
def committed_email_rows(test_engine):
    message_ids = []

    def create_message(**kwargs):
        with Session(test_engine) as session:
            message = _new_message(session, **kwargs)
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


def _new_message(
    session,
    *,
    status=EmailOutboxStatus.PENDING,
    next_attempt_at=None,
    created_at=None,
    attempts=0,
):
    message = EmailOutboxMessage(
        idempotency_key=f"test-email-{uuid.uuid4()}",
        recipient="worker@example.com",
        subject="Complaint assigned",
        body="A complaint was assigned to you.",
        status=status,
        attempts=attempts,
        next_attempt_at=next_attempt_at,
        created_at=created_at,
    )
    session.add(message)
    session.flush()
    return message


def _call_with_session(test_engine, operation, *args, **kwargs):
    with Session(test_engine) as session:
        return operation(session, *args, **kwargs)


def _load_message(test_engine, message_id):
    with Session(test_engine) as session:
        return session.get(EmailOutboxMessage, message_id)


def _retryable_error():
    return EmailDeliveryError(
        "SMTP connection failed before email submission.",
        category=EmailDeliveryErrorCategory.RETRYABLE_PRE_SEND,
    )


def test_enqueue_email_flushes_without_committing_the_callers_transaction(
    db_session,
):
    transaction = db_session.begin()

    message = outbox.enqueue_email(
        db_session,
        idempotency_key="complaint-assigned:123",
        recipient="worker@example.com",
        subject="Complaint assigned",
        body="A complaint was assigned to you.",
    )

    assert message.status is EmailOutboxStatus.PENDING
    assert message.attempts == 0
    assert db_session.get_transaction() is transaction
    assert db_session.get(EmailOutboxMessage, message.id) is message


def test_enqueue_duplicate_key_returns_existing_matching_payload(db_session):
    first = outbox.enqueue_email(
        db_session,
        idempotency_key="complaint-assigned:duplicate",
        recipient="worker@example.com",
        subject="Complaint assigned",
        body="A complaint was assigned to you.",
    )

    duplicate = outbox.enqueue_email(
        db_session,
        idempotency_key="complaint-assigned:duplicate",
        recipient="worker@example.com",
        subject="Complaint assigned",
        body="A complaint was assigned to you.",
    )

    assert duplicate.id == first.id
    assert duplicate.status is EmailOutboxStatus.PENDING


def test_mismatched_duplicate_does_not_leave_session_unusable(db_session):
    outbox.enqueue_email(
        db_session,
        idempotency_key="complaint-assigned:mismatch",
        recipient="worker@example.com",
        subject="Complaint assigned",
        body="Original body.",
    )

    with pytest.raises(
        outbox.EmailOutboxIdempotencyConflict,
        match="different payload",
    ):
        outbox.enqueue_email(
            db_session,
            idempotency_key="complaint-assigned:mismatch",
            recipient="worker@example.com",
            subject="Complaint assigned",
            body="Changed body.",
        )

    assert outbox.enqueue_email(
        db_session,
        idempotency_key="complaint-assigned:after-mismatch",
        recipient="worker@example.com",
        subject="Complaint assigned",
        body="A complaint was assigned to you.",
    )
    assert db_session.execute(select(EmailOutboxMessage.id)).first() is not None


def test_concurrent_duplicate_enqueue_returns_one_record_and_keeps_sessions_usable(
    test_engine,
):
    key = f"concurrent-email-{uuid.uuid4()}"
    barrier = Barrier(2)

    def enqueue_in_independent_session():
        with Session(test_engine) as session:
            barrier.wait(timeout=10)
            message = outbox.enqueue_email(
                session,
                idempotency_key=key,
                recipient="worker@example.com",
                subject="Complaint assigned",
                body="A complaint was assigned to you.",
            )
            message_id = message.id
            assert session.scalar(
                select(EmailOutboxMessage.id).where(
                    EmailOutboxMessage.id == message_id
                )
            ) == message_id
            assert session.scalar(
                select(func.count()).where(
                    EmailOutboxMessage.idempotency_key == key
                )
            ) == 1
            session.commit()
            return (
                message_id,
                message.idempotency_key,
                message.recipient,
                message.subject,
                message.body,
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(
                executor.map(
                    lambda _: enqueue_in_independent_session(),
                    range(2),
                )
            )
        assert results[0] == results[1]
        with Session(test_engine) as verification_session:
            assert verification_session.scalar(
                select(func.count()).where(
                    EmailOutboxMessage.idempotency_key == key
                )
            ) == 1
    finally:
        with Session(test_engine) as cleanup_session:
            cleanup_session.execute(
                delete(EmailOutboxMessage).where(
                    EmailOutboxMessage.idempotency_key == key
                )
            )
            cleanup_session.commit()


def test_claims_pending_and_due_retry_but_not_future_retry(
    test_engine,
    committed_email_rows,
    email_outbox_settings,
):
    pending_id = committed_email_rows()
    due_retry_id = committed_email_rows(
        status=EmailOutboxStatus.RETRY_SCHEDULED,
        next_attempt_at=NOW,
    )
    future_retry_id = committed_email_rows(
        status=EmailOutboxStatus.RETRY_SCHEDULED,
        next_attempt_at=NOW + timedelta(seconds=1),
    )

    claimed = _call_with_session(
        test_engine,
        outbox.claim_due_emails,
        now=NOW,
    )

    assert {message.id for message in claimed} == {pending_id, due_retry_id}
    assert future_retry_id not in {message.id for message in claimed}
    assert all(
        _load_message(test_engine, message.id).status
        is EmailOutboxStatus.PROCESSING
        for message in claimed
    )


def test_claim_obeys_batch_size_and_creation_order(
    test_engine,
    committed_email_rows,
    email_outbox_settings,
):
    email_outbox_settings.email_outbox_batch_size = 2
    first_id = committed_email_rows(created_at=NOW - timedelta(minutes=3))
    second_id = committed_email_rows(created_at=NOW - timedelta(minutes=2))
    third_id = committed_email_rows(created_at=NOW - timedelta(minutes=1))

    claimed = _call_with_session(
        test_engine,
        outbox.claim_due_emails,
        now=NOW,
    )

    assert [message.id for message in claimed] == [first_id, second_id]
    assert third_id not in {message.id for message in claimed}


def test_claim_creates_token_lease_and_updates_attempt_metadata(
    test_engine,
    committed_email_rows,
    email_outbox_settings,
):
    message_id = committed_email_rows()

    claimed = _call_with_session(
        test_engine,
        outbox.claim_due_emails,
        now=NOW,
    )[0]
    stored = _load_message(test_engine, message_id)

    assert claimed.id == message_id
    assert isinstance(claimed.claim_token, uuid.UUID)
    assert claimed.lease_expires_at == NOW + timedelta(seconds=90)
    assert stored.claim_token == claimed.claim_token
    assert stored.lease_expires_at == claimed.lease_expires_at
    assert stored.attempts == 1
    assert stored.last_attempt_at == NOW
    assert stored.next_attempt_at is None


def test_successful_finalization_marks_sent_and_clears_claim(
    test_engine,
    committed_email_rows,
    email_outbox_settings,
):
    message_id = committed_email_rows()
    claimed = _call_with_session(
        test_engine,
        outbox.claim_due_emails,
        now=NOW,
    )[0]

    assert _call_with_session(
        test_engine,
        outbox.mark_email_sent,
        message_id,
        claimed.claim_token,
        sent_at=NOW + timedelta(seconds=5),
    )

    stored = _load_message(test_engine, message_id)
    assert stored.status is EmailOutboxStatus.SENT
    assert stored.sent_at == NOW + timedelta(seconds=5)
    assert stored.claim_token is None
    assert stored.lease_expires_at is None
    assert stored.next_attempt_at is None
    assert stored.last_error_code is None
    assert stored.last_error is None


def test_stale_claim_token_cannot_change_any_final_state(
    test_engine,
    committed_email_rows,
    email_outbox_settings,
):
    message_id = committed_email_rows()
    claimed = _call_with_session(
        test_engine,
        outbox.claim_due_emails,
        now=NOW,
    )[0]
    stale_token = uuid.uuid4()

    assert not _call_with_session(
        test_engine,
        outbox.mark_email_sent,
        message_id,
        stale_token,
    )
    assert not _call_with_session(
        test_engine,
        outbox.schedule_email_retry,
        message_id,
        stale_token,
        _retryable_error(),
        now=NOW,
    )
    assert not _call_with_session(
        test_engine,
        outbox.mark_email_failed,
        message_id,
        stale_token,
        EmailDeliveryError(
            "SMTP authentication failed.",
            category=EmailDeliveryErrorCategory.PERMANENT,
        ),
    )
    assert not _call_with_session(
        test_engine,
        outbox.mark_email_uncertain,
        message_id,
        stale_token,
        EmailDeliveryError(
            "SMTP email submission outcome is uncertain.",
            category=EmailDeliveryErrorCategory.UNCERTAIN,
        ),
    )

    stored = _load_message(test_engine, message_id)
    assert stored.status is EmailOutboxStatus.PROCESSING
    assert stored.claim_token == claimed.claim_token


def test_retry_schedule_uses_bounded_exponential_backoff(
    test_engine,
    committed_email_rows,
    email_outbox_settings,
):
    email_outbox_settings.email_outbox_max_attempts = 4
    message_id = committed_email_rows()
    first_claim = _call_with_session(
        test_engine,
        outbox.claim_due_emails,
        now=NOW,
    )[0]

    assert _call_with_session(
        test_engine,
        outbox.schedule_email_retry,
        message_id,
        first_claim.claim_token,
        _retryable_error(),
        now=NOW,
    )
    stored = _load_message(test_engine, message_id)
    assert stored.status is EmailOutboxStatus.RETRY_SCHEDULED
    assert stored.next_attempt_at == NOW + timedelta(seconds=10)
    assert stored.claim_token is None
    assert stored.lease_expires_at is None
    assert stored.last_error_code == "RETRYABLE_PRE_SEND"

    second_claim = _call_with_session(
        test_engine,
        outbox.claim_due_emails,
        now=stored.next_attempt_at,
    )[0]
    assert _call_with_session(
        test_engine,
        outbox.schedule_email_retry,
        message_id,
        second_claim.claim_token,
        _retryable_error(),
        now=stored.next_attempt_at,
    )
    stored = _load_message(test_engine, message_id)
    assert stored.next_attempt_at == NOW + timedelta(seconds=30)

    third_claim = _call_with_session(
        test_engine,
        outbox.claim_due_emails,
        now=stored.next_attempt_at,
    )[0]
    assert _call_with_session(
        test_engine,
        outbox.schedule_email_retry,
        message_id,
        third_claim.claim_token,
        _retryable_error(),
        now=stored.next_attempt_at,
    )
    stored = _load_message(test_engine, message_id)
    assert stored.next_attempt_at == NOW + timedelta(seconds=55)


def test_retry_attempt_limit_marks_email_failed(
    test_engine,
    committed_email_rows,
    email_outbox_settings,
):
    email_outbox_settings.email_outbox_max_attempts = 1
    message_id = committed_email_rows()
    claimed = _call_with_session(
        test_engine,
        outbox.claim_due_emails,
        now=NOW,
    )[0]

    assert _call_with_session(
        test_engine,
        outbox.schedule_email_retry,
        message_id,
        claimed.claim_token,
        _retryable_error(),
        now=NOW,
    )

    stored = _load_message(test_engine, message_id)
    assert stored.status is EmailOutboxStatus.FAILED
    assert stored.next_attempt_at is None
    assert stored.last_error_code == "MAX_ATTEMPTS"
    assert stored.claim_token is None
    assert stored.lease_expires_at is None


def test_permanent_failure_records_safe_error_and_clears_claim(
    test_engine,
    committed_email_rows,
    email_outbox_settings,
):
    message_id = committed_email_rows()
    claimed = _call_with_session(
        test_engine,
        outbox.claim_due_emails,
        now=NOW,
    )[0]
    error = EmailDeliveryError(
        "SMTP authentication failed.",
        category=EmailDeliveryErrorCategory.PERMANENT,
    )

    assert _call_with_session(
        test_engine,
        outbox.mark_email_failed,
        message_id,
        claimed.claim_token,
        error,
    )

    stored = _load_message(test_engine, message_id)
    assert stored.status is EmailOutboxStatus.FAILED
    assert stored.last_error_code == "PERMANENT"
    assert stored.last_error == (
        "Email delivery failed due to a permanent SMTP error."
    )
    assert stored.claim_token is None
    assert stored.lease_expires_at is None


def test_uncertain_delivery_is_not_scheduled_for_retry(
    test_engine,
    committed_email_rows,
    email_outbox_settings,
):
    message_id = committed_email_rows()
    claimed = _call_with_session(
        test_engine,
        outbox.claim_due_emails,
        now=NOW,
    )[0]
    error = EmailDeliveryError(
        "SMTP email submission outcome is uncertain.",
        category=EmailDeliveryErrorCategory.UNCERTAIN,
    )

    assert _call_with_session(
        test_engine,
        outbox.mark_email_uncertain,
        message_id,
        claimed.claim_token,
        error,
    )

    stored = _load_message(test_engine, message_id)
    assert stored.status is EmailOutboxStatus.UNCERTAIN
    assert stored.next_attempt_at is None
    assert stored.last_error_code == "UNCERTAIN"
    assert stored.claim_token is None
    assert stored.lease_expires_at is None
    assert (
        _call_with_session(
            test_engine,
            outbox.claim_due_emails,
            now=NOW + timedelta(days=1),
        )
        == []
    )
