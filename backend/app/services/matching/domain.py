"""Pure domain models for deterministic transaction matching."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum

from app.core.exceptions import ReconciliationError
from app.services.contract.domain import ensure_strict_decimal


class MatchStatus(str, Enum):
    """Deterministic outcome statuses for Shadow Ledger vs. posted matching."""

    EXACT = "EXACT"
    WITHIN_TOLERANCE = "WITHIN_TOLERANCE"
    LATE = "LATE"
    PARTIAL = "PARTIAL"
    AGGREGATE = "AGGREGATE"
    EXCESS = "EXCESS"
    MULTI_INSTALMENT = "MULTI_INSTALMENT"
    REVERSED = "REVERSED"
    AMBIGUOUS_REVERSAL = "AMBIGUOUS_REVERSAL"
    MATCHED_REFUND = "MATCHED_REFUND"
    AMBIGUOUS_REFUND = "AMBIGUOUS_REFUND"
    MATCHED_FEE = "MATCHED_FEE"
    INTEREST_CONFIRMED = "INTEREST_CONFIRMED"
    AMBIGUOUS_PRINCIPAL_ADJUSTMENT = "AMBIGUOUS_PRINCIPAL_ADJUSTMENT"
    DUPLICATE_SUSPECTED = "DUPLICATE_SUSPECTED"
    UNMATCHED_EXPECTED = "UNMATCHED_EXPECTED"
    UNMATCHED_POSTED = "UNMATCHED_POSTED"
    EXCLUDED_BY_SCOPE = "EXCLUDED_BY_SCOPE"
    INFO_INITIAL_BALANCE = "INFO_INITIAL_BALANCE"
    NOT_YET_DUE = "NOT_YET_DUE"


class MatchConfidence(str, Enum):
    """Mutually exclusive deterministic matching confidence tiers."""

    EXACT = "EXACT"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    NONE = "NONE"


@dataclass(frozen=True)
class TransactionMatch:
    """Domain entity linking an expected Shadow Ledger event and/or posted transaction."""

    match_id: str
    match_status: MatchStatus
    confidence_level: MatchConfidence
    matched_amount: Decimal
    difference_amount: Decimal
    allocated_principal: Decimal
    allocated_interest: Decimal
    allocated_fees: Decimal
    shadow_event_uid: str | None = None
    posted_transaction_uid: str | None = None
    difference_days: int | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        if not self.match_id.strip():
            raise ReconciliationError(
                "match_id must not be blank.",
                error_code="INVALID_TRANSACTION_MATCH",
            )
        if self.shadow_event_uid is None and self.posted_transaction_uid is None:
            raise ReconciliationError(
                "TransactionMatch must reference at least one shadow_event_uid or posted_transaction_uid.",
                error_code="INVALID_TRANSACTION_MATCH",
            )
        if not isinstance(self.match_status, MatchStatus):
            raise ReconciliationError(
                "match_status must be a valid MatchStatus.",
                error_code="INVALID_TRANSACTION_MATCH",
            )
        if not isinstance(self.confidence_level, MatchConfidence):
            raise ReconciliationError(
                "confidence_level must be a valid MatchConfidence.",
                error_code="INVALID_TRANSACTION_MATCH",
            )

        for field_name in (
            "matched_amount",
            "difference_amount",
            "allocated_principal",
            "allocated_interest",
            "allocated_fees",
        ):
            ensure_strict_decimal(getattr(self, field_name), field_name)


@dataclass(frozen=True)
class MatchingResult:
    """Deterministic output of matching Shadow Ledger events against posted transactions."""

    contract_id: str
    shadow_ledger_run_id: str
    as_of_date: date
    total_expected_events: int
    total_posted_transactions: int
    matched_count: int
    unmatched_expected_count: int
    unmatched_posted_count: int
    not_yet_due_count: int
    unapplied_credit: Decimal
    reversed_transaction_uids: tuple[str, ...]
    duplicate_suspected_uids: tuple[str, ...]
    ambiguous_reversal_uids: tuple[str, ...]
    matches: tuple[TransactionMatch, ...]
    reversal_links: tuple[tuple[str, str], ...] = ()
    refund_links: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        ensure_strict_decimal(self.unapplied_credit, "unapplied_credit")
