"""Pydantic v2 API schemas for amortisation schedules."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel

from app.core.config import DayCountConvention, RoundingMode
from app.services.contract.domain import PaymentFrequency


class ScheduleItemResponse(BaseModel):
    """Single instalment row in an expected repayment schedule."""

    instalment_number: int
    due_date: date
    opening_balance: Decimal
    scheduled_payment: Decimal
    principal_component: Decimal
    interest_component: Decimal
    closing_balance: Decimal
    rounding_adjustment: Decimal


class AmortizationScheduleResponse(BaseModel):
    """Complete generated amortisation schedule bound to a policy snapshot."""

    schedule_run_id: int
    contract_id: str
    loan_type: str
    calculation_policy_id: int
    policy_version: str
    day_count_convention: DayCountConvention
    rounding_mode: RoundingMode
    monetary_precision: int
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
    generated_at: datetime
    items: list[ScheduleItemResponse]
