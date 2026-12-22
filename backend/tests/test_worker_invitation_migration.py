import importlib.util
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine

from app.core.config import get_settings
from app.models.department import Department
from app.models.outbound_whatsapp_message import (
    OutboundMessageStatus,
    OutboundMessageType,
    OutboundWhatsAppMessage,
)
from app.models.worker import Worker
from app.models.worker_invitation import WorkerInvitation
from app.models.worker_otp_challenge import WorkerOtpChallenge, WorkerOtpPurpose

_MIGRATION_PATH = (
    Path(__file__).parents[1]
    / "alembic"
    / "versions"
    / "e4b7c2d9a1f6_worker_invitation_consent_outbox.py"
)
_LATEST_SCHEMA_REVISION = "ca71e9b60d42"
_MIGRATION_SPEC = importlib.util.spec_from_file_location(
    "worker_invitation_consent_outbox_migration",
    _MIGRATION_PATH,
)
if _MIGRATION_SPEC is None or _MIGRATION_SPEC.loader is None:
    raise RuntimeError("Unable to load Worker invitation migration")
_MIGRATION = importlib.util.module_from_spec(_MIGRATION_SPEC)
_MIGRATION_SPEC.loader.exec_module(_MIGRATION)


@pytest.fixture
def migration_connection(test_engine):
    settings = get_settings()
    if not settings.test_migration_database_url:
        raise RuntimeError("TEST_MIGRATION_DATABASE_URL is not configured")

    migration_engine = create_engine(settings.test_migration_database_url)
    try:
        with migration_engine.connect() as connection:
            transaction = connection.begin()
            try:
                database_name = connection.scalar(sa.text("SELECT current_database()"))
                if database_name != test_engine.url.database:
                    raise RuntimeError(
                        "Migration test connection is not using the isolated "
                        "application test database"
                    )
                current_revision = connection.scalar(
                    sa.text("SELECT version_num FROM alembic_version")
                )
                if current_revision != _LATEST_SCHEMA_REVISION:
                    raise RuntimeError(
                        "Migration tests require the latest schema revision"
                    )
                yield connection
            finally:
                transaction.rollback()
    finally:
        migration_engine.dispose()


def _insert_invitation(connection):
    suffix = uuid.uuid4().hex
    department_id = uuid.uuid4()
    worker_id = uuid.uuid4()
    invitation_id = uuid.uuid4()
    consent_granted_at = datetime.now(UTC)

    connection.execute(
        sa.insert(Department).values(
            id=department_id,
            name=f"Migration test department {suffix}",
        )
    )
    connection.execute(
        sa.insert(Worker).values(
            id=worker_id,
            name="Migration Test Worker",
            phone_number=f"+1202555{int(suffix[:4], 16) % 10000:04d}",
            department_id=department_id,
            whatsapp_notification_consent=True,
            whatsapp_notification_consent_at=consent_granted_at,
            whatsapp_notification_consent_source="TEST",
        )
    )
    connection.execute(
        sa.insert(WorkerInvitation).values(
            id=invitation_id,
            worker_id=worker_id,
            consent_granted_at=consent_granted_at,
            consent_source="TEST",
        )
    )
    return invitation_id


def _insert_invitation_outbox(connection, invitation_id):
    outbox_id = uuid.uuid4()
    connection.execute(
        sa.insert(OutboundWhatsAppMessage).values(
            id=outbox_id,
            worker_invitation_id=invitation_id,
            recipient="+12025550199",
            body=None,
            message_type=OutboundMessageType.TEMPLATE,
            template_name="worker_invitation",
            template_language_code="en_US",
            status=OutboundMessageStatus.PENDING,
            attempts=0,
        )
    )
    return outbox_id


def _run_downgrade(connection):
    with Operations.context(MigrationContext.configure(connection)):
        _MIGRATION.downgrade()


def _count_rows(connection, model):
    return connection.scalar(sa.select(sa.func.count()).select_from(model.__table__))


