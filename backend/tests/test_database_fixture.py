
from functools import lru_cache
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from database_test_support import (
    AUDIT_TEST_DATABASE_OPT_IN,
    configured_test_database_url,
    dispose_verified_engine,
    effective_database_target,
    isolated_test_database_configuration,
    transactional_database_session,
    verify_application_session_database,
    verify_engine_database,
)


def _settings(
    test_database_url,
    *,
    database_url=None,
    migration_database_url=None,
):
    return SimpleNamespace(
        test_database_url=test_database_url,
        database_url=database_url,
        migration_database_url=migration_database_url,
    )


def _assert_target_collision(test_database_url, development_database_url):
    with pytest.raises(RuntimeError, match="development database"):
        configured_test_database_url(
            _settings(test_database_url),
            development_database_urls=(development_database_url,),
            environment={},
        )


def test_default_test_database_is_accepted():
    _, url = configured_test_database_url(
        _settings("postgresql+psycopg://localhost/complaints_test_db"),
        development_database_urls=(),
        environment={},
    )

    assert url.database == "complaints_test_db"


def test_audit_database_requires_explicit_opt_in():
    settings = _settings(
        "postgresql+psycopg://localhost/complaints_phase8_audit_db"
    )
    environment = {}

    with pytest.raises(RuntimeError, match="unapproved database"):
        configured_test_database_url(
            settings,
            development_database_urls=(),
            environment=environment,
        )

    environment[AUDIT_TEST_DATABASE_OPT_IN] = "1"
    _, url = configured_test_database_url(
        settings,
        development_database_urls=(),
        environment=environment,
    )

    assert url.database == "complaints_phase8_audit_db"


def test_normal_audit_database_configuration_is_accepted():
    test_url = (
        "postgresql+psycopg://audit-db/"
        "complaints_phase8_audit_db"
    )
    settings = _settings(
        test_url,
        database_url="postgresql+psycopg://dev-db/complaints_dev_db",
        migration_database_url=(
            "postgresql+psycopg://migration-db/complaints_migration_db"
        ),
    )

    _, url = configured_test_database_url(
        settings,
        environment={AUDIT_TEST_DATABASE_OPT_IN: "1"},
    )

    assert url.database == "complaints_phase8_audit_db"


@pytest.mark.parametrize(
    "development_url_field",
    ["database_url", "migration_database_url"],
)
def test_configured_development_and_migration_targets_are_rejected(
    development_url_field,
):
    database_url = "postgresql+psycopg://localhost/complaints_test_db"

    with pytest.raises(RuntimeError, match="development database"):
        configured_test_database_url(
            _settings(
                database_url,
                **{development_url_field: database_url},
            ),
            environment={},
        )


@pytest.mark.parametrize(
    ("test_url", "development_url"),
    [
        (
            "postgresql+psycopg://DB.EXAMPLE./complaints_test_db",
            "postgresql+psycopg://db.example/complaints_test_db",
        ),
        (
            "postgresql+psycopg://localhost/complaints_test_db",
            "postgresql+psycopg://127.0.0.1/complaints_test_db",
        ),
        (
            "postgresql+psycopg://localhost/complaints_test_db",
            "postgresql+psycopg://[::1]/complaints_test_db",
        ),
    ],
)
def test_normalized_host_aliases_are_rejected(test_url, development_url):
    _assert_target_collision(test_url, development_url)


def test_query_host_override_is_the_effective_destination():
    target = effective_database_target(
        make_url(
            "postgresql+psycopg://unrelated/"
            "complaints_test_db?host=LOCALHOST."
        ),
        {},
    )

    assert target.host == "loopback"
    assert target.port == 5432
    port_target = effective_database_target(
        make_url(
            "postgresql+psycopg://localhost:5432/"
            "complaints_test_db?port=5433"
        ),
        {},
    )
    assert port_target.port == 5433
    _assert_target_collision(
        "postgresql+psycopg://unrelated/"
        "complaints_test_db?host=localhost",
        "postgresql+psycopg://127.0.0.1/complaints_test_db",
    )
    _assert_target_collision(
        "postgresql+psycopg://localhost:5432/"
        "complaints_test_db?port=5433",
        "postgresql+psycopg://127.0.0.1:5433/complaints_test_db",
    )


