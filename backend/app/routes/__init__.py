"""Versioned API route aggregation."""

from fastapi import APIRouter, Depends

from app.routes.auth import router as auth_router
from app.routes.contracts import router as contracts_router
from app.routes.deps import enforce_access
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
# Public: liveness and the authentication endpoints themselves (each guards itself).
api_router.include_router(health_router)
api_router.include_router(auth_router)

# Everything below is business data: sign-in required; writes need the analyst/admin role.
_protected = [Depends(enforce_access)]
api_router.include_router(contracts_router, dependencies=_protected)
api_router.include_router(contract_transactions_router, dependencies=_protected)
api_router.include_router(batches_router, dependencies=_protected)
api_router.include_router(contract_shadow_ledger_router, dependencies=_protected)
api_router.include_router(shadow_ledger_runs_router, dependencies=_protected)
api_router.include_router(contract_reconciliation_router, dependencies=_protected)
api_router.include_router(reconciliation_runs_router, dependencies=_protected)
