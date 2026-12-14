"""Pure domain models for Phase 4 reconciliation runs and dynamic balance timelines."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from app.core.exceptions import ReconciliationError
from app.services.audit.domain import AuditLogEntry
from app.services.contract.domain import ensure_strict_decimal
from app.services.discrepancy.domain import ReconciliationException
from app.services.matching.domain import TransactionMatch
from app.services.reconciliation.policy import ReconciliationPolicyConfig


class ReconciliationStatus(str, Enum):
    """Outcome status of a reconciliation run."""

    RECONCILED_CLEAN = "RECONCILED_CLEAN"
    RECONCILED_WITH_EXCEPTIONS = "RECONCILED_WITH_EXCEPTIONS"
    FAILED = "FAILED"


class BalancePointSource(str, Enum):
    """Event source driving a dynamic balance reconstruction point."""

    INITIAL_DISBURSEMENT = "INITIAL_DISBURSEMENT"
    SHADOW_ACCRUAL = "SHADOW_ACCRUAL"
    POSTED_TX = "POSTED_TX"
    RESERVE_RELEASE = "RESERVE_RELEASE"


@dataclass(frozen=True)
class ReconciliationBalancePoint:
    """Single chronological snapshot along the reconstructed running-balance timeline."""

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

    def __post_init__(self) -> None:
        if self.sequence_number < 1:
            raise ReconciliationError(
                "sequence_number must be >= 1.",
                error_code="INVALID_BALANCE_POINT",
            )
        if not isinstance(self.source_kind, BalancePointSource):
            raise ReconciliationError(
                "source_kind must be a valid BalancePointSource.",
                error_code="INVALID_BALANCE_POINT",
            )
        for field_name in (
            "expected_principal_balance",
            "reconstructed_principal_balance",
            "interest_due",
            "fee_due",
            "unapplied_credit",
            "advance_instalment_reserve",
            "unreconciled_reversal_debit",
            "unreconciled_refund_debit",
        ):
            ensure_strict_decimal(getattr(self, field_name), field_name)


@dataclass(frozen=True)
class InterestAccrualComparison:
    """Comparison between dynamic EQUAL_MONTHLY interest and Shadow Ledger baseline."""

    instalment_number: int
    due_date: date
    opening_actual_principal: Decimal
    dynamic_interest: Decimal
    shadow_interest: Decimal
    interest_delta: Decimal

    def __post_init__(self) -> None:
        for field_name in (
            "opening_actual_principal",
            "dynamic_interest",
            "shadow_interest",
            "interest_delta",
        ):
            ensure_strict_decimal(getattr(self, field_name), field_name)


@dataclass(frozen=True)
class ReconciliationResult:
    """Complete immutable output of a Phase 4 reconciliation run."""

    run_id: str
    contract_id: str
    shadow_ledger_run_id: str
    policy_version: str
    as_of_date: date
    policy_config: ReconciliationPolicyConfig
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
    started_at: datetime
    completed_at: datetime
    ingestion_batch_id: str | None = None
    matches: tuple[TransactionMatch, ...] = ()
    exceptions: tuple[ReconciliationException, ...] = ()
    balance_points: tuple[ReconciliationBalancePoint, ...] = ()
    interest_comparisons: tuple[InterestAccrualComparison, ...] = ()
    audit_logs: tuple[AuditLogEntry, ...] = ()

    def __post_init__(self) -> None:
        if not self.run_id.strip():
            raise ReconciliationError(
                "run_id must not be blank.",
                error_code="INVALID_RECONCILIATION_RESULT",
            )
        if not isinstance(self.policy_config, ReconciliationPolicyConfig):
            raise ReconciliationError(
                "policy_config must be a ReconciliationPolicyConfig.",
                error_code="INVALID_RECONCILIATION_RESULT",
            )
        if not isinstance(self.status, ReconciliationStatus):
            raise ReconciliationError(
                "status must be a valid ReconciliationStatus.",
                error_code="INVALID_RECONCILIATION_RESULT",
            )
        for field_name in (
            "expected_closing_balance",
            "reconstructed_closing_balance",
            "balance_difference",
        ):
            ensure_strict_decimal(getattr(self, field_name), field_name)