def test_query_hostaddr_override_is_the_effective_destination():
    target = effective_database_target(
        make_url(
            "postgresql+psycopg://localhost/"
            "complaints_test_db?hostaddr=127.0.0.1"
        ),
        {},
    )

    assert target.host == "loopback"
    _assert_target_collision(
        "postgresql+psycopg://localhost/"
        "complaints_test_db?hostaddr=127.0.0.1",
        "postgresql+psycopg://localhost/complaints_test_db",
    )
    environment_target = effective_database_target(
        make_url("postgresql+psycopg:///complaints_test_db"),
        {"PGHOST": "localhost", "PGHOSTADDR": "127.0.0.1"},
    )
    assert environment_target.host == "loopback"


def test_conflicting_host_and_hostaddr_fail_closed():
    conflicting_url = make_url(
        "postgresql+psycopg://localhost/"
        "complaints_test_db?hostaddr=192.0.2.1"
    )
    with pytest.raises(RuntimeError, match="host and hostaddr"):
        effective_database_target(conflicting_url, {})

    unknown_equivalence_url = make_url(
        "postgresql+psycopg://database.internal/"
        "complaints_test_db?hostaddr=192.0.2.1"
    )
    with pytest.raises(RuntimeError, match="host and hostaddr"):
        effective_database_target(unknown_equivalence_url, {})


def test_unix_socket_query_override_is_normalized_and_checked():
    socket_url = make_url(
        "postgresql+psycopg://ignored/complaints_test_db"
        "?host=%2Fvar%2Frun%2Fpostgresql%2F..%2Fpostgresql"
    )
    target = effective_database_target(socket_url, {})

    assert target.destination_type == "socket"
    assert target.host == "/var/run/postgresql"
    _assert_target_collision(
        str(socket_url),
        "postgresql+psycopg://ignored/complaints_test_db"
        "?host=%2Fvar%2Frun%2Fpostgresql",
    )


def test_socket_and_tcp_destinations_with_same_database_are_ambiguous():
    with pytest.raises(RuntimeError, match="Cannot establish"):
        configured_test_database_url(
            _settings(
                "postgresql+psycopg://ignored/complaints_test_db"
                "?host=%2Fvar%2Frun%2Fpostgresql"
            ),
            development_database_urls=(
                "postgresql+psycopg://localhost/complaints_test_db",
            ),
            environment={},
        )


def test_equivalent_destinations_ignore_credentials_and_url_encoding():
    test_url = make_url(
        "postgresql+psycopg://audit%40user:placeholder%3Asecret@"
        "LOCALHOST.:05432/complaints_test_db"
    )
    development_url = make_url(
        "postgresql+psycopg://other:placeholder@"
        "127.0.0.1:5432/complaints_test_db"
    )

    assert effective_database_target(test_url, {}) == (
        effective_database_target(development_url, {})
    )
    with pytest.raises(RuntimeError, match="development database"):
        configured_test_database_url(
            _settings(str(test_url)),
            development_database_urls=(str(development_url),),
            environment={},
        )


def test_different_ports_are_distinct_destinations():
    _, url = configured_test_database_url(
        _settings("postgresql+psycopg://localhost:5433/complaints_test_db"),
        development_database_urls=(
            "postgresql+psycopg://127.0.0.1:5432/complaints_test_db",
        ),
        environment={},
    )

    assert url.port == 5433


def test_unknown_host_equivalence_fails_closed():
    with pytest.raises(RuntimeError, match="Cannot establish"):
        configured_test_database_url(
            _settings("postgresql+psycopg://audit.internal/complaints_test_db"),
            development_database_urls=(
                (
                    "postgresql+psycopg://development.internal/"
                    "complaints_test_db"
                ),
            ),
            environment={},
        )


def test_environment_host_is_used_when_url_host_is_omitted():
    with pytest.raises(RuntimeError, match="development database"):
        configured_test_database_url(
            _settings("postgresql+psycopg:///complaints_test_db"),
            development_database_urls=(
                "postgresql+psycopg://127.0.0.1/complaints_test_db",
            ),
            environment={"PGHOST": "localhost"},
        )


