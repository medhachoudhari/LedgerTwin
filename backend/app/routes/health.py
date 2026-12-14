"""Health check and system metadata endpoints."""

import logging

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings, get_settings
from app.database.session import check_database_connection, engine as default_engine
from app.schemas.health import CalculationPolicyResponse, HealthResponse

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Application and database health check",
)
def health_check(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> HealthResponse | JSONResponse:
    """Verify application readiness, database connectivity, and default policy configuration."""
    db_engine: Engine = getattr(request.app.state, "db_engine", default_engine)
    db_ok = False
    try:
        db_ok = check_database_connection(db_engine)
    except SQLAlchemyError as exc:
        logger.warning("Database connectivity check failed: %s", exc)
        db_ok = False

    policy = CalculationPolicyResponse.model_validate(settings.to_calculation_policy())
    payload = HealthResponse(
        status="ok" if db_ok else "degraded",
        app_name=settings.app_name,
        app_env=settings.app_env,
        version=settings.app_version,
        database_connected=db_ok,
        supported_initial_loan_type="fixed_rate_amortising_loan",
        default_calculation_policy=policy,
    )
    if not db_ok:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=payload.model_dump(mode="json"),
        )
    return payload
