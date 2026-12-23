import ipaddress
import os
import posixpath
import re
from collections.abc import Mapping, MutableMapping
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError

DEFAULT_TEST_DATABASE_NAME = "complaints_test_db"
AUDIT_TEST_DATABASE_NAME = "complaints_phase8_audit_db"
AUDIT_TEST_DATABASE_OPT_IN = "PHASE8_AUDIT_TEST_DATABASE"


@dataclass(frozen=True)
class DatabaseTarget:
    database: str
    destination_type: str
    host: str
    port: int


def _parse_postgres_url(value: str, setting_name: str) -> URL:
    try:
        url = make_url(value)
    except (ArgumentError, TypeError, ValueError):
        raise RuntimeError(f"{setting_name} is invalid") from None

    if url.get_backend_name() != "postgresql" or not url.database:
        raise RuntimeError(
            f"{setting_name} must target a PostgreSQL database"
        )
    return url


def _url_options(url: URL) -> dict[str, object]:
    options = {}
    for key, value in url.query.items():
        normalized_key = key.casefold()
        if normalized_key in options:
            raise RuntimeError("Ambiguous PostgreSQL URL options")
        options[normalized_key] = value
    return options


def _single_option(options: Mapping[str, object], key: str) -> str | None:
    value = options.get(key)
    if value is None:
        return None
    if isinstance(value, tuple):
        if len(value) != 1:
            raise RuntimeError(f"Ambiguous PostgreSQL {key} option")
        value = value[0]
    if not isinstance(value, str) or not value:
        raise RuntimeError(f"Invalid PostgreSQL {key} option")
    return value


def _normalize_host(host: str, *, is_hostaddr: bool = False) -> tuple[str, str]:
    if not host or "," in host or any(character.isspace() for character in host):
        raise RuntimeError("Ambiguous PostgreSQL host destination")

    if host.startswith("/"):
        if is_hostaddr:
            raise RuntimeError("PostgreSQL hostaddr must be an IP address")
        normalized_path = posixpath.normpath(host)
        return "socket", f"/{normalized_path.lstrip('/')}"

    if "\\" in host or re.match(r"^[A-Za-z]:", host):
        raise RuntimeError("Ambiguous PostgreSQL host destination")

    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if is_hostaddr:
            raise RuntimeError(
                "PostgreSQL hostaddr must be an IP address"
            ) from None

        hostname = host.casefold()
        if hostname.endswith(".."):
            raise RuntimeError("Ambiguous PostgreSQL hostname") from None
        hostname = hostname.removesuffix(".")

        if hostname == "localhost":
            return "tcp", "loopback"

        try:
            hostname = hostname.encode("idna").decode("ascii").casefold()
        except UnicodeError:
            raise RuntimeError("Ambiguous PostgreSQL hostname") from None

        labels = hostname.split(".")
        if (
            not hostname
            or any(
                not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", label)
                for label in labels
            )
            or re.fullmatch(r"[0-9.]+", hostname)
        ):
            raise RuntimeError("Ambiguous PostgreSQL hostname") from None
        return "tcp", f"dns:{hostname}"

    if isinstance(address, ipaddress.IPv6Address):
        if address.scope_id is not None:
            raise RuntimeError("Ambiguous scoped IPv6 host")
        if address.ipv4_mapped:
            address = address.ipv4_mapped
    if address.is_loopback:
        return "tcp", "loopback"
    return "tcp", f"ip:{address.compressed.casefold()}"


def effective_database_target(
    url: URL,
    environment: Mapping[str, str] | None = None,
) -> DatabaseTarget:
    environment = os.environ if environment is None else environment
    options = _url_options(url)

    if (
        "service" in options
        or environment.get("PGSERVICE")
        or environment.get("PGSERVICEFILE")
    ):
        raise RuntimeError("PostgreSQL service configuration is ambiguous")

    database_values = [
        value
        for value in (
            url.database,
            _single_option(options, "dbname"),
            _single_option(options, "database"),
        )
        if value is not None
    ]
    if not database_values or len(set(database_values)) != 1:
        raise RuntimeError("PostgreSQL database name is missing or ambiguous")
    database = database_values[0]

    query_hostaddr = _single_option(options, "hostaddr")
    environment_hostaddr = environment.get("PGHOSTADDR")
    query_host = _single_option(options, "host")
    if query_host is not None:
        raw_host = query_host
    elif url.host is not None:
        raw_host = url.host
    elif "PGHOST" in environment:
        raw_host = environment["PGHOST"]
    else:
        raw_host = None

    if query_hostaddr is not None:
        raw_hostaddr = query_hostaddr
    elif environment_hostaddr is not None:
        raw_hostaddr = environment_hostaddr
    else:
        raw_hostaddr = None

    if raw_hostaddr is not None:
        host_target = (
            _normalize_host(raw_host) if raw_host is not None else None
        )
        if host_target is not None and host_target[0] == "socket":
            raise RuntimeError(
                "Ambiguous PostgreSQL socket and hostaddr options"
            )
        destination_type, host = _normalize_host(
            raw_hostaddr,
            is_hostaddr=True,
        )
        if host_target is not None and host_target != (
            destination_type,
            host,
        ):
            raise RuntimeError(
                "Ambiguous PostgreSQL host and hostaddr options"
            )
    else:
        if raw_host is None:
            raise RuntimeError("PostgreSQL host destination is not configured")
        destination_type, host = _normalize_host(raw_host)

    query_port = _single_option(options, "port")
    if query_port is not None:
        raw_port = query_port
    else:
        try:
            url_port = url.port
        except ValueError:
            raise RuntimeError("PostgreSQL port is invalid") from None
        if url_port is not None:
            raw_port = str(url_port)
        else:
            raw_port = environment.get("PGPORT", "5432")

    try:
        port = int(raw_port)
    except (TypeError, ValueError):
        raise RuntimeError("PostgreSQL port is invalid") from None
    if not 1 <= port <= 65535:
        raise RuntimeError("PostgreSQL port is invalid")

    return DatabaseTarget(database, destination_type, host, port)


