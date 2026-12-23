"""Shared Pytest fixtures for isolated Phase 0 testing."""

import os
from pathlib import Path
from typing import Iterator

from fastapi.testclient import TestClient
import pytest

# The pre-existing business-logic tests exercise the API without signing in. Authentication has its own
# suite (tests/test_auth_api.py), which turns enforcement on explicitly via Settings(auth_enforced=True).
os.environ.setdefault("AUTH_ENFORCED", "false")

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    """Build isolated Settings backed by a temporary SQLite database."""
    db_file = tmp_path / "test_ledgertwin.db"
    return Settings(
        app_name="LedgerTwin-Test",
        app_env="testing",
        debug=True,
        log_level="WARNING",
        database_url=f"sqlite:///{db_file.as_posix()}",
    )


@pytest.fixture
def client(test_settings: Settings) -> Iterator[TestClient]:
    """Yield a TestClient running FastAPI lifespan against an isolated SQLite DB."""
    test_app = create_app(test_settings)
    with TestClient(test_app) as test_client:
        yield test_client
