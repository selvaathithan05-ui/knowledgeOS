from app.core.config import Settings
from app.database.base import Base
from app.database.models import Document, User, Workspace
from app.database.session import build_engine_kwargs


def test_supabase_url_normalization_and_ssl():
    cfg = Settings(
        SUPABASE_DB_URL="postgres://user:pass@aws-0-us-east-1.pooler.supabase.com:6543/postgres",
        DB_SSL_MODE="require",
    )
    assert cfg.sqlalchemy_database_url == (
        "postgresql+psycopg://user:pass@aws-0-us-east-1.pooler.supabase.com:6543/postgres?sslmode=require"
    )
    assert cfg.is_supabase_transaction_pooler is True
    kwargs = build_engine_kwargs(cfg)
    assert kwargs["connect_args"]["prepare_threshold"] is None


def test_migration_url_prefers_direct_url():
    cfg = Settings(
        SUPABASE_DB_URL="postgresql://user:pass@pooler.supabase.com:6543/postgres",
        SUPABASE_DIRECT_URL="postgresql://user:pass@pooler.supabase.com:5432/postgres",
        DB_SSL_MODE="require",
    )
    assert ":6543/" in cfg.sqlalchemy_database_url
    assert ":5432/" in cfg.migration_database_url
    assert "sslmode=require" in cfg.migration_database_url


def test_production_config_accepts_supabase_db_url(monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "strong-prod-jwt-secret")
    cfg = Settings(
        ENVIRONMENT="production",
        SUPABASE_DB_URL="postgresql://user:strongpw@pooler.supabase.com:6543/postgres",
        AUTH_COOKIE_SECURE=True,
        CORS_ORIGINS=["https://app.knowledgeos.example"],
    )
    cfg.validate_production_config()


def test_models_include_supabase_phase2_columns():
    assert "users" in Base.metadata.tables
    assert "workspaces" in Base.metadata.tables
    assert "documents" in Base.metadata.tables
    assert User.__table__.columns["hashed_password"].nullable is True
    assert "storage_bucket" in Document.__table__.columns
    assert "storage_path" in Document.__table__.columns
    assert "owner_id" in Workspace.__table__.columns
