"""Lightweight, additive schema upgrade for SQLite (the project does not use Alembic).

``Base.metadata.create_all`` creates MISSING TABLES but never alters an existing one. This helper closes that gap for
the one kind of change the project makes: new nullable columns on tables that already exist. It

* creates any missing tables (via ``create_all``),
* adds missing columns that are nullable (or have a server default) with ``ALTER TABLE ... ADD COLUMN``,
* refuses to start, with a precise message, if an existing table lacks a NOT NULL column that cannot be back-filled,
  so a stale database is never silently used.

Columns present in the database but not in the model are left alone, and nothing is ever dropped or retyped.
"""

import logging

from sqlalchemy import Engine, inspect, text

from app.core.exceptions import ConfigurationError
from app.database.base import Base

logger = logging.getLogger(__name__)


def ensure_schema(engine: Engine) -> list[str]:
    """Bring ``engine``'s database up to the current models additively. Returns the list of changes applied."""
    changes: list[str] = []
    existing = set(inspect(engine).get_table_names())
    Base.metadata.create_all(bind=engine)
    changes += [f"created table {t.name}" for t in Base.metadata.sorted_tables if t.name not in existing]

    insp = inspect(engine)
    blockers: list[str] = []
    to_add: list[tuple[str, str]] = []
    for table in Base.metadata.sorted_tables:
        if table.name not in existing:
            continue
        have = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in have:
                continue
            if col.nullable or col.server_default is not None:
                ddl_type = col.type.compile(dialect=engine.dialect)
                default = f" DEFAULT {col.server_default.arg}" if col.server_default is not None and isinstance(col.server_default.arg, str) else ""
                to_add.append((table.name, f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl_type}{default}'))
            else:
                blockers.append(f"{table.name}.{col.name}")
    if blockers:
        raise ConfigurationError(
            "The database schema is older than the application and cannot be upgraded automatically "
            f"(missing NOT NULL columns: {', '.join(blockers)}). Back up the database and recreate it or migrate it manually.",
            details={"missing_columns": blockers},
        )
    if to_add:
        with engine.begin() as conn:
            for name, ddl in to_add:
                conn.execute(text(ddl))
                changes.append(f"added column {name}: {ddl.split(' ADD COLUMN ')[1]}")
    for c in changes:
        logger.info("schema upgrade: %s", c)
    return changes


def schema_drift(engine: Engine) -> list[str]:
    """Differences between the database and the models (missing tables/columns). Empty means consistent."""
    insp = inspect(engine)
    have_tables = set(insp.get_table_names())
    problems: list[str] = []
    for table in Base.metadata.sorted_tables:
        if table.name not in have_tables:
            problems.append(f"missing table {table.name}")
            continue
        have = {c["name"] for c in insp.get_columns(table.name)}
        problems += [f"missing column {table.name}.{c.name}" for c in table.columns if c.name not in have]
    return problems
