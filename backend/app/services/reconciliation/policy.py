"""Reconciliation policy definitions and strict Decimal configuration."""

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from app.core.config import (
    CalculationPolicySettings,
    DayCountConvention,
    PaymentAllocationOrder,
    RoundingMode,
)
from app.core.exceptions import ReconciliationError, UnsupportedConventionError
from app.services.contract.domain import ensure_strict_decimal


class DisbursementReconciliationMode(str, Enum):
    """How Phase 4 treats the Shadow Ledger DISBURSEMENT event."""

    ASSUMED_DISBURSED_ON_CONTRACT_DATE = "ASSUMED_DISBURSED_ON_CONTRACT_DATE"
    VERIFY_DISBURSEMENT_POSTING = "VERIFY_DISBURSEMENT_POSTING"


class ProcessingFeeTreatment(str, Enum):
    """Explicit treatment for contractual PROCESSING_FEE obligations."""

    BILLED_SEPARATELY = "BILLED_SEPARATELY"
    DEDUCTED_FROM_DISBURSEMENT = "DEDUCTED_FROM_DISBURSEMENT"
    NOT_IN_STATEMENT_SCOPE = "NOT_IN_STATEMENT_SCOPE"


class ExcessPaymentHandling(str, Enum):
    """Explicit policy for payments exceeding due obligations (due_date <= effective_date).

    HOLD_UNALLOCATED is the mandatory safe default when advance-payment treatment
    is not explicitly declared on the contract.
    """

    HOLD_UNALLOCATED = "HOLD_UNALLOCATED"
    PRINCIPAL_CURTAILMENT = "PRINCIPAL_CURTAILMENT"
    ADVANCE_INSTALMENT_RESERVE = "ADVANCE_INSTALMENT_RESERVE"


class AmbiguousReversalPolicy(str, Enum):
    """How Phase 4 handles a REVERSAL matching multiple prior identical payments."""

    FLAG_AMBIGUOUS_FOR_REVIEW = "FLAG_AMBIGUOUS_FOR_REVIEW"
    MATCH_MOST_RECENT_LIFO = "MATCH_MOST_RECENT_LIFO"


class PrincipalAdjustmentMode(str, Enum):
    """Handling for PRINCIPAL_ADJUSTMENT rows lacking debit/credit direction."""

    FLAG_FOR_REVIEW = "FLAG_FOR_REVIEW"


class SameDayOrder(str, Enum):
    """Deterministic ordering when scheduled accrual and posted event share a date."""

    ACCRUAL_BEFORE_PAYMENT = "ACCRUAL_BEFORE_PAYMENT"


