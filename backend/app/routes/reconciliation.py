"""REST API endpoints for Phase 4 reconciliation runs, discrepancies, and audit reports."""

import json

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.core.exceptions import ReconciliationError
from app.database.session import get_db
from app.models.reconciliation import (
    AuditLogRecord,
    ReconciliationBalancePointRecord,
    ReconciliationExceptionRecord,
    ReconciliationRunRecord,
    TransactionMatchRecord,
)
from app.schemas.reconciliation import (
    AuditLogEntryResponse,
    AuditSummaryBalancesResponse,
    BalanceTimelineResponse,
    ExplainableAuditReportResponse,
    ReconcileRequest,
    ReconciliationBalancePointResponse,
    ReconciliationExceptionListResponse,
    ReconciliationExceptionResponse,
    ReconciliationRunDetailResponse,
    ReconciliationRunListResponse,
    ReconciliationRunSummaryResponse,
    ReviewerDecisionCreateRequest,
    ReviewerDecisionListResponse,
    ReviewerDecisionResponse,
    TransactionMatchListResponse,
    TransactionMatchResponse,
    UnmatchedItemsResponse,
)
from app.services.audit import AuditReportService, AuditStage, ReviewerDecision
from app.services.contract.repository import ContractRepository
from app.services.discrepancy.domain import (
    ExceptionConfidence,
    ExceptionSeverity,
    ExceptionType,
)
from app.services.matching.domain import MatchConfidence, MatchStatus
from app.services.reconciliation import (
    BalancePointSource,
    ReconciliationPolicyConfig,
    ReconciliationRepository,
    ReconciliationService,
    ReconciliationStatus,
)
from app.services.reconciliation.policy import (
    AmbiguousReversalPolicy,
    DisbursementReconciliationMode,
    ExcessPaymentHandling,
    PrincipalAdjustmentMode,
    ProcessingFeeTreatment,
)
from app.services.shadow_ledger.repository import ShadowLedgerRepository
from app.services.transactions.repository import TransactionRepository

contract_reconciliation_router = APIRouter(
    prefix="/contracts", tags=["Reconciliation & Audit"]
)
reconciliation_runs_router = APIRouter(
    prefix="/reconciliation", tags=["Reconciliation & Audit"]
)


def _to_match_response(record: TransactionMatchRecord) -> TransactionMatchResponse:
    return TransactionMatchResponse(
        match_id=record.match_id,
        shadow_event_uid=(
            record.shadow_event.event_id if record.shadow_event else None
        ),
        posted_transaction_uid=(
            record.posted_transaction.transaction_id
            if record.posted_transaction
            else None
        ),
        match_status=MatchStatus(record.match_status),
        confidence_level=MatchConfidence(record.confidence_level),
        matched_amount=record.matched_amount,
        difference_amount=record.difference_amount,
        difference_days=record.difference_days,
        allocated_principal=record.allocated_principal,
        allocated_interest=record.allocated_interest,
        allocated_fees=record.allocated_fees,
        notes=record.notes,
    )


def _to_exception_response(
    record: ReconciliationExceptionRecord,
) -> ReconciliationExceptionResponse:
    evidence = json.loads(record.evidence_json or "{}")
    raw_conf = evidence.get("confidence_level")
    confidence = ExceptionConfidence(raw_conf) if raw_conf is not None else None
    return ReconciliationExceptionResponse(
        exception_id=record.exception_id,
        exception_type=ExceptionType(record.exception_type),
        severity=ExceptionSeverity(record.severity),
        confidence_level=confidence,
        shadow_event_uid=(
            record.shadow_event.event_id if record.shadow_event else None
        ),
        posted_transaction_uid=(
            record.posted_transaction.transaction_id
            if record.posted_transaction
            else None
        ),
        expected_amount=record.expected_amount,
        actual_amount=record.actual_amount,
        difference_amount=record.difference_amount,
        expected_date=record.expected_date,
        actual_date=record.actual_date,
        difference_days=record.difference_days,
        explanation=record.explanation,
        evidence=evidence,
    )


