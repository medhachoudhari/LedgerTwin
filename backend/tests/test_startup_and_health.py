"""Tests for FastAPI application startup and health endpoints."""

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.main import create_app


def test_app_startup_initializes_state(test_settings: Settings) -> None:
    """Verify create_app attaches settings and database engine and runs lifespan."""
    app = create_app(test_settings)
    try:
        assert app.state.settings.app_name == "LedgerTwin-Test"
        assert app.state.db_engine is not None
        with TestClient(app) as test_client:
            response = test_client.get("/health")
            assert response.status_code == 200
    finally:
        app.state.db_engine.dispose()


def test_root_health_endpoint(client: TestClient) -> None:
    """Verify GET /health reports ok status, DB connectivity, and explicit policy."""
    response = client.get("/health")
    assert response.status_code == 200

    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["app_name"] == "LedgerTwin-Test"
    assert payload["app_env"] == "testing"
    assert payload["database_connected"] is True
    assert payload["supported_initial_loan_type"] == "fixed_rate_amortising_loan"

    policy = payload["default_calculation_policy"]
    assert policy["currency"] == "INR"
    assert policy["day_count_convention"] == "ACT_365"
    assert policy["rounding_mode"] == "ROUND_HALF_UP"
    assert policy["monetary_precision"] == 2
    assert policy["payment_allocation_order"] == "FEES_INTEREST_PRINCIPAL"
    assert policy["amount_tolerance"] == "0.01"


def test_versioned_health_endpoint(client: TestClient) -> None:
    """Verify GET /api/v1/health returns the same healthy contract."""
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["database_connected"] is True


def test_health_endpoint_reports_degraded_when_db_unavailable(
    client: TestClient,
    monkeypatch,
) -> None:
    """Verify /health returns HTTP 503 with status='degraded' if DB probe fails."""

    def _raise_db_error(_engine=None) -> bool:
        raise SQLAlchemyError("simulated database outage")

    monkeypatch.setattr("app.routes.health.check_database_connection", _raise_db_error)
    response = client.get("/health")
    assert response.status_code == 503
    payload = response.json()
    assert payload["status"] == "degraded"
    assert payload["database_connected"] is False
