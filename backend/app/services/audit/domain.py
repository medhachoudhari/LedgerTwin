"""Pure domain models for immutable reconciliation audit trail entries and reports."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from app.core.exceptions import ReconciliationError
from app.services.contract.domain import ensure_strict_decimal


class AuditStage(str, Enum):
    """Pipeline execution stages recorded in audit logs."""

    INPUT_BINDING = "INPUT_BINDING"
    REVERSAL_PAIRING = "REVERSAL_PAIRING"
    TRANSACTION_MATCHING = "TRANSACTION_MATCHING"
    DYNAMIC_BALANCE_REPLAY = "DYNAMIC_BALANCE_REPLAY"
    EXCEPTION_CLASSIFICATION = "EXCEPTION_CLASSIFICATION"
    PERSISTENCE = "PERSISTENCE"
    REVIEWER_DECISION = "REVIEWER_DECISION"
    REPORT_GENERATION = "REPORT_GENERATION"


class ReviewerDecisionStatus(str, Enum):
    """Permitted audit reviewer dispositions (never automated fraud labels)."""

    ACKNOWLEDGED = "ACKNOWLEDGED"
    EXPLAINED_TIMING_OR_ROUNDING = "EXPLAINED_TIMING_OR_ROUNDING"
    LENDER_ADJUSTMENT_REQUESTED = "LENDER_ADJUSTMENT_REQUESTED"
    BORROWER_CLARIFICATION_NEEDED = "BORROWER_CLARIFICATION_NEEDED"
    ESCALATED_FOR_AUDIT_REVIEW = "ESCALATED_FOR_AUDIT_REVIEW"
    RESOLVED = "RESOLVED"


@dataclass(frozen=True)
class AuditLogEntry:
    """Single immutable audit trail entry for a reconciliation run."""

    audit_id: str
    stage: AuditStage
    message: str
    created_at: datetime
    details: dict[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.audit_id.strip():
            raise ReconciliationError(
                "audit_id must not be blank.",
                error_code="INVALID_AUDIT_LOG",
            )
        if not isinstance(self.stage, AuditStage):
            raise ReconciliationError(
                "stage must be a valid AuditStage.",
                error_code="INVALID_AUDIT_LOG",
            )
        if not self.message.strip():
            raise ReconciliationError(
                "message must not be blank.",
                error_code="INVALID_AUDIT_LOG",
            )


@dataclass(frozen=True)
class ReviewerDecision:
    """Immutable audit reviewer note/disposition linked to a reconciliation run."""

    decision_id: str
    reconciliation_run_id: str
    reviewer_id: str
    decision_status: ReviewerDecisionStatus
    rationale: str
    created_at: datetime
    exception_id: str | None = None
    evidence_notes: dict[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name in (
            "decision_id",
            "reconciliation_run_id",
            "reviewer_id",
            "rationale",
        ):
            if not getattr(self, field_name).strip():
                raise ReconciliationError(
                    f"{field_name} must not be blank.",
                    error_code="INVALID_REVIEWER_DECISION",
                )
        if not isinstance(self.decision_status, ReviewerDecisionStatus):
            raise ReconciliationError(
                "decision_status must be a valid ReviewerDecisionStatus.",
                error_code="INVALID_REVIEWER_DECISION",
            )

    def to_dict(self) -> dict[str, object]:
        return {
            "decision_id": self.decision_id,
            "reconciliation_run_id": self.reconciliation_run_id,
            "reviewer_id": self.reviewer_id,
            "decision_status": self.decision_status.value,
            "rationale": self.rationale,
            "exception_id": self.exception_id,
            "evidence_notes": self.evidence_notes,
            "created_at": self.created_at.isoformat(),
        }


@dataclass(frozen=True)
class ExplainableAuditReport:
    """Complete, traceable reconciliation report preserving policy, evidence, and history."""

    report_id: str
    generated_at: datetime
    reconciliation_run_id: str
    contract_id: str
    shadow_ledger_run_id: str
    ingestion_batch_id: str | None
    as_of_date: date
    status: str
    is_latest_run: bool
    policy_version: str
    contract_calculation_policy: dict[str, object]
    reconciliation_policy_snapshot: dict[str, object]
    shadow_ledger_summary: dict[str, object]
    counts: dict[str, int]
    summary_balances: dict[str, Decimal]
    exception_breakdown_by_type: dict[str, int]
    exception_breakdown_by_severity: dict[str, int]
    discrepancies: tuple[dict[str, object], ...]
    balance_timeline: tuple[dict[str, object], ...]
    calculation_history: tuple[dict[str, object], ...]
    audit_trail: tuple[AuditLogEntry, ...]
    reviewer_decisions: tuple[ReviewerDecision, ...]
    methodology_notice: str

    def __post_init__(self) -> None:
        if not self.report_id.strip():
            raise ReconciliationError(
                "report_id must not be blank.",
                error_code="INVALID_AUDIT_REPORT",
            )
        for key, val in self.summary_balances.items():
            ensure_strict_decimal(val, f"summary_balances[{key}]")

    def to_dict(self) -> dict[str, object]:
        return {
            "report_id": self.report_id,
            "generated_at": self.generated_at.isoformat(),
            "reconciliation_run_id": self.reconciliation_run_id,
            "contract_id": self.contract_id,
            "shadow_ledger_run_id": self.shadow_ledger_run_id,
            "ingestion_batch_id": self.ingestion_batch_id,
            "as_of_date": self.as_of_date.isoformat(),
            "status": self.status,
            "is_latest_run": self.is_latest_run,
            "policy_version": self.policy_version,
            "contract_calculation_policy": self.contract_calculation_policy,
            "reconciliation_policy_snapshot": self.reconciliation_policy_snapshot,
            "shadow_ledger_summary": self.shadow_ledger_summary,
            "counts": dict(self.counts),
            "summary_balances": {
                k: format(v, "f") for k, v in self.summary_balances.items()
            },
            "exception_breakdown_by_type": dict(self.exception_breakdown_by_type),
            "exception_breakdown_by_severity": dict(
                self.exception_breakdown_by_severity
            ),
            "discrepancies": list(self.discrepancies),
            "balance_timeline": list(self.balance_timeline),
            "calculation_history": list(self.calculation_history),
            "audit_trail": [
                {
                    "audit_id": entry.audit_id,
                    "stage": entry.stage.value,
                    "message": entry.message,
                    "details": entry.details,
                    "created_at": entry.created_at.isoformat(),
                }
                for entry in self.audit_trail
            ],
            "reviewer_decisions": [d.to_dict() for d in self.reviewer_decisions],
            "methodology_notice": self.methodology_notice,
        }
