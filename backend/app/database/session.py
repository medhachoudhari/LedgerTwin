"""SQLAlchemy 2.x engine, session management, and connectivity probe."""

from collections.abc import Generator
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings


def _configure_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
    """Enable foreign-key enforcement on SQLite connections."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def normalize_database_url(database_url: str) -> str:
    """Normalize PostgreSQL URLs to use psycopg v3 while preserving SQLite URLs."""
    url = database_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def create_db_engine(settings: Settings | None = None) -> Engine:
    """Create a SQLAlchemy 2.x Engine from application settings (SQLite or PostgreSQL)."""
    cfg = settings or get_settings()
    url = normalize_database_url(cfg.database_url)
    connect_args: dict[str, Any] = {}
    engine_kwargs: dict[str, Any] = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    else:
        engine_kwargs["pool_pre_ping"] = True

    db_engine = create_engine(
        url,
        echo=cfg.database_echo,
        future=True,
        connect_args=connect_args,
        **engine_kwargs,
    )
    if url.startswith("sqlite"):
        event.listen(db_engine, "connect", _configure_sqlite_pragmas)
    return db_engine


engine = create_db_engine()
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
    class_=Session,
)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy Session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_database_connection(db_engine: Engine | None = None) -> bool:
    """Execute a lightweight SELECT 1 probe to verify database connectivity."""
    target_engine = db_engine or engine
    with target_engine.connect() as connection:
        result = connection.execute(text("SELECT 1"))
        return result.scalar() == 1
