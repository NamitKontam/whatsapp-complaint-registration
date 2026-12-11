import os
import sys

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session

from app.core.config import get_settings


def _configured_test_database_url() -> tuple[str, URL]:
    value = get_settings().test_database_url
    if not value:
        raise RuntimeError("TEST_DATABASE_URL is not configured")

    try:
        url = make_url(value)
    except ArgumentError:
        raise RuntimeError("TEST_DATABASE_URL is invalid") from None

    if url.database != "complaints_test_db":
        raise RuntimeError("TEST_DATABASE_URL must target complaints_test_db")

    return value, url


if "app.db.session" in sys.modules:
    raise RuntimeError(
        "Application database session loaded before test database isolation"
    )

_test_database_url, _ = _configured_test_database_url()
os.environ["DATABASE_URL"] = _test_database_url
get_settings.cache_clear()


@pytest.fixture(scope="session")
def test_engine():
    """Create an engine connected exclusively to the test database."""

    test_database_url, test_url = _configured_test_database_url()

    engine = create_engine(
        test_database_url,
        pool_pre_ping=True,
    )

    # Never run automated tests against a database other than the test DB.
    with engine.connect() as connection:
        database_name = connection.scalar(
            text("SELECT current_database()")
        )

    if database_name != "complaints_test_db":
        engine.dispose()
        raise RuntimeError(
            f"Expected complaints_test_db, connected to {database_name}"
        )

    from app.db.session import SessionLocal
    from app.db.session import engine as application_engine

    if application_engine.url != test_url:
        engine.dispose()
        raise RuntimeError(
            "Application database engine is not configured with TEST_DATABASE_URL"
        )

    if SessionLocal.kw.get("bind") is not application_engine:
        engine.dispose()
        raise RuntimeError(
            "Application SessionLocal is not bound to the test database engine"
        )

    with SessionLocal() as application_session:
        application_database_name = application_session.scalar(
            text("SELECT current_database()")
        )

    if application_database_name != "complaints_test_db":
        engine.dispose()
        raise RuntimeError(
            "Application SessionLocal did not connect to complaints_test_db"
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
