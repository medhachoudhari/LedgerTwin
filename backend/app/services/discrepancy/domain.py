"""Pure domain models for explainable reconciliation exceptions."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum

from app.core.exceptions import ReconciliationError
from app.services.contract.domain import ensure_strict_decimal


class ExceptionType(str, Enum):
    """Deterministic discrepancy / exception categories for audit review."""

    MISSING_PAYMENT = "MISSING_PAYMENT"
    PARTIAL_PAYMENT = "PARTIAL_PAYMENT"
    EXCESS_PAYMENT = "EXCESS_PAYMENT"
    LATE_PAYMENT = "LATE_PAYMENT"
    INCORRECT_AMOUNT_OR_DATE = "INCORRECT_AMOUNT_OR_DATE"
    DUPLICATE_PAYMENT = "DUPLICATE_PAYMENT"
    UNEXPECTED_CHARGE = "UNEXPECTED_CHARGE"
    INTEREST_CALCULATION_DIFFERENCE = "INTEREST_CALCULATION_DIFFERENCE"
    OUTSTANDING_BALANCE_MISMATCH = "OUTSTANDING_BALANCE_MISMATCH"
    ORPHAN_REVERSAL = "ORPHAN_REVERSAL"
    AMBIGUOUS_REVERSAL = "AMBIGUOUS_REVERSAL"
    UNMATCHED_REFUND = "UNMATCHED_REFUND"
    AMBIGUOUS_PRINCIPAL_ADJUSTMENT = "AMBIGUOUS_PRINCIPAL_ADJUSTMENT"
    MISSING_CONTRACTUAL_FEE = "MISSING_CONTRACTUAL_FEE"


class ExceptionSeverity(str, Enum):
    """Audit investigation severity levels."""

    INFO = "INFO"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class ExceptionConfidence(str, Enum):
    """Deterministic classification confidence levels."""

    EXACT = "EXACT"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    NONE = "NONE"


@dataclass(frozen=True)
class ReconciliationException:
    """Investigative exception with quantitative Decimal deltas and provenance."""

    exception_id: str
    exception_type: ExceptionType
    severity: ExceptionSeverity
    explanation: str
    shadow_event_uid: str | None = None
    posted_transaction_uid: str | None = None
    expected_amount: Decimal | None = None
    actual_amount: Decimal | None = None
    difference_amount: Decimal | None = None
    expected_date: date | None = None
    actual_date: date | None = None
    difference_days: int | None = None
    confidence_level: ExceptionConfidence | None = None
    evidence: dict[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.exception_id.strip():
            raise ReconciliationError(
                "exception_id must not be blank.",
                error_code="INVALID_EXCEPTION",
            )
        if not isinstance(self.exception_type, ExceptionType):
            raise ReconciliationError(
                "exception_type must be a valid ExceptionType.",
                error_code="INVALID_EXCEPTION",
            )
        if not isinstance(self.severity, ExceptionSeverity):
            raise ReconciliationError(
                "severity must be a valid ExceptionSeverity.",
                error_code="INVALID_EXCEPTION",
            )
        if not self.explanation.strip():
            raise ReconciliationError(
                "explanation must not be blank.",
                error_code="INVALID_EXCEPTION",
            )
        for field_name in ("expected_amount", "actual_amount", "difference_amount"):
            val = getattr(self, field_name)
            if val is not None:
                ensure_strict_decimal(val, field_name)
        if self.confidence_level is not None and not isinstance(
            self.confidence_level, ExceptionConfidence
        ):
            raise ReconciliationError(
                "confidence_level must be a valid ExceptionConfidence when provided.",
                error_code="INVALID_EXCEPTION",
            )
