"""Database schema initialization helper."""

from sqlalchemy import Engine

from app.database.base import Base
from app.database.session import engine


def init_db(db_engine: Engine | None = None) -> None:
    """Register ORM models and create missing tables on the target engine."""
    # Import models so SQLAlchemy metadata is populated before create_all.
    import app.models  # noqa: F401

    target_engine = db_engine or engine
    Base.metadata.create_all(bind=target_engine)