@dataclass(frozen=True)
class ReconciliationPolicyConfig:
    """Immutable, explicit policy snapshot governing a Phase 4 reconciliation run."""

    currency: str
    day_count_convention: DayCountConvention
    rounding_mode: RoundingMode
    monetary_precision: int
    payment_allocation_order: PaymentAllocationOrder
    grace_period_days: int
    amount_tolerance: Decimal
    date_tolerance_days: int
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
    same_day_order: SameDayOrder = SameDayOrder.ACCRUAL_BEFORE_PAYMENT
    policy_version: str = "1.0.0"

    def __post_init__(self) -> None:
        cleaned_currency = self.currency.strip().upper()
        if len(cleaned_currency) != 3 or not cleaned_currency.isalpha():
            raise ReconciliationError(
                "currency must be a 3-letter alphabetic code.",
                error_code="INVALID_RECONCILIATION_POLICY",
            )
        object.__setattr__(self, "currency", cleaned_currency)

        if not isinstance(self.day_count_convention, DayCountConvention):
            raise ReconciliationError(
                "day_count_convention must be a valid DayCountConvention.",
                error_code="INVALID_RECONCILIATION_POLICY",
            )
        if self.day_count_convention != DayCountConvention.EQUAL_MONTHLY:
            raise UnsupportedConventionError(
                f"Day-count convention '{self.day_count_convention.value}' is not "
                "implemented for Phase 4 reconciliation; only EQUAL_MONTHLY is supported.",
                details={"day_count_convention": self.day_count_convention.value},
            )

        if not isinstance(self.rounding_mode, RoundingMode):
            raise ReconciliationError(
                "rounding_mode must be a valid RoundingMode.",
                error_code="INVALID_RECONCILIATION_POLICY",
            )
        if (
            isinstance(self.monetary_precision, bool)
            or not isinstance(self.monetary_precision, int)
            or not (0 <= self.monetary_precision <= 6)
        ):
            raise ReconciliationError(
                "monetary_precision must be an integer between 0 and 6.",
                error_code="INVALID_RECONCILIATION_POLICY",
            )

        if not isinstance(self.payment_allocation_order, PaymentAllocationOrder):
            raise ReconciliationError(
                "payment_allocation_order must be a valid PaymentAllocationOrder.",
                error_code="INVALID_RECONCILIATION_POLICY",
            )

        if (
            isinstance(self.grace_period_days, bool)
            or not isinstance(self.grace_period_days, int)
            or not (0 <= self.grace_period_days <= 90)
        ):
            raise ReconciliationError(
                "grace_period_days must be an integer between 0 and 90.",
                error_code="INVALID_RECONCILIATION_POLICY",
            )

        if (
            isinstance(self.date_tolerance_days, bool)
            or not isinstance(self.date_tolerance_days, int)
            or not (0 <= self.date_tolerance_days <= 31)
        ):
            raise ReconciliationError(
                "date_tolerance_days must be an integer between 0 and 31.",
                error_code="INVALID_RECONCILIATION_POLICY",
            )

        tol = ensure_strict_decimal(self.amount_tolerance, "amount_tolerance")
        if tol < Decimal("0"):
            raise ReconciliationError(
                "amount_tolerance must be non-negative.",
                error_code="INVALID_RECONCILIATION_POLICY",
            )

        enum_checks = (
            ("disbursement_mode", self.disbursement_mode, DisbursementReconciliationMode),
            ("processing_fee_treatment", self.processing_fee_treatment, ProcessingFeeTreatment),
            ("excess_payment_handling", self.excess_payment_handling, ExcessPaymentHandling),
            ("ambiguous_reversal_policy", self.ambiguous_reversal_policy, AmbiguousReversalPolicy),
            ("principal_adjustment_mode", self.principal_adjustment_mode, PrincipalAdjustmentMode),
            ("same_day_order", self.same_day_order, SameDayOrder),
        )
        for name, value, enum_cls in enum_checks:
            if not isinstance(value, enum_cls):
                raise ReconciliationError(
                    f"{name} must be a valid {enum_cls.__name__}.",
                    error_code="INVALID_RECONCILIATION_POLICY",
                )

    def to_snapshot_dict(self) -> dict[str, object]:
        """Serialize policy configuration into a canonical, audit-ready dictionary."""
        return {
            "policy_version": self.policy_version,
            "currency": self.currency,
            "day_count_convention": self.day_count_convention.value,
            "rounding_mode": self.rounding_mode.value,
            "monetary_precision": self.monetary_precision,
            "payment_allocation_order": self.payment_allocation_order.value,
            "grace_period_days": self.grace_period_days,
            "amount_tolerance": format(self.amount_tolerance, "f"),
            "date_tolerance_days": self.date_tolerance_days,
            "disbursement_mode": self.disbursement_mode.value,
            "processing_fee_treatment": self.processing_fee_treatment.value,
            "excess_payment_handling": self.excess_payment_handling.value,
            "ambiguous_reversal_policy": self.ambiguous_reversal_policy.value,
            "principal_adjustment_mode": self.principal_adjustment_mode.value,
            "same_day_order": self.same_day_order.value,
        }

    @classmethod
    def from_settings(
        cls,
        settings: CalculationPolicySettings,
        *,
        disbursement_mode: DisbursementReconciliationMode = (
            DisbursementReconciliationMode.ASSUMED_DISBURSED_ON_CONTRACT_DATE
        ),
        processing_fee_treatment: ProcessingFeeTreatment = (
            ProcessingFeeTreatment.NOT_IN_STATEMENT_SCOPE
        ),
        excess_payment_handling: ExcessPaymentHandling | None = None,
        ambiguous_reversal_policy: AmbiguousReversalPolicy = (
            AmbiguousReversalPolicy.FLAG_AMBIGUOUS_FOR_REVIEW
        ),
        principal_adjustment_mode: PrincipalAdjustmentMode = (
            PrincipalAdjustmentMode.FLAG_FOR_REVIEW
        ),
        policy_version: str = "1.0.0",
    ) -> "ReconciliationPolicyConfig":
        """Build ReconciliationPolicyConfig from CalculationPolicySettings.

        Enforces HOLD_UNALLOCATED whenever excess_payment_handling is None.
        """
        return cls(
            currency=settings.currency,
            day_count_convention=settings.day_count_convention,
            rounding_mode=settings.rounding_mode,
            monetary_precision=settings.monetary_precision,
            payment_allocation_order=settings.payment_allocation_order,
            grace_period_days=settings.grace_period_days,
            amount_tolerance=settings.amount_tolerance,
            date_tolerance_days=settings.date_tolerance_days,
            disbursement_mode=disbursement_mode,
            processing_fee_treatment=processing_fee_treatment,
            excess_payment_handling=(
                excess_payment_handling or ExcessPaymentHandling.HOLD_UNALLOCATED
            ),
            ambiguous_reversal_policy=ambiguous_reversal_policy,
            principal_adjustment_mode=principal_adjustment_mode,
            policy_version=policy_version,
        )
