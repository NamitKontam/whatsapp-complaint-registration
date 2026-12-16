import os
import sys

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import get_settings
from database_test_support import (
    configured_test_database_url,
    dispose_verified_engine,
    isolated_test_database_configuration,
    transactional_database_session,
    verify_application_session_database,
    verify_engine_database,
)

if "app.db.session" in sys.modules:
    raise RuntimeError(
        "Application database session loaded before test database isolation"
    )

_configuration_context = None
_test_database_url = None
_test_url = None
_development_database_urls = ()
_verified_application_engine = None


def pytest_configure(config):
    global _configuration_context
    global _development_database_urls
    global _test_database_url
    global _test_url

    configuration_context = isolated_test_database_configuration(get_settings)
    test_database_url, test_url, development_database_urls = (
        configuration_context.__enter__()
    )
    _configuration_context = configuration_context
    _test_database_url = test_database_url
    _test_url = test_url
    _development_database_urls = development_database_urls


def _dispose_isolated_application_engine():
    if _verified_application_engine is not None and _test_url is not None:
        dispose_verified_engine(_verified_application_engine, _test_url)


def pytest_unconfigure(config):
    global _configuration_context
    global _development_database_urls
    global _test_database_url
    global _test_url
    global _verified_application_engine

    configuration_context = _configuration_context
    try:
        _dispose_isolated_application_engine()
    finally:
        try:
            if configuration_context is not None:
                configuration_context.__exit__(None, None, None)
        finally:
            _configuration_context = None
            _development_database_urls = ()
            _test_database_url = None
            _test_url = None
            _verified_application_engine = None


@pytest.fixture(scope="session")
def test_engine():
    global _verified_application_engine

    """Create an engine connected exclusively to the selected test database."""

    if _test_database_url is None or _test_url is None:
        raise RuntimeError("Test database isolation was not configured")

    test_database_url, test_url = configured_test_database_url(
        get_settings(),
        development_database_urls=_development_database_urls,
        environment=os.environ,
    )
    if test_database_url != _test_database_url or test_url != _test_url:
        raise RuntimeError("Test database configuration changed during the run")

    engine = create_engine(
        test_database_url,
        pool_pre_ping=True,
    )
    try:
        verify_engine_database(engine, test_url.database)

        from app.db.session import SessionLocal
        from app.db.session import engine as application_engine

        if application_engine.url != test_url:
            raise RuntimeError(
                "Application database engine is not configured "
                "with TEST_DATABASE_URL"
            )

        if SessionLocal.kw.get("bind") is not application_engine:
            raise RuntimeError(
                "Application SessionLocal is not bound to the "
                "test database engine"
            )

        verify_application_session_database(
            SessionLocal,
            test_url.database,
        )
        _verified_application_engine = application_engine

        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db_session(test_engine):
    """Provide a test session whose changes are rolled back afterward."""

    with transactional_database_session(test_engine, Session) as session:
        yield session
