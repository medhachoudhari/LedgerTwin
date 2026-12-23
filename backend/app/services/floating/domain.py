"""Domain objects for the floating-rate Shadow Ledger."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum

from app.core.config import DayCountConvention
from app.services.contract.domain import RoundingPolicy


class ResetEffect(str, Enum):
    """What a benchmark reset changes. Must be stated by the contract; never defaulted by LedgerTwin."""

    RECALC_EMI = "RECALC_EMI"  # tenure fixed, EMI re-derived on the outstanding balance
    EXTEND_TENURE = "EXTEND_TENURE"  # EMI fixed, loan runs until the balance clears


@dataclass(frozen=True)
class FloatingLoanTerms:
    """Contractual inputs for an external-benchmark-linked loan. No field is inferred."""

    contract_ref: str
    principal: Decimal
    disbursement_date: date
    first_payment_date: date
    tenure_months: int
    benchmark_name: str
    spread: Decimal  # annual fraction over the benchmark, e.g. Decimal("0.0275")
    day_count: DayCountConvention
    reset_frequency_months: int
    first_reset_date: date
    reference_lag_days: int  # benchmark observed on (reset date - lag); 0 = on the reset date
    reset_effect: ResetEffect
    rounding: RoundingPolicy
    initial_rate: Decimal | None = None  # contractual annual rate before the first reset, if stated
    max_instalments: int = 600
    # Hypothesis testing only: replaces the arithmetic reset schedule with explicit dates. Never set by the contract path.
    reset_dates_override: tuple[date, ...] | None = None


@dataclass(frozen=True)
class RateSegment:
    """A stretch of an instalment period over which a single annual rate applied."""

    start: date
    end: date
    annual_rate: Decimal
    rate_basis: str  # "INITIAL_RATE" or "BENCHMARK_PLUS_SPREAD"
    reset_date: date | None
    benchmark_observation_date: date | None
    benchmark_effective_date: date | None
    benchmark_rate_percent: Decimal | None
    benchmark_source_reference: str | None
    year_fraction: Decimal
    raw_interest: Decimal  # unrounded, opening balance x rate x fraction


@dataclass(frozen=True)
class FloatingLedgerRow:
    instalment_number: int
    period_start: date
    due_date: date
    opening_balance: Decimal
    rate_at_period_start: Decimal
    segments: tuple[RateSegment, ...]
    interest_component: Decimal
    scheduled_payment: Decimal
    principal_component: Decimal
    closing_balance: Decimal
    emi_recalculated: bool
    rounding_adjustment: Decimal
    negative_amortisation: bool


@dataclass(frozen=True)
class FloatingLedger:
    terms: FloatingLoanTerms
    rows: tuple[FloatingLedgerRow, ...]
    total_interest: Decimal
    total_paid: Decimal
    cleared: bool
    instalments: int
    calculation_fingerprint: str
    benchmark_points_used: tuple[tuple[str, str, str], ...]  # (effective_date, rate_percent, source_reference)
    assumptions: tuple[str, ...] = field(default_factory=tuple)
