"""REST API endpoints for Catala Rules Workbench, ActuVerify Z3, Co-Lending, and Causal Fault Debugger."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.auth import UserRecord
from app.routes.deps import get_optional_user
from app.schemas.rules import (
    CoLendingReconcileRequest,
    CoLendingReconcileResponse,
    FaultDebugRequest,
    FaultDebugResponse,
    RuleClauseCreateRequest,
    RulePackApproveRequest,
    RulePackCreateRequest,
    RulePackResponse,
    RuleVerifyResponse,
)
from app.services.rules.colending import CoLendingStateMachineService
from app.services.rules.fault_debugger import CounterfactualFaultDebuggerService
from app.services.rules.workbench import RuleWorkbenchService

rules_router = APIRouter(prefix="/rules", tags=["Catala Rules & ActuVerify"])
colending_router = APIRouter(prefix="/colending", tags=["Co-Lending Quad-Twin"])
fault_debug_router = APIRouter(prefix="/reconcile", tags=["Counterfactual Fault Debugger"])


@rules_router.post(
    "/packs",
    response_model=RulePackResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a versioned prose-locked rule pack (DRAFT)",
)
def create_rule_pack(
    payload: RulePackCreateRequest,
    db: Session = Depends(get_db),
    user: UserRecord | None = Depends(get_optional_user),
) -> RulePackResponse:
    actor = user.email if user else "system"
    return RuleWorkbenchService(db).create_pack(payload, actor_id=actor)


@rules_router.post(
    "/packs/{pack_id}/clauses",
    response_model=RulePackResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Attach a prose-locked clause and executable rule AST to a rule pack",
)
def add_rule_clause(
    pack_id: str,
    payload: RuleClauseCreateRequest,
    db: Session = Depends(get_db),
    user: UserRecord | None = Depends(get_optional_user),
) -> RulePackResponse:
    actor = user.email if user else "system"
    return RuleWorkbenchService(db).add_clause(pack_id, payload, actor_id=actor)


@rules_router.post(
    "/packs/{pack_id}/verify",
    response_model=RuleVerifyResponse,
    summary="Run compile-time Z3 (QF_LRA) gap, conflict, and regulatory invariant checks",
)
def verify_rule_pack(
    pack_id: str,
    db: Session = Depends(get_db),
    user: UserRecord | None = Depends(get_optional_user),
) -> RuleVerifyResponse:
    actor = user.email if user else "system"
    return RuleWorkbenchService(db).verify_pack(pack_id, actor_id=actor)


@rules_router.post(
    "/packs/{pack_id}/approve",
    response_model=RulePackResponse,
    summary="Human sign-off transitioning REVIEW_REQUIRED -> APPROVED (logged in audit_edit_logs)",
)
def approve_rule_pack(
    pack_id: str,
    payload: RulePackApproveRequest,
    db: Session = Depends(get_db),
    user: UserRecord | None = Depends(get_optional_user),
) -> RulePackResponse:
    actor = user.email if user else payload.reviewer_id
    return RuleWorkbenchService(db).approve_pack(pack_id, payload, actor_id=actor)


@colending_router.post(
    "/reconcile",
    response_model=CoLendingReconcileResponse,
    summary="Compute Quad-Twin Co-Lending split (Borrower, NBFC, Partner Bank, Ind AS 109)",
)
def reconcile_colending(
    payload: CoLendingReconcileRequest,
    db: Session = Depends(get_db),
    user: UserRecord | None = Depends(get_optional_user),
) -> CoLendingReconcileResponse:
    actor = user.email if user else "system"
    return CoLendingStateMachineService(db).reconcile(payload, actor_id=actor)


@fault_debug_router.post(
    "/{loan_id}/fault-debug",
    response_model=FaultDebugResponse,
    summary="Rank counterfactual 7-fault hypotheses explaining observed statement variance down to ₹0.01",
)
def debug_loan_faults(
    loan_id: str,
    payload: FaultDebugRequest = FaultDebugRequest(),
    db: Session = Depends(get_db),
) -> FaultDebugResponse:
    return CounterfactualFaultDebuggerService(db).debug_loan(loan_id, payload)
