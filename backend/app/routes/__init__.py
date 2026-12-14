"""Versioned API route aggregation."""

from fastapi import APIRouter

from app.routes.contracts import router as contracts_router
from app.routes.health import router as health_router
from app.routes.reconciliation import (
    contract_reconciliation_router,
    reconciliation_runs_router,
)
from app.routes.shadow_ledger import (
    contract_shadow_ledger_router,
    shadow_ledger_runs_router,
)
from app.routes.transactions import (
    batches_router,
    contract_transactions_router,
)

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(contracts_router)
api_router.include_router(contract_transactions_router)
api_router.include_router(batches_router)
api_router.include_router(contract_shadow_ledger_router)
api_router.include_router(shadow_ledger_runs_router)
api_router.include_router(contract_reconciliation_router)
api_router.include_router(reconciliation_runs_router)