def _to_balance_point_response(
    record: ReconciliationBalancePointRecord,
) -> ReconciliationBalancePointResponse:
    return ReconciliationBalancePointResponse(
        sequence_number=record.sequence_number,
        event_date=record.event_date,
        source_kind=BalancePointSource(record.source_kind),
        source_reference=record.source_reference,
        expected_principal_balance=record.expected_principal_balance,
        reconstructed_principal_balance=record.reconstructed_principal_balance,
        interest_due=record.interest_due,
        fee_due=record.fee_due,
        unapplied_credit=record.unapplied_credit,
        advance_instalment_reserve=record.advance_instalment_reserve,
        unreconciled_reversal_debit=record.unreconciled_reversal_debit,
        unreconciled_refund_debit=record.unreconciled_refund_debit,
    )


def _to_audit_log_response(record: AuditLogRecord) -> AuditLogEntryResponse:
    return AuditLogEntryResponse(
        audit_id=record.audit_id,
        stage=AuditStage(record.stage),
        message=record.message,
        details=json.loads(record.details_json or "{}"),
        created_at=record.created_at,
    )


def _to_run_summary_response(
    record: ReconciliationRunRecord,
) -> ReconciliationRunSummaryResponse:
    return ReconciliationRunSummaryResponse(
        run_id=record.run_id,
        contract_id=record.contract_id,
        shadow_ledger_run_id=record.shadow_ledger_run.run_id,
        calculation_policy_id=record.calculation_policy_id,
        policy_version=record.policy_version,
        ingestion_batch_id=record.ingestion_batch_id,
        as_of_date=record.as_of_date,
        disbursement_mode=DisbursementReconciliationMode(record.disbursement_mode),
        processing_fee_treatment=ProcessingFeeTreatment(
            record.processing_fee_treatment
        ),
        excess_payment_handling=ExcessPaymentHandling(record.excess_payment_handling),
        ambiguous_reversal_policy=AmbiguousReversalPolicy(
            record.ambiguous_reversal_policy
        ),
        principal_adjustment_mode=PrincipalAdjustmentMode(
            record.principal_adjustment_mode
        ),
        status=ReconciliationStatus(record.status),
        total_expected_events=record.total_expected_events,
        total_posted_transactions=record.total_posted_transactions,
        matched_count=record.matched_count,
        unmatched_expected_count=record.unmatched_expected_count,
        unmatched_posted_count=record.unmatched_posted_count,
        exception_count=record.exception_count,
        expected_closing_balance=record.expected_closing_balance,
        reconstructed_closing_balance=record.reconstructed_closing_balance,
        balance_difference=record.balance_difference,
        policy_snapshot=json.loads(record.policy_snapshot_json or "{}"),
        is_latest=record.is_latest,
        started_at=record.started_at,
        completed_at=record.completed_at,
    )


def _to_run_detail_response(
    record: ReconciliationRunRecord,
) -> ReconciliationRunDetailResponse:
    summary = _to_run_summary_response(record)
    return ReconciliationRunDetailResponse(
        **summary.model_dump(),
        matches=[_to_match_response(m) for m in record.matches],
        exceptions=[_to_exception_response(exc) for exc in record.exceptions],
        balance_points=[_to_balance_point_response(bp) for bp in record.balance_points],
        audit_logs=[_to_audit_log_response(log) for log in record.audit_logs],
    )


def _to_reviewer_decision_response(
    decision: ReviewerDecision,
) -> ReviewerDecisionResponse:
    return ReviewerDecisionResponse(
        decision_id=decision.decision_id,
        reconciliation_run_id=decision.reconciliation_run_id,
        reviewer_id=decision.reviewer_id,
        decision_status=decision.decision_status,
        rationale=decision.rationale,
        exception_id=decision.exception_id,
        evidence_notes=decision.evidence_notes,
        created_at=decision.created_at,
    )