@pytest.mark.parametrize(
    ("test_database_url", "error"),
    [
        (None, "not configured"),
        ("not-a-valid-url", "invalid"),
    ],
)
def test_missing_or_malformed_test_database_url_is_rejected(
    test_database_url,
    error,
):
    with pytest.raises(RuntimeError, match=error):
        configured_test_database_url(
            _settings(test_database_url),
            development_database_urls=(),
            environment={},
        )


def test_unexpected_database_name_is_rejected_even_with_audit_opt_in():
    with pytest.raises(RuntimeError, match="unapproved database"):
        configured_test_database_url(
            _settings("postgresql+psycopg://localhost/complaints_dev_db"),
            development_database_urls=(),
            environment={AUDIT_TEST_DATABASE_OPT_IN: "1"},
        )


class _FakeConnection:
    def __init__(self, database_name=None, error=None):
        self.database_name = database_name
        self.error = error

    def scalar(self, query):
        if self.error:
            raise self.error
        return self.database_name


class _FakeApplicationSession:
    def __init__(self, connection):
        self._connection = connection

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def connection(self):
        return self._connection


def _fake_application_session_factory(database_name):
    def create_session():
        return _FakeApplicationSession(_FakeConnection(database_name))

    return create_session


class _FakeConnectionContext:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self.connection

    def __exit__(self, *args):
        return False


class _FakeEngine:
    def __init__(self, connection, url=None):
        self.connection_context = _FakeConnectionContext(connection)
        self.disposed = False
        self.url = url

    def connect(self):
        return self.connection_context

    def dispose(self):
        self.disposed = True


def _cached_settings_loader(environment, test_database_url, *, mismatch=False):
    @lru_cache(maxsize=1)
    def load_settings():
        database_url = environment.get("DATABASE_URL")
        if mismatch and database_url == test_database_url:
            database_url = (
                "postgresql+psycopg://unexpected/"
                "complaints_phase8_audit_db"
            )
        return _settings(
            test_database_url,
            database_url=database_url,
        )

    return load_settings


def test_configuration_is_restored_after_normal_teardown():
    development_url = "postgresql+psycopg://dev/complaints_dev_db"
    audit_url = (
        "postgresql+psycopg://audit/"
        "complaints_phase8_audit_db"
    )
    environment = {
        "DATABASE_URL": development_url,
        AUDIT_TEST_DATABASE_OPT_IN: "1",
    }
    settings_loader = _cached_settings_loader(environment, audit_url)

    with isolated_test_database_configuration(
        settings_loader,
        environment,
    ) as (selected_url, selected_parsed_url, _):
        assert environment["DATABASE_URL"] == audit_url
        assert selected_url == audit_url
        assert selected_parsed_url.database == "complaints_phase8_audit_db"
        assert settings_loader().database_url == audit_url

    assert environment["DATABASE_URL"] == development_url
    assert settings_loader.cache_info().currsize == 0
    assert settings_loader().database_url == development_url


def test_preloaded_settings_cache_is_preserved_and_isolation_fails_closed():
    development_url = "postgresql+psycopg://dev/complaints_dev_db"
    audit_url = (
        "postgresql+psycopg://audit/"
        "complaints_phase8_audit_db"
    )
    environment = {
        "DATABASE_URL": development_url,
        AUDIT_TEST_DATABASE_OPT_IN: "1",
    }
    settings_loader = _cached_settings_loader(environment, audit_url)
    original_settings = settings_loader()

    with (
        pytest.raises(RuntimeError, match="must not be loaded"),
        isolated_test_database_configuration(
            settings_loader,
            environment,
        ),
    ):
        pytest.fail("Preloaded settings must prevent isolation")

    assert environment["DATABASE_URL"] == development_url
    assert settings_loader() is original_settings
    assert settings_loader.cache_info().currsize == 1


def test_configuration_is_restored_when_original_database_url_was_absent():
    environment = {}
    settings_loader = _cached_settings_loader(
        environment,
        "postgresql+psycopg://localhost/complaints_test_db",
    )

    with isolated_test_database_configuration(
        settings_loader,
        environment,
    ):
        assert environment["DATABASE_URL"].endswith(
            "/complaints_test_db"
        )

    assert "DATABASE_URL" not in environment
    assert settings_loader.cache_info().currsize == 0


