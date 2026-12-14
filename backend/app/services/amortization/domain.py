"""Pure domain models for fixed-rate amortisation schedules."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.core.config import DayCountConvention
from app.services.contract.domain import PaymentFrequency, RoundingPolicy


@dataclass(frozen=True)
class ScheduleItem:
    """Single contractual instalment in an expected amortisation schedule."""

    instalment_number: int
    due_date: date
    opening_balance: Decimal
    scheduled_payment: Decimal
    principal_component: Decimal
    interest_component: Decimal
    closing_balance: Decimal
    rounding_adjustment: Decimal


@dataclass(frozen=True)
class AmortizationSchedule:
    """Complete contractual repayment schedule produced for a validated loan contract."""

    contract_id: str
    loan_type: str
    policy_version: str
    day_count_convention: DayCountConvention
    rounding_policy: RoundingPolicy
    payment_frequency: PaymentFrequency
    currency: str
    principal_amount: Decimal
    annual_interest_rate: Decimal
    tenure_months: int
    emi_amount: Decimal
    total_interest: Decimal
    total_principal: Decimal
    total_payable: Decimal
    final_instalment_adjustment: Decimal
    items: tuple[ScheduleItem, ...]