@contract_reconciliation_router.post(
    "/{contract_id}/reconcile",
    response_model=ReconciliationRunDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Execute and persist an independent reconciliation run for a contract",
)
def run_reconciliation(
    contract_id: str,
    payload: ReconcileRequest,
    db: Session = Depends(get_db),
) -> ReconciliationRunDetailResponse:
    """Reconcile imported lender transactions against an independent Shadow Ledger."""
    contract_repo = ContractRepository(db)
    contract_record = contract_repo.get_record_by_contract_id(contract_id)
    domain_contract = contract_repo.to_domain(contract_record)

    shadow_repo = ShadowLedgerRepository(db)
    if payload.shadow_ledger_run_id is not None:
        shadow_record = shadow_repo.get_run_by_id(payload.shadow_ledger_run_id)
        if shadow_record.loan_contract_id != contract_record.id:
            raise ReconciliationError(
                f"Shadow Ledger run '{payload.shadow_ledger_run_id}' does not belong to contract '{contract_id}'.",
                error_code="CROSS_CONTRACT_MISMATCH",
                details={
                    "contract_id": contract_id,
                    "shadow_ledger_run_id": payload.shadow_ledger_run_id,
                    "shadow_contract_id": shadow_record.contract_id,
                },
            )
    else:
        shadow_record = shadow_repo.get_latest_run_for_contract(contract_id)

    tx_repo = TransactionRepository(db)
    if payload.ingestion_batch_id is not None:
        batch_record = tx_repo.get_batch_by_id(payload.ingestion_batch_id)
        if batch_record.loan_contract_id != contract_record.id:
            raise ReconciliationError(
                f"Ingestion batch '{payload.ingestion_batch_id}' does not belong to contract '{contract_id}'.",
                error_code="CROSS_CONTRACT_MISMATCH",
                details={
                    "contract_id": contract_id,
                    "ingestion_batch_id": payload.ingestion_batch_id,
                    "batch_contract_id": batch_record.contract.contract_id,
                },
            )

    tx_records = tx_repo.list_transactions(
        contract_id,
        batch_id=payload.ingestion_batch_id,
    )
    posted_txs = [tx_repo.to_domain(rec) for rec in tx_records]

    calc_policy = contract_record.calculation_policy
    policy_config = ReconciliationPolicyConfig(
        currency=calc_policy.currency,
        day_count_convention=DayCountConvention(calc_policy.day_count_convention),
        rounding_mode=RoundingMode(calc_policy.rounding_mode),
        monetary_precision=calc_policy.monetary_precision,
        payment_allocation_order=PaymentAllocationOrder(
            calc_policy.payment_allocation_order
        ),
        grace_period_days=(
            payload.grace_period_days
            if payload.grace_period_days is not None
            else calc_policy.grace_period_days
        ),
        amount_tolerance=(
            payload.amount_tolerance
            if payload.amount_tolerance is not None
            else calc_policy.amount_tolerance
        ),
        date_tolerance_days=(
            payload.date_tolerance_days
            if payload.date_tolerance_days is not None
            else calc_policy.date_tolerance_days
        ),
        disbursement_mode=payload.disbursement_mode,
        processing_fee_treatment=payload.processing_fee_treatment,
        excess_payment_handling=payload.excess_payment_handling,
        ambiguous_reversal_policy=payload.ambiguous_reversal_policy,
        principal_adjustment_mode=payload.principal_adjustment_mode,
        policy_version=calc_policy.policy_version,
    )

    domain_shadow = shadow_repo.to_domain(shadow_record)
    recon_result = ReconciliationService().run_reconciliation(
        contract=domain_contract,
        shadow_run=domain_shadow,
        transactions=posted_txs,
        policy=policy_config,
        as_of_date=payload.as_of_date,
        ingestion_batch_id=payload.ingestion_batch_id,
    )

    recon_repo = ReconciliationRepository(db)
    saved_record = recon_repo.save_run(
        contract_record,
        shadow_record,
        recon_result,
        audit_entries=recon_result.audit_logs,
    )
    return _to_run_detail_response(saved_record)


@contract_reconciliation_router.get(
    "/{contract_id}/reconciliation",
    response_model=ReconciliationRunDetailResponse,
    summary="Retrieve the latest reconciliation run for a contract",
)
def get_latest_reconciliation(
    contract_id: str,
    db: Session = Depends(get_db),
) -> ReconciliationRunDetailResponse:
    """Return the latest persisted reconciliation run and full evidence for a contract."""
    record = ReconciliationRepository(db).get_latest_run_for_contract(contract_id)
    return _to_run_detail_response(record)


