"""Versioned API route aggregation."""

from fastapi import APIRouter, Depends

from app.routes.auth import router as auth_router
from app.routes.borrower import router as borrower_router
from app.routes.contracts import router as contracts_router
from app.routes.deps import enforce_access, enforce_signed_in
from app.routes.documents import contract_documents_router, documents_router
from app.routes.floating_reconciliation import router as floating_reconciliation_router
from app.routes.floating_report import router as floating_report_router
from app.routes.floating import benchmarks_router, floating_ledger_router
from app.routes.health import router as health_router
from app.routes.rate_terms import router as rate_terms_router
from app.routes.reports import router as reports_router
from app.routes.rules import colending_router, fault_debug_router, rules_router
from app.routes.webhooks import router as webhooks_router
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
_signed_in = [Depends(enforce_signed_in)]
api_router.include_router(borrower_router, dependencies=_signed_in)
api_router.include_router(contracts_router, dependencies=_protected)
api_router.include_router(contract_transactions_router, dependencies=_protected)
api_router.include_router(batches_router, dependencies=_protected)
api_router.include_router(contract_shadow_ledger_router, dependencies=_protected)
api_router.include_router(shadow_ledger_runs_router, dependencies=_protected)
api_router.include_router(contract_reconciliation_router, dependencies=_protected)
api_router.include_router(reconciliation_runs_router, dependencies=_protected)
api_router.include_router(benchmarks_router, dependencies=_protected)
api_router.include_router(floating_ledger_router, dependencies=_protected)
api_router.include_router(rate_terms_router, dependencies=_protected)
api_router.include_router(reports_router, dependencies=_protected)
api_router.include_router(rules_router, dependencies=_protected)
api_router.include_router(colending_router, dependencies=_protected)
api_router.include_router(fault_debug_router, dependencies=_protected)
api_router.include_router(webhooks_router, dependencies=_protected)
api_router.include_router(floating_report_router, dependencies=_protected)
api_router.include_router(contract_documents_router, dependencies=_protected)
api_router.include_router(documents_router, dependencies=_protected)
api_router.include_router(floating_reconciliation_router, dependencies=_protected)