def test_configuration_is_restored_after_isolated_url_verification_fails():
    development_url = "postgresql+psycopg://dev/complaints_dev_db"
    audit_url = (
        "postgresql+psycopg://audit/"
        "complaints_phase8_audit_db"
    )
    environment = {
        "DATABASE_URL": development_url,
        AUDIT_TEST_DATABASE_OPT_IN: "1",
    }
    settings_loader = _cached_settings_loader(
        environment,
        audit_url,
        mismatch=True,
    )

    with (
        pytest.raises(RuntimeError, match="selected test database"),
        isolated_test_database_configuration(
            settings_loader,
            environment,
        ),
    ):
        pytest.fail("Isolated application URL should have failed validation")

    assert environment["DATABASE_URL"] == development_url
    assert settings_loader().database_url == development_url


def test_configuration_is_restored_when_connection_verification_fails():
    development_url = "postgresql+psycopg://dev/complaints_dev_db"
    audit_url = (
        "postgresql+psycopg://audit/"
        "complaints_phase8_audit_db"
    )
    environment = {
        "DATABASE_URL": development_url,
        AUDIT_TEST_DATABASE_OPT_IN: "1",
    }
    settings_loader = _cached_settings_loader(environment, audit_url)
    engine = _FakeEngine(_FakeConnection("unexpected_database"))

    with (
        pytest.raises(RuntimeError, match="does not match"),
        isolated_test_database_configuration(
            settings_loader,
            environment,
        ) as (_, selected_url, _),
    ):
        verify_engine_database(engine, selected_url.database)

    assert engine.disposed
    assert environment["DATABASE_URL"] == development_url
    assert settings_loader().database_url == development_url


def test_configuration_is_restored_when_test_body_raises():
    development_url = "postgresql+psycopg://dev/complaints_dev_db"
    audit_url = (
        "postgresql+psycopg://audit/"
        "complaints_phase8_audit_db"
    )
    environment = {
        "DATABASE_URL": development_url,
        AUDIT_TEST_DATABASE_OPT_IN: "1",
    }
    settings_loader = _cached_settings_loader(environment, audit_url)

    with (
        pytest.raises(ValueError, match="simulated test failure"),
        isolated_test_database_configuration(
            settings_loader,
            environment,
        ),
    ):
        raise ValueError("simulated test failure")

    assert environment["DATABASE_URL"] == development_url
    assert settings_loader().database_url == development_url


def test_configuration_is_restored_when_engine_creation_fails():
    development_url = "postgresql+psycopg://dev/complaints_dev_db"
    audit_url = (
        "postgresql+psycopg://audit/"
        "complaints_phase8_audit_db"
    )
    environment = {
        "DATABASE_URL": development_url,
        AUDIT_TEST_DATABASE_OPT_IN: "1",
    }
    settings_loader = _cached_settings_loader(environment, audit_url)

    with (
        pytest.raises(RuntimeError, match="simulated engine failure"),
        isolated_test_database_configuration(
            settings_loader,
            environment,
        ),
    ):
        raise RuntimeError("simulated engine failure")

    assert environment["DATABASE_URL"] == development_url
    assert settings_loader().database_url == development_url


class _FakeTransaction:
    def __init__(self):
        self.is_active = True
        self.rolled_back = False

    def rollback(self):
        self.rolled_back = True
        self.is_active = False


class _FakeSessionConnection:
    def __init__(self, *, fail_begin=False):
        self.fail_begin = fail_begin
        self.transaction = _FakeTransaction()
        self.closed = False

    def begin(self):
        if self.fail_begin:
            raise RuntimeError("simulated begin failure")
        return self.transaction

    def close(self):
        self.closed = True


class _FakeSessionEngine:
    def __init__(self, connection):
        self.connection = connection

    def connect(self):
        return self.connection


class _FakeSession:
    def __init__(self, *, fail_close=False):
        self.fail_close = fail_close
        self.closed = False

    def close(self):
        self.closed = True
        if self.fail_close:
            raise RuntimeError("simulated session close failure")


