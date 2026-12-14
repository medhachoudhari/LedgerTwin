"""Pure domain models for fixed-rate amortising loan contracts."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.core.exceptions import ContractValidationError, UnsupportedConventionError
from app.utils.decimal_math import quantize_money

POLICY_ENGINE_VERSION = "1.0.0"
MAX_TENURE_MONTHS = 600
MAX_FIRST_PAYMENT_GAP_DAYS = 366


class PaymentFrequency(str, Enum):
    """Explicit repayment frequencies."""

    MONTHLY = "MONTHLY"
    BIWEEKLY = "BIWEEKLY"
    WEEKLY = "WEEKLY"
    QUARTERLY = "QUARTERLY"
    ANNUALLY = "ANNUALLY"


class FeeType(str, Enum):
    """Supported contractual fee categories."""

    PROCESSING_FEE = "PROCESSING_FEE"
    LATE_PAYMENT_FEE = "LATE_PAYMENT_FEE"
    BOUNCE_FEE = "BOUNCE_FEE"
    PREPAYMENT_FEE = "PREPAYMENT_FEE"
    OTHER_FEE = "OTHER_FEE"


def ensure_strict_decimal(value: object, field_name: str) -> Decimal:
    """Ensure a numeric input is a finite Decimal and never a binary float or bool."""
    if isinstance(value, (float, bool)) or not isinstance(value, Decimal):
        raise ContractValidationError(
            f"{field_name} must be a Decimal (got {type(value).__name__}).",
            details={"field": field_name},
        )
    if not value.is_finite():
        raise ContractValidationError(
            f"{field_name} must be finite.",
            details={"field": field_name},
        )
    return value


def _check_decimal_scale(value: Decimal, max_scale: int, field_name: str) -> None:
    """Reject monetary amounts finer than the contract's monetary_precision."""
    quantized = quantize_money(value, precision=max_scale, rounding_mode=RoundingMode.ROUND_HALF_UP)
    if value != quantized:
        raise ContractValidationError(
            f"{field_name} exceeds configured monetary precision ({max_scale} decimal places).",
            details={"field": field_name, "monetary_precision": max_scale},
        )


@dataclass(frozen=True)
class RoundingPolicy:
    """Explicit rounding mode and decimal precision for a loan contract."""

    rounding_mode: RoundingMode
    monetary_precision: int

    def __post_init__(self) -> None:
        if not isinstance(self.rounding_mode, RoundingMode):
            raise ContractValidationError(
                "rounding_mode must be a valid RoundingMode.",
                details={"field": "rounding_mode"},
            )
        if (
            isinstance(self.monetary_precision, bool)
            or not isinstance(self.monetary_precision, int)
            or not (0 <= self.monetary_precision <= 6)
        ):
            raise ContractValidationError(
                "monetary_precision must be an integer between 0 and 6.",
                details={"field": "monetary_precision"},
            )


@dataclass(frozen=True)
class ContractFee:
    """Explicit contractual fee definition attached to a loan contract."""

    fee_code: str
    fee_type: FeeType
    amount: Decimal
    currency: str
    description: str | None = None

    def __post_init__(self) -> None:
        cleaned_code = self.fee_code.strip()
        if not cleaned_code:
            raise ContractValidationError(
                "fee_code must not be blank.",
                details={"field": "fee_code"},
            )
        object.__setattr__(self, "fee_code", cleaned_code)

        if not isinstance(self.fee_type, FeeType):
            raise ContractValidationError(
                "fee_type must be a valid FeeType.",
                details={"field": "fee_type"},
            )

        amount = ensure_strict_decimal(self.amount, "fee.amount")
        if amount < Decimal("0"):
            raise ContractValidationError(
                "fee.amount must be greater than or equal to 0.",
                details={"field": "fee.amount"},
            )

        cleaned_currency = self.currency.strip().upper()
        if len(cleaned_currency) != 3 or not cleaned_currency.isalpha():
            raise ContractValidationError(
                "fee.currency must be a 3-letter alphabetic currency code.",
                details={"field": "fee.currency"},
            )
        object.__setattr__(self, "currency", cleaned_currency)


