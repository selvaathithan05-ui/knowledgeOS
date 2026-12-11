from collections.abc import Generator
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, settings
from app.core.logging import get_logger

logger = get_logger(__name__)


def build_engine_kwargs(cfg: Settings) -> dict:
    """Build SQLAlchemy engine configuration supporting standard and Supabase pooler connections."""
    connect_args: dict = {}
    if cfg.is_supabase_transaction_pooler:
        # Supavisor transaction pooling (port 6543) does not support server-side prepared statements
        connect_args["prepare_threshold"] = None

    kwargs: dict = {
        "pool_pre_ping": True,
        "pool_size": cfg.DB_POOL_SIZE,
        "max_overflow": cfg.DB_MAX_OVERFLOW,
        "pool_timeout": cfg.DB_POOL_TIMEOUT,
        "pool_recycle": cfg.DB_POOL_RECYCLE,
        "echo": cfg.DEBUG,
    }
    if connect_args:
        kwargs["connect_args"] = connect_args
    return kwargs


engine = create_engine(
    settings.sqlalchemy_database_url,
    **build_engine_kwargs(settings),
)

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a database session and closes it cleanly."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_postgres_connection() -> bool:
    """Verify PostgreSQL connectivity with a lightweight SELECT 1 query."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError as exc:
        logger.warning("PostgreSQL connectivity check failed: %s", exc.__class__.__name__)
        return False