class _FakeSessionFactory:
    def __init__(self, *, fail_create=False, fail_close=False):
        self.fail_create = fail_create
        self.fail_close = fail_close
        self.session = None

    def __call__(self, **kwargs):
        if self.fail_create:
            raise RuntimeError("simulated session construction failure")
        self.session = _FakeSession(fail_close=self.fail_close)
        return self.session


def test_transactional_session_closes_and_rolls_back_normally():
    connection = _FakeSessionConnection()
    session_factory = _FakeSessionFactory()

    with transactional_database_session(
        _FakeSessionEngine(connection),
        session_factory,
    ) as session:
        assert session is session_factory.session

    assert session.closed
    assert connection.transaction.rolled_back
    assert connection.closed


@pytest.mark.parametrize("failure_point", ["begin", "session"])
def test_transactional_session_releases_resources_when_setup_fails(
    failure_point,
):
    connection = _FakeSessionConnection(fail_begin=failure_point == "begin")
    session_factory = _FakeSessionFactory(fail_create=failure_point == "session")

    with (
        pytest.raises(RuntimeError, match="simulated"),
        transactional_database_session(
            _FakeSessionEngine(connection),
            session_factory,
        ),
    ):
        pytest.fail("Setup failure should prevent yielding the session")

    assert connection.closed
    if failure_point == "session":
        assert connection.transaction.rolled_back


def test_transactional_session_rolls_back_and_closes_if_session_close_fails():
    connection = _FakeSessionConnection()
    session_factory = _FakeSessionFactory(fail_close=True)

    with (
        pytest.raises(RuntimeError, match="session close"),
        transactional_database_session(
            _FakeSessionEngine(connection),
            session_factory,
        ),
    ):
        pass

    assert session_factory.session.closed
    assert connection.transaction.rolled_back
    assert connection.closed


def test_connected_database_mismatch_is_rejected_without_database_access():
    engine = _FakeEngine(_FakeConnection("complaints_test_db"))

    with pytest.raises(RuntimeError, match="does not match"):
        verify_engine_database(engine, "complaints_phase8_audit_db")

    assert engine.disposed


def test_unverifiable_connected_database_fails_closed():
    engine = _FakeEngine(
        _FakeConnection(error=SQLAlchemyError("verification failed"))
    )

    with pytest.raises(RuntimeError, match="Unable to verify"):
        verify_engine_database(engine, "complaints_test_db")

    assert engine.disposed


def test_application_session_verification_succeeds_for_selected_database():
    verify_application_session_database(
        _fake_application_session_factory("complaints_phase8_audit_db"),
        "complaints_phase8_audit_db",
    )


def test_failed_application_session_verification_prevents_success():
    with pytest.raises(RuntimeError, match="does not match"):
        verify_application_session_database(
            _fake_application_session_factory("complaints_test_db"),
            "complaints_phase8_audit_db",
        )


def test_only_the_engine_reference_provided_for_disposal_is_disposed():
    selected_url = make_url(
        "postgresql+psycopg://audit/"
        "complaints_phase8_audit_db"
    )
    selected_engine = _FakeEngine(_FakeConnection(), selected_url)
    unrelated_engine = _FakeEngine(
        _FakeConnection(),
        make_url("postgresql+psycopg://dev/complaints_dev_db"),
    )

    assert dispose_verified_engine(selected_engine, selected_url)
    assert not dispose_verified_engine(unrelated_engine, selected_url)
    assert selected_engine.disposed
    assert not unrelated_engine.disposed


def test_disposal_is_a_no_op_without_a_verified_engine():
    selected_url = make_url(
        "postgresql+psycopg://audit/"
        "complaints_phase8_audit_db"
    )
    assert not dispose_verified_engine(None, selected_url)
    assert not dispose_verified_engine(
        _FakeEngine(_FakeConnection(), selected_url),
        None,
    )


def test_database_fixture_connects_to_selected_test_database(
    db_session,
    test_engine,
):
    database_name = db_session.scalar(
        text("SELECT current_database()")
    )

    assert database_name == test_engine.url.database