@contract_reconciliation_router.get(
    "/{contract_id}/reconciliation/runs",
    response_model=ReconciliationRunListResponse,
    summary="List all historical reconciliation runs for a contract",
)
def list_reconciliation_runs(
    contract_id: str,
    db: Session = Depends(get_db),
) -> ReconciliationRunListResponse:
    """List all historical and latest reconciliation runs newest-first."""
    records = ReconciliationRepository(db).list_runs_for_contract(contract_id)
    return ReconciliationRunListResponse(
        contract_id=contract_id,
        total_runs=len(records),
        runs=[_to_run_summary_response(rec) for rec in records],
    )


@reconciliation_runs_router.get(
    "/runs/{run_id}",
    response_model=ReconciliationRunDetailResponse,
    summary="Retrieve a specific historical or latest reconciliation run by run_id",
)
def get_reconciliation_run(
    run_id: str,
    db: Session = Depends(get_db),
) -> ReconciliationRunDetailResponse:
    """Fetch complete details for a single persisted reconciliation run."""
    record = ReconciliationRepository(db).get_run_by_id(run_id)
    return _to_run_detail_response(record)


@reconciliation_runs_router.get(
    "/runs/{run_id}/matches",
    response_model=TransactionMatchListResponse,
    summary="List deterministic transaction matches for a reconciliation run",
)
def list_reconciliation_matches(
    run_id: str,
    match_status: MatchStatus | None = Query(default=None),
    confidence_level: MatchConfidence | None = Query(default=None),
    db: Session = Depends(get_db),
) -> TransactionMatchListResponse:
    """Return persisted TransactionMatch items with optional status/confidence filters."""
    repo = ReconciliationRepository(db)
    run_record = repo.get_run_by_id(run_id)
    matches = repo.list_matches_for_run(
        run_id,
        match_status=match_status,
        confidence_level=confidence_level,
    )
    return TransactionMatchListResponse(
        run_id=run_record.run_id,
        contract_id=run_record.contract_id,
        total_matches=len(matches),
        matches=[_to_match_response(m) for m in matches],
    )


@reconciliation_runs_router.get(
    "/runs/{run_id}/unmatched",
    response_model=UnmatchedItemsResponse,
    summary="List unmatched expected events and unmatched posted transactions",
)
def list_unmatched_items(
    run_id: str,
    db: Session = Depends(get_db),
) -> UnmatchedItemsResponse:
    """Return UNMATCHED_EXPECTED and UNMATCHED_POSTED matches for investigation."""
    repo = ReconciliationRepository(db)
    run_record = repo.get_run_by_id(run_id)
    items = repo.list_unmatched_for_run(run_id)
    unmatched_expected = [
        _to_match_response(m)
        for m in items
        if m.match_status == MatchStatus.UNMATCHED_EXPECTED.value
    ]
    unmatched_posted = [
        _to_match_response(m)
        for m in items
        if m.match_status == MatchStatus.UNMATCHED_POSTED.value
    ]
    return UnmatchedItemsResponse(
        run_id=run_record.run_id,
        contract_id=run_record.contract_id,
        unmatched_expected=unmatched_expected,
        unmatched_posted=unmatched_posted,
    )


@reconciliation_runs_router.get(
    "/runs/{run_id}/exceptions",
    response_model=ReconciliationExceptionListResponse,
    summary="List classified discrepancies for a reconciliation run",
)
def list_reconciliation_exceptions(
    run_id: str,
    exception_type: ExceptionType | None = Query(default=None),
    severity: ExceptionSeverity | None = Query(default=None),
    db: Session = Depends(get_db),
) -> ReconciliationExceptionListResponse:
    """Return classified investigative discrepancies filterable by type and severity."""
    repo = ReconciliationRepository(db)
    run_record = repo.get_run_by_id(run_id)
    exceptions = repo.list_exceptions_for_run(
        run_id,
        exception_type=exception_type,
        severity=severity,
    )
    return ReconciliationExceptionListResponse(
        run_id=run_record.run_id,
        contract_id=run_record.contract_id,
        total_exceptions=len(exceptions),
        exceptions=[_to_exception_response(exc) for exc in exceptions],
    )