def test_worker_invitation_migration_downgrade_succeeds_when_empty(
    migration_connection,
):
    assert _count_rows(migration_connection, WorkerInvitation) == 0
    assert (
        migration_connection.scalar(
            sa.select(sa.func.count())
            .select_from(OutboundWhatsAppMessage.__table__)
            .where(OutboundWhatsAppMessage.worker_invitation_id.is_not(None))
        )
        == 0
    )

    _run_downgrade(migration_connection)

    legacy_constraint = migration_connection.scalar(
        sa.text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = 'outbound_whatsapp_messages'::regclass "
            "AND conname = 'ck_outbox_one_inbound_source'"
        )
    )
    assert "worker_otp_challenge_id" in legacy_constraint
    assert "worker_invitation_id" not in legacy_constraint
    assert (
        migration_connection.scalar(sa.text("SELECT to_regclass('worker_invitations')"))
        is None
    )


def test_worker_invitation_migration_downgrade_refuses_existing_invitation(
    migration_connection,
):
    invitation_id = _insert_invitation(migration_connection)

    with pytest.raises(RuntimeError, match="reconcile invitation records"):
        _run_downgrade(migration_connection)

    assert _count_rows(migration_connection, WorkerInvitation) == 1
    assert (
        migration_connection.scalar(
            sa.select(WorkerInvitation.id).where(WorkerInvitation.id == invitation_id)
        )
        == invitation_id
    )


def test_worker_invitation_migration_downgrade_refuses_existing_outbox_record(
    migration_connection,
):
    invitation_id = _insert_invitation(migration_connection)
    outbox_id = _insert_invitation_outbox(migration_connection, invitation_id)

    with pytest.raises(RuntimeError, match="reconcile invitation records"):
        _run_downgrade(migration_connection)

    assert _count_rows(migration_connection, WorkerInvitation) == 1
    assert (
        migration_connection.scalar(
            sa.select(OutboundWhatsAppMessage.worker_invitation_id).where(
                OutboundWhatsAppMessage.id == outbox_id
            )
        )
        == invitation_id
    )


def test_worker_invitation_migration_upgrade_preserves_existing_worker_and_outbox(
    migration_connection,
):
    _run_downgrade(migration_connection)

    department_id = uuid.uuid4()
    worker_id = uuid.uuid4()
    challenge_id = uuid.uuid4()
    outbox_id = uuid.uuid4()
    now = datetime.now(UTC)
    migration_connection.execute(
        sa.insert(Department).values(
            id=department_id,
            name=f"Pre-invitation department {uuid.uuid4()}",
        )
    )
    migration_connection.execute(
        sa.text(
            "INSERT INTO workers (id, name, phone_number, department_id) "
            "VALUES (:id, :name, :phone_number, :department_id)"
        ),
        {
            "id": worker_id,
            "name": "Existing Worker",
            "phone_number": "+12025550198",
            "department_id": department_id,
        },
    )
    migration_connection.execute(
        sa.insert(WorkerOtpChallenge).values(
            id=challenge_id,
            worker_id=worker_id,
            purpose=WorkerOtpPurpose.LOGIN,
            otp_digest="a" * 64,
            created_at=now,
            expires_at=now + timedelta(minutes=5),
            max_attempts=5,
        )
    )
    migration_connection.execute(
        sa.insert(OutboundWhatsAppMessage.__table__).values(
            id=outbox_id,
            worker_otp_challenge_id=challenge_id,
            recipient="+12025550198",
            body=None,
            interactive_buttons=None,
            message_type=OutboundMessageType.TEMPLATE,
            template_name="worker_login_otp",
            template_language_code="en_US",
            status=OutboundMessageStatus.PENDING,
            attempts=0,
        )
    )

    with Operations.context(MigrationContext.configure(migration_connection)):
        _MIGRATION.upgrade()

    assert (
        migration_connection.scalar(
            sa.select(Worker.whatsapp_notification_consent).where(
                Worker.id == worker_id
            )
        )
        is False
    )
    assert (
        migration_connection.scalar(
            sa.select(OutboundWhatsAppMessage.id).where(
                OutboundWhatsAppMessage.id == outbox_id,
                OutboundWhatsAppMessage.worker_otp_challenge_id == challenge_id,
                OutboundWhatsAppMessage.worker_invitation_id.is_(None),
            )
        )
        == outbox_id
    )
