from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.api.routes import health
from app.main import app


def test_liveness_returns_success_without_connecting_to_database(monkeypatch):
    database_engine = SimpleNamespace(
        connect=Mock(side_effect=AssertionError("database must not be queried"))
    )
    monkeypatch.setattr(health, "engine", database_engine)

    response = TestClient(app).get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}
    database_engine.connect.assert_not_called()


def test_readiness_returns_success_when_database_query_succeeds(monkeypatch):
    connection = Mock()
    connection_context = Mock()
    connection_context.__enter__ = Mock(return_value=connection)
    connection_context.__exit__ = Mock(return_value=False)
    database_engine = SimpleNamespace(connect=Mock(return_value=connection_context))
    monkeypatch.setattr(health, "engine", database_engine)

    response = TestClient(app).get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
    connection.execute.assert_called_once()


def test_readiness_hides_database_error_details(monkeypatch):
    connection_context = Mock()
    connection_context.__enter__ = Mock(
        side_effect=SQLAlchemyError("sensitive connection information")
    )
    connection_context.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(
        health,
        "engine",
        SimpleNamespace(connect=Mock(return_value=connection_context)),
    )

    response = TestClient(app).get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
    assert "sensitive connection information" not in response.text