@dataclass(frozen=True)
class LoanContract:
    """Validated domain entity representing a fixed-rate amortising loan contract."""

    contract_id: str
    principal_amount: Decimal
    annual_interest_rate: Decimal
    tenure_months: int
    disbursement_date: date
    first_payment_date: date
    payment_frequency: PaymentFrequency
    currency: str
    day_count_convention: DayCountConvention
    rounding_policy: RoundingPolicy
    payment_allocation_order: PaymentAllocationOrder
    applicable_fees: tuple[ContractFee, ...]
    policy_version: str = POLICY_ENGINE_VERSION

    def __post_init__(self) -> None:
        cleaned_id = self.contract_id.strip()
        if not cleaned_id:
            raise ContractValidationError(
                "contract_id must not be blank.",
                details={"field": "contract_id"},
            )
        object.__setattr__(self, "contract_id", cleaned_id)

        if not isinstance(self.rounding_policy, RoundingPolicy):
            raise ContractValidationError(
                "rounding_policy must be a RoundingPolicy instance.",
                details={"field": "rounding_policy"},
            )

        principal = ensure_strict_decimal(self.principal_amount, "principal_amount")
        if principal <= Decimal("0"):
            raise ContractValidationError(
                "principal_amount must be strictly positive.",
                details={"field": "principal_amount"},
            )
        _check_decimal_scale(
            principal,
            self.rounding_policy.monetary_precision,
            "principal_amount",
        )

        rate = ensure_strict_decimal(self.annual_interest_rate, "annual_interest_rate")
        if rate < Decimal("0") or rate > Decimal("1"):
            raise ContractValidationError(
                "annual_interest_rate must be a decimal fraction between 0 and 1 inclusive "
                "(e.g., 0.10 for 10% p.a.).",
                details={"field": "annual_interest_rate"},
            )

        if (
            isinstance(self.tenure_months, bool)
            or not isinstance(self.tenure_months, int)
            or self.tenure_months < 1
            or self.tenure_months > MAX_TENURE_MONTHS
        ):
            raise ContractValidationError(
                f"tenure_months must be an integer between 1 and {MAX_TENURE_MONTHS}.",
                details={"field": "tenure_months"},
            )

        if not isinstance(self.disbursement_date, date) or not isinstance(
            self.first_payment_date, date
        ):
            raise ContractValidationError(
                "disbursement_date and first_payment_date must be valid calendar dates.",
                details={"field": "dates"},
            )

        if self.first_payment_date <= self.disbursement_date:
            raise ContractValidationError(
                "first_payment_date must be strictly after disbursement_date.",
                details={
                    "disbursement_date": self.disbursement_date.isoformat(),
                    "first_payment_date": self.first_payment_date.isoformat(),
                },
            )

        gap_days = (self.first_payment_date - self.disbursement_date).days
        if gap_days > MAX_FIRST_PAYMENT_GAP_DAYS:
            raise ContractValidationError(
                f"first_payment_date cannot be more than {MAX_FIRST_PAYMENT_GAP_DAYS} days "
                "after disbursement_date for a monthly amortising contract.",
                details={"gap_days": gap_days},
            )

        if not isinstance(self.payment_frequency, PaymentFrequency):
            raise ContractValidationError(
                "payment_frequency must be a valid PaymentFrequency.",
                details={"field": "payment_frequency"},
            )
        if self.payment_frequency != PaymentFrequency.MONTHLY:
            raise UnsupportedConventionError(
                f"payment_frequency '{self.payment_frequency.value}' is not supported; "
                "Phase 1 supports MONTHLY fixed-rate amortising loans only.",
                details={"payment_frequency": self.payment_frequency.value},
            )

        cleaned_currency = self.currency.strip().upper()
        if len(cleaned_currency) != 3 or not cleaned_currency.isalpha():
            raise ContractValidationError(
                "currency must be a 3-letter alphabetic currency code.",
                details={"field": "currency"},
            )
        object.__setattr__(self, "currency", cleaned_currency)

        if not isinstance(self.day_count_convention, DayCountConvention):
            raise ContractValidationError(
                "day_count_convention must be a valid DayCountConvention.",
                details={"field": "day_count_convention"},
            )
        if not isinstance(self.payment_allocation_order, PaymentAllocationOrder):
            raise ContractValidationError(
                "payment_allocation_order must be a valid PaymentAllocationOrder.",
                details={"field": "payment_allocation_order"},
            )

        seen_codes: set[str] = set()
        for fee in self.applicable_fees:
            if not isinstance(fee, ContractFee):
                raise ContractValidationError(
                    "applicable_fees entries must be ContractFee instances.",
                    details={"field": "applicable_fees"},
                )
            if fee.currency != cleaned_currency:
                raise ContractValidationError(
                    f"Fee '{fee.fee_code}' currency '{fee.currency}' does not match "
                    f"contract currency '{cleaned_currency}'.",
                    details={"fee_code": fee.fee_code},
                )
            _check_decimal_scale(
                fee.amount,
                self.rounding_policy.monetary_precision,
                f"applicable_fees[{fee.fee_code}].amount",
            )
            if fee.fee_code in seen_codes:
                raise ContractValidationError(
                    f"Duplicate fee_code '{fee.fee_code}' in applicable_fees.",
                    details={"fee_code": fee.fee_code},
                )
            seen_codes.add(fee.fee_code)
