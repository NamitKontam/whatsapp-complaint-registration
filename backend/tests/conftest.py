
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.jwt import create_access_token
from app.db.session import get_db
from app.main import app
from app.models.admin import Admin, AdminRole


@pytest.fixture(scope="session")
def test_engine():
    """Create an engine connected exclusively to the test database."""

    settings = get_settings()

    if not settings.test_database_url:
        raise RuntimeError("TEST_DATABASE_URL is not configured")

    engine = create_engine(
        settings.test_database_url,
        pool_pre_ping=True,
    )

    # Safety check: never run automated tests against the development DB.
    with engine.connect() as connection:
        database_name = connection.scalar(
            text("SELECT current_database()")
        )

    if database_name != "complaints_test_db":
        engine.dispose()
        raise RuntimeError(
            f"Expected complaints_test_db, connected to {database_name}"
        )

    yield engine

    engine.dispose()


@pytest.fixture
def db_session(test_engine):
    """Provide a test session whose changes are rolled back afterward."""

    connection = test_engine.connect()
    transaction = connection.begin()

    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )

    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()

@pytest.fixture
def authenticated_admin_client(db_session):
    """Provide an API client authenticated as an active admin."""

    admin = Admin(
        name="API Test Admin",
        email="api-test-admin@example.com",
        password_hash="test-password-hash",
        role=AdminRole.ADMIN,
        is_active=True,
    )
    db_session.add(admin)
    db_session.flush()

    app.dependency_overrides[get_db] = lambda: db_session

    token = create_access_token(str(admin.id))

    client = TestClient(app)
    client.headers.update(
        {"Authorization": f"Bearer {token}"}
    )

    try:
        yield client, admin
    finally:
        app.dependency_overrides.pop(get_db, None)