def _targets_conflict(
    test_target: DatabaseTarget,
    development_target: DatabaseTarget,
) -> bool:
    if test_target.database != development_target.database:
        return False
    if (
        test_target.destination_type != development_target.destination_type
        or test_target.host != development_target.host
    ):
        raise RuntimeError(
            "Cannot establish that test and development database "
            "destinations are different"
        )
    return test_target.port == development_target.port


def configured_test_database_url(
    settings,
    *,
    audit_database_opt_in: bool | None = None,
    development_database_urls: tuple[str | None, ...] | None = None,
    environment: Mapping[str, str] | None = None,
) -> tuple[str, URL]:
    environment = os.environ if environment is None else environment
    value = settings.test_database_url
    if not value:
        raise RuntimeError("TEST_DATABASE_URL is not configured")

    url = _parse_postgres_url(value, "TEST_DATABASE_URL")
    if audit_database_opt_in is None:
        audit_database_opt_in = (
            environment.get(AUDIT_TEST_DATABASE_OPT_IN) == "1"
        )

    allowed_database_names = {DEFAULT_TEST_DATABASE_NAME}
    if audit_database_opt_in:
        allowed_database_names.add(AUDIT_TEST_DATABASE_NAME)
    test_target = effective_database_target(url, environment)
    if test_target.database not in allowed_database_names:
        raise RuntimeError("TEST_DATABASE_URL targets an unapproved database")

    if development_database_urls is None:
        development_database_urls = (
            settings.database_url,
            settings.migration_database_url,
        )
    for development_database_url in development_database_urls:
        if not development_database_url:
            continue
        development_url = _parse_postgres_url(
            development_database_url,
            "Configured development database URL",
        )
        development_target = effective_database_target(
            development_url,
            environment,
        )
        if _targets_conflict(test_target, development_target):
            raise RuntimeError(
                "TEST_DATABASE_URL must not target a development database"
            )

    return value, url


@contextmanager
def isolated_test_database_configuration(
    settings_loader,
    environment: MutableMapping[str, str] | None = None,
):
    environment = os.environ if environment is None else environment
    had_database_url = "DATABASE_URL" in environment
    original_database_url = environment.get("DATABASE_URL")
    cache_was_populated = settings_loader.cache_info().currsize > 0
    if cache_was_populated:
        raise RuntimeError(
            "Settings must not be loaded before test database isolation"
        )

    try:
        settings = settings_loader()
        development_database_urls = (
            settings.database_url,
            settings.migration_database_url,
        )
        if original_database_url and original_database_url not in (
            settings.database_url,
            settings.migration_database_url,
        ):
            development_database_urls += (original_database_url,)

        test_database_url, test_url = configured_test_database_url(
            settings,
            development_database_urls=development_database_urls,
            environment=environment,
        )
        environment["DATABASE_URL"] = test_database_url
        settings_loader.cache_clear()

        isolated_settings = settings_loader()
        if not isolated_settings.database_url:
            raise RuntimeError("Isolated DATABASE_URL is not configured")
        isolated_url = _parse_postgres_url(
            isolated_settings.database_url,
            "Isolated DATABASE_URL",
        )
        if isolated_url != test_url:
            raise RuntimeError(
                "Application database URL is not the selected test database"
            )

        yield test_database_url, test_url, development_database_urls
    finally:
        if had_database_url:
            environment["DATABASE_URL"] = original_database_url
        else:
            environment.pop("DATABASE_URL", None)
        settings_loader.cache_clear()


@contextmanager
def transactional_database_session(engine, session_factory):
    connection = engine.connect()
    transaction = None
    session = None

    try:
        transaction = connection.begin()
        session = session_factory(
            bind=connection,
            join_transaction_mode="create_savepoint",
        )
        yield session
    finally:
        try:
            if session is not None:
                session.close()
        finally:
            try:
                if transaction is not None and transaction.is_active:
                    transaction.rollback()
            finally:
                connection.close()


def _verify_database_connection(connection, expected_database_name: str) -> None:
    try:
        database_name = connection.scalar(
            text("SELECT current_database()")
        )
    except SQLAlchemyError:
        raise RuntimeError(
            "Unable to verify the connected test database"
        ) from None

    if database_name != expected_database_name:
        raise RuntimeError(
            "Connected database does not match the configured test database"
        )


def verify_application_session_database(
    session_factory,
    expected_database_name: str,
) -> None:
    try:
        with session_factory() as session:
            _verify_database_connection(
                session.connection(),
                expected_database_name,
            )
    except SQLAlchemyError:
        raise RuntimeError(
            "Unable to verify the application test database"
        ) from None


def verify_engine_database(engine, expected_database_name: str) -> None:
    try:
        with engine.connect() as connection:
            _verify_database_connection(connection, expected_database_name)
    except SQLAlchemyError:
        engine.dispose()
        raise RuntimeError(
            "Unable to verify the connected test database"
        ) from None
    except RuntimeError:
        engine.dispose()
        raise


def dispose_verified_engine(
    engine,
    selected_url: URL | None,
) -> bool:
    if engine is None or selected_url is None or engine.url != selected_url:
        return False
    engine.dispose()
    return True
