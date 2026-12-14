"""Tests for SQLAlchemy 2.x database setup and SQLite connectivity."""

from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.database import check_database_connection, create_db_engine, get_db, init_db


def test_sqlite_connectivity_and_foreign_keys(test_settings: Settings) -> None:
    """Verify engine connects, passes SELECT 1 probe, and enables SQLite foreign keys."""
    db_engine = create_db_engine(test_settings)
    try:
        assert check_database_connection(db_engine) is True
        with db_engine.connect() as conn:
            fk_enabled = conn.execute(text("PRAGMA foreign_keys")).scalar()
            assert fk_enabled == 1
    finally:
        db_engine.dispose()


def test_init_db_executes_cleanly(test_settings: Settings) -> None:
    """Verify init_db runs cleanly on a fresh SQLite database."""
    db_engine = create_db_engine(test_settings)
    try:
        init_db(db_engine)
        assert check_database_connection(db_engine) is True
    finally:
        db_engine.dispose()


def test_get_db_dependency_yields_working_session(
    test_settings: Settings,
    monkeypatch,
) -> None:
    """Verify get_db yields an active SQLAlchemy Session and closes it cleanly."""
    db_engine = create_db_engine(test_settings)
    testing_session_local = sessionmaker(
        bind=db_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    monkeypatch.setattr("app.database.session.SessionLocal", testing_session_local)

    gen = get_db()
    session = next(gen)
    try:
        result = session.execute(text("SELECT 1")).scalar()
        assert result == 1
    finally:
        gen.close()
        db_engine.dispose()
