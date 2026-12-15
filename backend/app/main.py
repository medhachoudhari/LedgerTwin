"""FastAPI application entrypoint for LedgerTwin."""

from collections.abc import AsyncIterator, Generator
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.exceptions import (
    AuthError,
    ContractAlreadyExistsError,
    ContractValidationError,
    LedgerTwinError,
    ReconciliationError,
    ResourceNotFoundError,
    TransactionIngestionError,
    UnsupportedConventionError,
)
from app.core.logging import configure_logging
from app.database.init_db import init_db
from app.database.session import check_database_connection, create_db_engine, get_db
from app.routes import api_router
from app.routes.health import router as health_router

logger = logging.getLogger(__name__)


def _error_response(status_code: int, exc: LedgerTwinError) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error_code": exc.error_code,
            "message": exc.message,
            "details": exc.details,
        },
    )


def _register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ContractValidationError)
    async def handle_contract_validation(
        _request: Request, exc: ContractValidationError
    ) -> JSONResponse:
        return _error_response(status.HTTP_422_UNPROCESSABLE_CONTENT, exc)

    @app.exception_handler(UnsupportedConventionError)
    async def handle_unsupported_convention(
        _request: Request, exc: UnsupportedConventionError
    ) -> JSONResponse:
        return _error_response(status.HTTP_422_UNPROCESSABLE_CONTENT, exc)

    @app.exception_handler(ContractAlreadyExistsError)
    async def handle_duplicate_contract(
        _request: Request, exc: ContractAlreadyExistsError
    ) -> JSONResponse:
        return _error_response(status.HTTP_409_CONFLICT, exc)

    @app.exception_handler(ResourceNotFoundError)
    async def handle_not_found(
        _request: Request, exc: ResourceNotFoundError
    ) -> JSONResponse:
        return _error_response(status.HTTP_404_NOT_FOUND, exc)

    @app.exception_handler(TransactionIngestionError)
    async def handle_transaction_ingestion(
        _request: Request, exc: TransactionIngestionError
    ) -> JSONResponse:
        status_code = (
            status.HTTP_413_CONTENT_TOO_LARGE
            if exc.error_code == "CSV_FILE_TOO_LARGE"
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        return _error_response(status_code, exc)

    @app.exception_handler(AuthError)
    async def handle_auth_error(_request: Request, exc: AuthError) -> JSONResponse:
        return _error_response(exc.status_code, exc)

    @app.exception_handler(ReconciliationError)
    async def handle_reconciliation_error(
        _request: Request, exc: ReconciliationError
    ) -> JSONResponse:
        return _error_response(status.HTTP_422_UNPROCESSABLE_CONTENT, exc)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize logging, schema metadata, and verify database connectivity on startup."""
    settings: Settings = getattr(app.state, "settings", get_settings())
    db_engine: Engine = app.state.db_engine
    configure_logging(settings.log_level)
    logger.info("Starting %s (%s)", settings.app_name, settings.app_version)
    init_db(db_engine)
    db_ready = check_database_connection(db_engine)
    logger.info("Database connectivity check on startup: %s", db_ready)
    yield
    logger.info("Shutting down %s", settings.app_name)
    db_engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Application factory constructing a configured FastAPI instance."""
    cfg = settings or get_settings()
    db_engine = create_db_engine(cfg)
    session_factory = sessionmaker(
        bind=db_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        class_=Session,
    )

    def _get_app_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        debug=cfg.debug,
        description=(
            "Independent Loan-Ledger Reconstruction and Explainable Reconciliation System "
            "(verification prototype)."
        ),
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.db_engine = db_engine
    app.state.session_factory = session_factory
    app.dependency_overrides[get_settings] = lambda: cfg
    app.dependency_overrides[get_db] = _get_app_db

    _register_exception_handlers(app)

    # Expose root /health as well as versioned /api/v1/health and domain routes
    app.include_router(health_router)
    app.include_router(api_router, prefix=cfg.api_v1_prefix)
    return app


app = create_app()
