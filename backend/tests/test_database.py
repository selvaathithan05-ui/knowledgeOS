from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient

from app.core.config import settings
from app.database.base import Base
from app.database.models import Document, Workspace
from app.database.session import check_postgres_connection, get_db
from app.main import app
from app.services.qdrant_service import check_qdrant_connection

client = TestClient(app)


def test_database_config():
    assert settings.sqlalchemy_database_url.startswith("postgresql+psycopg://")
    assert settings.QDRANT_URL.startswith("http")


def test_sqlalchemy_models_registered():
    tables = Base.metadata.tables
    assert "workspaces" in tables
    assert "documents" in tables
    assert "workspace_id" in Document.__table__.columns
    assert "documents" in Workspace.__mapper__.relationships


def test_get_db_session_generator():
    gen = get_db()
    db = next(gen)
    assert db is not None
    try:
        next(gen)
    except StopIteration:
        pass


def test_postgres_connection_mock_success():
    with patch("app.database.session.engine.connect") as mock_connect:
        mock_conn = MagicMock()
        mock_connect.return_value.__enter__.return_value = mock_conn
        assert check_postgres_connection() is True
        mock_conn.execute.assert_called_once()


def test_qdrant_connection_mock_success():
    with patch("app.services.qdrant_service.get_qdrant_client") as mock_get_client:
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client
        assert check_qdrant_connection() is True
        mock_client.get_collections.assert_called_once()


def test_database_health_endpoint_all_ok():
    with (
        patch("app.api.v1.endpoints.database_health.check_postgres_connection", return_value=True),
        patch("app.api.v1.endpoints.database_health.check_qdrant_connection", return_value=True),
    ):
        response = client.get("/api/v1/health/databases")
        assert response.status_code == 200
        assert response.json() == {"postgres": "ok", "qdrant": "ok"}


def test_database_health_endpoint_unavailable():
    with (
        patch("app.api.v1.endpoints.database_health.check_postgres_connection", return_value=False),
        patch("app.api.v1.endpoints.database_health.check_qdrant_connection", return_value=False),
    ):
        response = client.get("/api/v1/health/databases")
        assert response.status_code == 503
        data = response.json()
        assert data == {"postgres": "unavailable", "qdrant": "unavailable"}
