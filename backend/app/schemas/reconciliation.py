"""Pydantic v2 API schemas for Phase 4 reconciliation, exceptions, and audit reports."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from app.services.audit.domain import AuditStage, ReviewerDecisionStatus
from app.services.discrepancy.domain import (
    ExceptionConfidence,
    ExceptionSeverity,
    ExceptionType,
)
from app.services.matching.domain import MatchConfidence, MatchStatus
from app.services.reconciliation.domain import BalancePointSource, ReconciliationStatus
from app.services.reconciliation.policy import (
    AmbiguousReversalPolicy,
    DisbursementReconciliationMode,
    ExcessPaymentHandling,
    PrincipalAdjustmentMode,
    ProcessingFeeTreatment,
)


class ReconcileRequest(BaseModel):
    """Request payload for triggering an immutable reconciliation run."""

    model_config = ConfigDict(extra="forbid")

    as_of_date: date
    shadow_ledger_run_id: str | None = Field(default=None, min_length=1, max_length=64)
    ingestion_batch_id: str | None = Field(default=None, min_length=1, max_length=64)
    disbursement_mode: DisbursementReconciliationMode = (
        DisbursementReconciliationMode.ASSUMED_DISBURSED_ON_CONTRACT_DATE
    )
    processing_fee_treatment: ProcessingFeeTreatment = (
        ProcessingFeeTreatment.NOT_IN_STATEMENT_SCOPE
    )
    excess_payment_handling: ExcessPaymentHandling = (
        ExcessPaymentHandling.HOLD_UNALLOCATED
    )
    ambiguous_reversal_policy: AmbiguousReversalPolicy = (
        AmbiguousReversalPolicy.FLAG_AMBIGUOUS_FOR_REVIEW
    )
    principal_adjustment_mode: PrincipalAdjustmentMode = (
        PrincipalAdjustmentMode.FLAG_FOR_REVIEW
    )
    grace_period_days: StrictInt | None = Field(default=None, ge=0, le=365)
    amount_tolerance: Decimal | None = Field(default=None, ge=Decimal("0"))
    date_tolerance_days: StrictInt | None = Field(default=None, ge=0, le=365)

    @field_validator("shadow_ledger_run_id", "ingestion_batch_id")
    @classmethod
    def _strip_optional_ids(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("Identifier must not be blank.")
        return stripped

    @field_validator("amount_tolerance", mode="before")
    @classmethod
    def _reject_float_or_bool_tolerance(cls, value: object) -> object:
        if isinstance(value, (float, bool)):
            raise ValueError(
                "amount_tolerance must be provided as a decimal string or integer, not binary float."
            )
        return value


class TransactionMatchResponse(BaseModel):
    """Persisted deterministic match linking expected and/or posted items."""

    match_id: str
    shadow_event_uid: str | None = None
    posted_transaction_uid: str | None = None
    match_status: MatchStatus
    confidence_level: MatchConfidence
    matched_amount: Decimal
    difference_amount: Decimal
    difference_days: int | None = None
    allocated_principal: Decimal
    allocated_interest: Decimal
    allocated_fees: Decimal
    notes: str


class TransactionMatchListResponse(BaseModel):
    """Filtered match list for a reconciliation run."""

    run_id: str
    contract_id: str
    total_matches: int
    matches: list[TransactionMatchResponse]


class UnmatchedItemsResponse(BaseModel):
    """Separated unmatched expected and unmatched posted items for review."""

    run_id: str
    contract_id: str
    unmatched_expected: list[TransactionMatchResponse]
    unmatched_posted: list[TransactionMatchResponse]


class ReconciliationExceptionResponse(BaseModel):
    """Investigative variance / discrepancy item with quantitative Decimal deltas."""

    exception_id: str
    exception_type: ExceptionType
    severity: ExceptionSeverity
    confidence_level: ExceptionConfidence | None = None
    shadow_event_uid: str | None = None
    posted_transaction_uid: str | None = None
    expected_amount: Decimal | None = None
    actual_amount: Decimal | None = None
    difference_amount: Decimal | None = None
    expected_date: date | None = None
    actual_date: date | None = None
    difference_days: int | None = None
    explanation: str
    evidence: dict[str, object]


class ReconciliationExceptionListResponse(BaseModel):
    """Filtered discrepancy list for a reconciliation run."""

    run_id: str
    contract_id: str
    total_exceptions: int
    exceptions: list[ReconciliationExceptionResponse]


class ReconciliationBalancePointResponse(BaseModel):
    """Chronological dynamic balance vs. Shadow Ledger checkpoint."""

    sequence_number: int
    event_date: date
    source_kind: BalancePointSource
    source_reference: str
    expected_principal_balance: Decimal
    reconstructed_principal_balance: Decimal
    interest_due: Decimal
    fee_due: Decimal
    unapplied_credit: Decimal
    advance_instalment_reserve: Decimal
    unreconciled_reversal_debit: Decimal
    unreconciled_refund_debit: Decimal


class BalanceTimelineResponse(BaseModel):
    """Dynamic running-balance progression timeline for a reconciliation run."""

    run_id: str
    contract_id: str
    total_points: int
    balance_points: list[ReconciliationBalancePointResponse]


class AuditLogEntryResponse(BaseModel):
    """Single immutable audit trail record."""

    audit_id: str
    stage: AuditStage
    message: str
    details: dict[str, object]
    created_at: datetime


class ReconciliationRunSummaryResponse(BaseModel):
    """Metadata, policy flags, counts, and closing balances for a reconciliation run."""

    run_id: str
    contract_id: str
    shadow_ledger_run_id: str
    calculation_policy_id: int
    policy_version: str
    ingestion_batch_id: str | None = None
    as_of_date: date
    disbursement_mode: DisbursementReconciliationMode
    processing_fee_treatment: ProcessingFeeTreatment
    excess_payment_handling: ExcessPaymentHandling
    ambiguous_reversal_policy: AmbiguousReversalPolicy
    principal_adjustment_mode: PrincipalAdjustmentMode
    status: ReconciliationStatus
    total_expected_events: int
    total_posted_transactions: int
    matched_count: int
    unmatched_expected_count: int
    unmatched_posted_count: int
    exception_count: int
    expected_closing_balance: Decimal
    reconstructed_closing_balance: Decimal
    balance_difference: Decimal
    policy_snapshot: dict[str, object]
    is_latest: bool
    started_at: datetime
    completed_at: datetime


class ReconciliationRunDetailResponse(ReconciliationRunSummaryResponse):
    """Complete reconciliation run output including matches, exceptions, timeline, and logs."""

    matches: list[TransactionMatchResponse]
    exceptions: list[ReconciliationExceptionResponse]
    balance_points: list[ReconciliationBalancePointResponse]
    audit_logs: list[AuditLogEntryResponse]


class ReconciliationRunListResponse(BaseModel):
    """Historical list of reconciliation runs for a contract newest-first."""

    contract_id: str
    total_runs: int
    runs: list[ReconciliationRunSummaryResponse]


class ReviewerDecisionCreateRequest(BaseModel):
    """Request payload to append an immutable audit reviewer decision."""

    model_config = ConfigDict(extra="forbid")

    reviewer_id: str = Field(min_length=1, max_length=64)
    decision_status: ReviewerDecisionStatus
    rationale: str = Field(min_length=1, max_length=1000)
    exception_id: str | None = Field(default=None, min_length=1, max_length=64)
    evidence_notes: dict[str, object] = Field(default_factory=dict)

    @field_validator("reviewer_id", "rationale")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank.")
        return stripped

    @field_validator("exception_id")
    @classmethod
    def _strip_optional_exc(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("exception_id must not be blank.")
        return stripped


class ReviewerDecisionResponse(BaseModel):
    """Immutable audit reviewer disposition entry."""

    decision_id: str
    reconciliation_run_id: str
    reviewer_id: str
    decision_status: ReviewerDecisionStatus
    rationale: str
    exception_id: str | None = None
    evidence_notes: dict[str, object]
    created_at: datetime


class ReviewerDecisionListResponse(BaseModel):
    """Chronological list of immutable reviewer decisions recorded for a run."""

    run_id: str
    total_decisions: int
    decisions: list[ReviewerDecisionResponse]


class AuditSummaryBalancesResponse(BaseModel):
    """Decimal-safe summary balances at reconciliation as_of_date."""

    expected_closing_balance: Decimal
    reconstructed_closing_balance: Decimal
    balance_difference: Decimal
    interest_due: Decimal
    fee_due: Decimal
    unapplied_credit: Decimal
    advance_instalment_reserve: Decimal
    unreconciled_reversal_debit: Decimal
    unreconciled_refund_debit: Decimal


class ExplainableAuditReportResponse(BaseModel):
    """Complete explainable audit report preserving policy, evidence, history, and decisions."""

    report_id: str
    generated_at: datetime
    reconciliation_run_id: str
    contract_id: str
    shadow_ledger_run_id: str
    ingestion_batch_id: str | None = None
    as_of_date: date
    status: str
    is_latest_run: bool
    policy_version: str
    contract_calculation_policy: dict[str, object]
    reconciliation_policy_snapshot: dict[str, object]
    shadow_ledger_summary: dict[str, object]
    counts: dict[str, int]
    summary_balances: AuditSummaryBalancesResponse
    exception_breakdown_by_type: dict[str, int]
    exception_breakdown_by_severity: dict[str, int]
    discrepancies: list[dict[str, object]]
    balance_timeline: list[dict[str, object]]
    calculation_history: list[dict[str, object]]
    audit_trail: list[AuditLogEntryResponse]
    reviewer_decisions: list[ReviewerDecisionResponse]
    methodology_notice: str
