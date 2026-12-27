import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.email_outbox_message import (
    EmailOutboxMessage,
    EmailOutboxStatus,
)


def _email_outbox_message(**overrides):
    values = {
        "idempotency_key": uuid.uuid4().hex,
        "recipient": "recipient@example.com",
        "subject": "Complaint assigned",
        "body": "A complaint was assigned to you.",
    }
    values.update(overrides)
    return EmailOutboxMessage(**values)


def test_email_outbox_status_values():
    assert [status.value for status in EmailOutboxStatus] == [
        "PENDING",
        "PROCESSING",
        "RETRY_SCHEDULED",
        "SENT",
        "FAILED",
        "UNCERTAIN",
    ]


def test_email_outbox_constraints_and_indexes_are_named():
    table = EmailOutboxMessage.__table__
    constraint_names = {
        constraint.name for constraint in table.constraints if constraint.name
    }
    index_names = {index.name for index in table.indexes}

    assert "uq_email_outbox_messages_idempotency_key" in constraint_names
    assert "ck_email_outbox_messages_attempts_nonnegative" in constraint_names
    assert "ck_email_outbox_messages_processing_lease" in constraint_names
    assert "ck_email_outbox_messages_retry_schedule" in constraint_names
    assert "ck_email_outbox_messages_sent_timestamp" in constraint_names
    assert "ix_email_outbox_messages_status_next_attempt_at" in index_names
    assert "ix_email_outbox_messages_status_lease_expires_at" in index_names
    assert not table.foreign_keys


def test_email_outbox_database_defaults_and_field_values(db_session):
    message = _email_outbox_message()
    db_session.add(message)
    db_session.flush()
    db_session.refresh(message)

    assert isinstance(message.id, uuid.UUID)
    assert message.idempotency_key
    assert message.recipient == "recipient@example.com"
    assert message.subject == "Complaint assigned"
    assert message.body == "A complaint was assigned to you."
    assert message.status is EmailOutboxStatus.PENDING
    assert message.attempts == 0
    assert message.next_attempt_at is None
    assert message.last_attempt_at is None
    assert message.claim_token is None
    assert message.lease_expires_at is None
    assert message.last_error_code is None
    assert message.last_error is None
    assert message.created_at.tzinfo is not None
    assert message.updated_at.tzinfo is not None
    assert message.sent_at is None


def test_email_outbox_idempotency_key_is_unique(db_session):
    idempotency_key = uuid.uuid4().hex
    db_session.add(_email_outbox_message(idempotency_key=idempotency_key))
    db_session.flush()

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(_email_outbox_message(idempotency_key=idempotency_key))
        db_session.flush()


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {
            "status": EmailOutboxStatus.PROCESSING,
            "claim_token": uuid.uuid4(),
            "lease_expires_at": datetime.now(UTC) + timedelta(minutes=1),
        },
        {
            "status": EmailOutboxStatus.RETRY_SCHEDULED,
            "next_attempt_at": datetime.now(UTC) + timedelta(minutes=1),
        },
        {
            "status": EmailOutboxStatus.SENT,
            "sent_at": datetime.now(UTC),
        },
        {"status": EmailOutboxStatus.FAILED},
        {"status": EmailOutboxStatus.UNCERTAIN},
    ],
    ids=[
        "pending-without-lease",
        "processing-with-lease",
        "retry-scheduled",
        "sent-with-timestamp",
        "failed",
        "uncertain",
    ],
)
def test_email_outbox_accepts_valid_state_and_lease_combinations(
    db_session,
    overrides,
):
    message = _email_outbox_message(**overrides)
    db_session.add(message)
    db_session.flush()


@pytest.mark.parametrize(
    "overrides",
    [
        {
            "status": EmailOutboxStatus.PROCESSING,
            "claim_token": None,
            "lease_expires_at": datetime.now(UTC) + timedelta(minutes=1),
        },
        {
            "status": EmailOutboxStatus.PROCESSING,
            "claim_token": uuid.uuid4(),
            "lease_expires_at": None,
        },
        {
            "status": EmailOutboxStatus.PENDING,
            "claim_token": uuid.uuid4(),
            "lease_expires_at": datetime.now(UTC) + timedelta(minutes=1),
        },
        {
            "status": EmailOutboxStatus.RETRY_SCHEDULED,
            "next_attempt_at": None,
        },
        {
            "status": EmailOutboxStatus.SENT,
            "sent_at": None,
        },
        {"attempts": -1},
    ],
    ids=[
        "processing-missing-token",
        "processing-missing-expiry",
        "pending-retains-lease",
        "retry-missing-time",
        "sent-missing-time",
        "negative-attempt-count",
    ],
)
def test_email_outbox_rejects_invalid_state_and_lease_combinations(
    db_session,
    overrides,
):
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(_email_outbox_message(**overrides))
        db_session.flush()
