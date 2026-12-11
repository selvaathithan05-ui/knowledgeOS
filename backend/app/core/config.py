import os
from functools import lru_cache
import secrets
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central application configuration loaded from environment variables."""

    APP_NAME: str = "KnowledgeOS API"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"
    API_V1_PREFIX: str = "/api/v1"
    CORS_ORIGINS: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # PostgreSQL / Supabase PostgreSQL
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "knowledgeos"
    POSTGRES_PASSWORD: str = "knowledgeos_dev"
    POSTGRES_DB: str = "knowledgeos"
    DATABASE_URL: str | None = None
    SUPABASE_URL: str | None = None
    SUPABASE_DB_URL: str | None = None
    SUPABASE_DIRECT_URL: str | None = None
    DB_SSL_MODE: str | None = None
    DB_POOLER_TRANSACTION_MODE: bool = False
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_TIMEOUT: int = 30
    DB_POOL_RECYCLE: int = 1800

    # Qdrant
    QDRANT_URL: str = "http://localhost:6333"
    QDRANT_API_KEY: str | None = None
    QDRANT_TIMEOUT: float = 5.0
    QDRANT_COLLECTION_NAME: str = "knowledgeos_chunks"

    # Embedding Provider
    EMBEDDING_PROVIDER: str = "gemini"  # "gemini" or "openai"
    EMBEDDING_MODEL: str = "gemini-embedding-001"
    EMBEDDING_DIMENSION: int = 1536
    EMBEDDING_BATCH_SIZE: int = 32
    EMBEDDING_MAX_RETRIES: int = 3
    EMBEDDING_TIMEOUT: float = 30.0
    OPENAI_API_KEY: str | None = None
    GOOGLE_API_KEY: str | None = None

    # Semantic Search
    SEARCH_DEFAULT_TOP_K: int = 5
    SEARCH_MAX_TOP_K: int = 20
    SEARCH_DEFAULT_SCORE_THRESHOLD: float = 0.0

    # LLM & RAG Generation
    LLM_PROVIDER: str = "gemini"  # "gemini" or "openai"
    LLM_MODEL: str = "gemini-3.5-flash-lite"
    LLM_TEMPERATURE: float = 0.1
    LLM_MAX_OUTPUT_TOKENS: int = 1024
    LLM_TIMEOUT: float = 45.0
    LLM_MAX_RETRIES: int = 3
    RAG_MAX_CONTEXT_CHARS: int = 8000
    RAG_MIN_RELEVANCE_SCORE: float = 0.25
    RAG_CONVERSATION_HISTORY_LIMIT: int = 6

    # Authentication & Security
    AUTH_PROVIDER: str = "supabase"  # "supabase" or "local"
    SUPABASE_ANON_KEY: str | None = None
    SUPABASE_SERVICE_ROLE_KEY: str | None = None
    SUPABASE_JWT_SECRET: str | None = None
    SUPABASE_JWKS_URL: str | None = None
    JWT_SECRET_KEY: str = Field(default_factory=lambda: secrets.token_urlsafe(32))
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    AUTH_COOKIE_NAME: str = "knowledgeos_access_token"
    AUTH_COOKIE_SECURE: bool = False
    AUTH_COOKIE_SAMESITE: str = "lax"

    # Rate Limiting
    RATE_LIMIT_AUTH_PER_MINUTE: int = 20
    RATE_LIMIT_AI_PER_MINUTE: int = 30

    def validate_production_config(self) -> None:
        """Fail fast if required production security settings are missing or unsafe."""
        if self.ENVIRONMENT.lower() != "production":
            return
        errors: list[str] = []
        if not os.getenv("JWT_SECRET_KEY"):
            errors.append("JWT_SECRET_KEY must be explicitly set via environment variable in production.")
        using_external_db = bool(self.DATABASE_URL or self.SUPABASE_DB_URL)
        if not using_external_db and self.POSTGRES_PASSWORD in {"knowledgeos_dev", "change_me_in_local_env", ""}:
            errors.append("POSTGRES_PASSWORD must not use default placeholder values in production.")
        if not self.AUTH_COOKIE_SECURE:
            errors.append("AUTH_COOKIE_SECURE must be true in production (HTTPS).")
        if "*" in self.CORS_ORIGINS:
            errors.append("CORS_ORIGINS must not contain wildcard '*' in production.")
        if errors:
            raise ValueError("Invalid production configuration: " + " ".join(errors))

    # Document Storage & Ingestion
    STORAGE_PROVIDER: str = "local"  # "local" or "supabase"
    STORAGE_DIR: str = "./storage"
    SUPABASE_STORAGE_BUCKET: str = "knowledgeos-documents"
    SUPABASE_STORAGE_TIMEOUT: float = 30.0
    MAX_UPLOAD_SIZE_BYTES: int = 10 * 1024 * 1024  # 10 MB
    CHUNK_SIZE: int = 1000
    CHUNK_OVERLAP: int = 200

    def _normalize_postgres_url(self, raw_url: str) -> str:
        url = raw_url.strip()
        if url.startswith("postgres://"):
            url = "postgresql+psycopg://" + url[len("postgres://") :]
        elif url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://") :]

        if self.DB_SSL_MODE and "sslmode=" not in url:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}sslmode={self.DB_SSL_MODE}"
        return url

    @property
    def sqlalchemy_database_url(self) -> str:
        if self.DATABASE_URL:
            return self._normalize_postgres_url(self.DATABASE_URL)
        if self.SUPABASE_DB_URL:
            return self._normalize_postgres_url(self.SUPABASE_DB_URL)
        base_url = (
            f"postgresql+psycopg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )
        return self._normalize_postgres_url(base_url)

    @property
    def migration_database_url(self) -> str:
        """Use direct/session DB URL for Alembic migrations when provided."""
        if self.SUPABASE_DIRECT_URL:
            return self._normalize_postgres_url(self.SUPABASE_DIRECT_URL)
        return self.sqlalchemy_database_url

    @property
    def is_supabase_transaction_pooler(self) -> bool:
        """Detect Supavisor/PgBouncer transaction-pooling mode (port 6543)."""
        return self.DB_POOLER_TRANSACTION_MODE or ":6543" in self.sqlalchemy_database_url

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
