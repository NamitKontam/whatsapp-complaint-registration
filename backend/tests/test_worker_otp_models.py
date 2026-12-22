from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.department import Department
from app.models.worker import Worker
from app.models.worker_otp_challenge import (
    WorkerOtpChallenge,
    WorkerOtpDeliveryState,
    WorkerOtpPurpose,
)


def _create_worker(db_session):
    department = Department(name=f"Worker OTP Department {uuid4()}")
    db_session.add(department)
    db_session.flush()
    worker = Worker(
        name=f"Worker OTP {uuid4()}",
        phone_number=f"+1202555{uuid4().int % 10**4:04d}",
        department_id=department.id,
    )
    db_session.add(worker)
    db_session.flush()
    return worker


def _challenge(worker, **values):
    fields = {
        "worker_id": worker.id,
        "purpose": WorkerOtpPurpose.LOGIN,
        "otp_digest": "a" * 64,
        "expires_at": datetime.now(UTC) + timedelta(minutes=5),
        "max_attempts": 5,
        **values,
    }
    return WorkerOtpChallenge(**fields)


def test_worker_otp_challenge_defaults_and_worker_relationship(db_session):
    worker = _create_worker(db_session)
    challenge = _challenge(worker)
    db_session.add(challenge)
    db_session.flush()
    db_session.refresh(challenge)

    assert challenge.id is not None
    assert challenge.worker is worker
    assert challenge.purpose is WorkerOtpPurpose.LOGIN
    assert challenge.delivery_state is WorkerOtpDeliveryState.QUEUED
    assert challenge.delivery_ciphertext is None
    assert challenge.failed_attempt_count == 0
    assert challenge.consumed_at is None
    assert challenge.superseded_at is None
    assert challenge.created_at is not None
    assert challenge.updated_at is not None


def test_only_one_active_challenge_exists_per_worker_and_purpose(db_session):
    worker = _create_worker(db_session)
    existing = _challenge(worker)
    db_session.add(existing)
    db_session.flush()

    duplicate = _challenge(worker)
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(duplicate)
        db_session.flush()

    existing.superseded_at = datetime.now(UTC)
    db_session.flush()
    db_session.add(duplicate)
    db_session.flush()

    assert duplicate.id is not None


def test_worker_deletion_cascades_ephemeral_otp_challenges(db_session):
    worker = _create_worker(db_session)
    challenge = _challenge(worker)
    db_session.add(challenge)
    db_session.commit()
    challenge_id = challenge.id

    db_session.delete(worker)
    db_session.flush()

    assert db_session.scalar(
        select(WorkerOtpChallenge.id).where(
            WorkerOtpChallenge.id == challenge_id
        )
    ) is None


def test_challenge_enforces_attempt_count_bounds(db_session):
    worker = _create_worker(db_session)
    invalid_challenge = _challenge(
        worker,
        failed_attempt_count=6,
    )

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(invalid_challenge)
        db_session.flush()


def test_challenge_requires_a_sha256_digest_length(db_session):
    worker = _create_worker(db_session)
    invalid_challenge = _challenge(worker, otp_digest="short")

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(invalid_challenge)
        db_session.flush()
