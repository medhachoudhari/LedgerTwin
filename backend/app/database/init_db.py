"""Database schema initialization helper."""

from sqlalchemy import Engine

from app.database.session import engine


def init_db(db_engine: Engine | None = None) -> None:
    """Register ORM models and create missing tables on the target engine."""
    # Import models so SQLAlchemy metadata is populated before create_all.
    import app.models  # noqa: F401

    from app.database.schema import ensure_schema

    target_engine = db_engine or engine
    ensure_schema(target_engine)