@reconciliation_runs_router.get(
    "/runs/{run_id}/balance-timeline",
    response_model=BalanceTimelineResponse,
    summary="Retrieve chronological dynamic vs. Shadow Ledger balance timeline",
)
def get_balance_timeline(
    run_id: str,
    db: Session = Depends(get_db),
) -> BalanceTimelineResponse:
    """Return all chronological dynamic balance reconstruction checkpoints."""
    repo = ReconciliationRepository(db)
    run_record = repo.get_run_by_id(run_id)
    points = repo.list_balance_points_for_run(run_id)
    return BalanceTimelineResponse(
        run_id=run_record.run_id,
        contract_id=run_record.contract_id,
        total_points=len(points),
        balance_points=[_to_balance_point_response(bp) for bp in points],
    )


@reconciliation_runs_router.get(
    "/runs/{run_id}/audit-report",
    response_model=ExplainableAuditReportResponse,
    summary="Generate an explainable audit report for a reconciliation run",
)
def get_audit_report(
    run_id: str,
    record_audit_event: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> ExplainableAuditReportResponse:
    """Compile traceable policy snapshots, evidence, history, and reviewer decisions."""
    report = AuditReportService(db).generate_report(
        run_id, record_audit_event=record_audit_event
    )
    return ExplainableAuditReportResponse(
        report_id=report.report_id,
        generated_at=report.generated_at,
        reconciliation_run_id=report.reconciliation_run_id,
        contract_id=report.contract_id,
        shadow_ledger_run_id=report.shadow_ledger_run_id,
        ingestion_batch_id=report.ingestion_batch_id,
        as_of_date=report.as_of_date,
        status=report.status,
        is_latest_run=report.is_latest_run,
        policy_version=report.policy_version,
        contract_calculation_policy=report.contract_calculation_policy,
        reconciliation_policy_snapshot=report.reconciliation_policy_snapshot,
        shadow_ledger_summary=report.shadow_ledger_summary,
        counts=report.counts,
        summary_balances=AuditSummaryBalancesResponse(**report.summary_balances),
        exception_breakdown_by_type=report.exception_breakdown_by_type,
        exception_breakdown_by_severity=report.exception_breakdown_by_severity,
        discrepancies=list(report.discrepancies),
        balance_timeline=list(report.balance_timeline),
        calculation_history=list(report.calculation_history),
        audit_trail=[
            AuditLogEntryResponse(
                audit_id=entry.audit_id,
                stage=entry.stage,
                message=entry.message,
                details=entry.details,
                created_at=entry.created_at,
            )
            for entry in report.audit_trail
        ],
        reviewer_decisions=[
            _to_reviewer_decision_response(d) for d in report.reviewer_decisions
        ],
        methodology_notice=report.methodology_notice,
    )


@reconciliation_runs_router.post(
    "/runs/{run_id}/reviewer-decisions",
    response_model=ReviewerDecisionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record an immutable audit reviewer decision on a reconciliation run",
)
def record_reviewer_decision(
    run_id: str,
    payload: ReviewerDecisionCreateRequest,
    db: Session = Depends(get_db),
) -> ReviewerDecisionResponse:
    """Append an immutable reviewer disposition without mutating historical run results."""
    decision = AuditReportService(db).record_reviewer_decision(
        run_id=run_id,
        reviewer_id=payload.reviewer_id,
        decision_status=payload.decision_status,
        rationale=payload.rationale,
        exception_id=payload.exception_id,
        evidence_notes=payload.evidence_notes,
    )
    return _to_reviewer_decision_response(decision)


@reconciliation_runs_router.get(
    "/runs/{run_id}/reviewer-decisions",
    response_model=ReviewerDecisionListResponse,
    summary="Retrieve chronological immutable reviewer decisions for a run",
)
def list_reviewer_decisions(
    run_id: str,
    db: Session = Depends(get_db),
) -> ReviewerDecisionListResponse:
    """Return ordered immutable reviewer decisions recorded for a reconciliation run."""
    decisions = AuditReportService(db).list_reviewer_decisions(run_id)
    return ReviewerDecisionListResponse(
        run_id=run_id,
        total_decisions=len(decisions),
        decisions=[_to_reviewer_decision_response(d) for d in decisions],
    )
