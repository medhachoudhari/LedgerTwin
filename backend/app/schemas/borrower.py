"""Pydantic v2 schemas for Everyday Borrower Mode calculators."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator


def _ensure_finite_decimal(value: Decimal) -> Decimal:
    if not value.is_finite():
        raise ValueError("Value must be a finite decimal.")
    return value


class EMIBreakdownRequest(BaseModel):
    """Input payload for monthly EMI deduction breakdown."""

    model_config = ConfigDict(extra="forbid")

    principal: Decimal = Field(gt=Decimal("0"))
    annual_rate_pct: Decimal = Field(ge=Decimal("0"), le=Decimal("100"))
    tenure_months: StrictInt = Field(ge=1, le=600)
    months_elapsed: StrictInt = Field(ge=1, le=600)
    amount_deducted: Decimal = Field(ge=Decimal("0"))
    expected_charges: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))

    @field_validator("principal", "annual_rate_pct", "amount_deducted", "expected_charges", mode="after")
    @classmethod
    def check_finite(cls, value: Decimal) -> Decimal:
        return _ensure_finite_decimal(value)

    @model_validator(mode="after")
    def check_months_elapsed(self) -> "EMIBreakdownRequest":
        if self.months_elapsed > self.tenure_months:
            raise ValueError("months_elapsed cannot exceed tenure_months.")
        return self


class EMIBreakdownResponse(BaseModel):
    """Plain-language monthly EMI deduction breakdown."""

    principal: Decimal
    annual_rate_pct: Decimal
    tenure_months: int
    months_elapsed: int
    expected_emi: Decimal
    principal_component: Decimal
    interest_component: Decimal
    opening_balance: Decimal
    closing_balance: Decimal
    expected_charges: Decimal
    total_expected_deduction: Decimal
    amount_deducted: Decimal
    variance: Decimal
    unexplained_variance: Decimal
    status: Literal["MATCH", "OVERCHARGED", "UNDERCHARGED"]
    plain_language_summary: str


class KFSCheckRequest(BaseModel):
    """Input payload for pre-loan offer / KFS all-inclusive APR calculation."""

    model_config = ConfigDict(extra="forbid")

    principal: Decimal = Field(gt=Decimal("0"))
    annual_rate_pct: Decimal = Field(ge=Decimal("0"), le=Decimal("100"))
    tenure_months: StrictInt = Field(ge=1, le=600)
    processing_fee: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    other_upfront_fees: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))

    @field_validator("principal", "annual_rate_pct", "processing_fee", "other_upfront_fees", mode="after")
    @classmethod
    def check_finite(cls, value: Decimal) -> Decimal:
        return _ensure_finite_decimal(value)


class KFSCheckResponse(BaseModel):
    """KFS all-inclusive APR and cost of credit breakdown."""

    principal: Decimal
    annual_rate_pct: Decimal
    tenure_months: int
    processing_fee: Decimal
    other_upfront_fees: Decimal
    total_upfront_fees: Decimal
    net_disbursed_amount: Decimal
    exact_emi: Decimal
    rounded_emi: Decimal
    monthly_irr_pct: Decimal
    nominal_apr_pct: Decimal
    apr_spread_over_stated_pct: Decimal
    total_interest: Decimal
    total_cost_of_credit: Decimal
    total_repayable_amount: Decimal
    hidden_fee_warning: str | None
    plain_language_summary: str


class ForeclosureEstimateRequest(BaseModel):
    """Input payload for early payoff / foreclosure estimate."""

    model_config = ConfigDict(extra="forbid")

    outstanding_principal: Decimal = Field(gt=Decimal("0"))
    annual_rate_pct: Decimal = Field(ge=Decimal("0"), le=Decimal("100"))
    days_since_last_emi: StrictInt = Field(ge=0, le=366)
    is_floating_rate_individual: bool
    stated_foreclosure_fee_pct: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"), le=Decimal("100"))
    day_count_basis: Literal["ACT_365", "ACT_360"] = "ACT_365"

    @field_validator("outstanding_principal", "annual_rate_pct", "stated_foreclosure_fee_pct", mode="after")
    @classmethod
    def check_finite(cls, value: Decimal) -> Decimal:
        return _ensure_finite_decimal(value)


class ForeclosureEstimateResponse(BaseModel):
    """Early payoff breakdown with RBI zero-foreclosure-fee check."""

    outstanding_principal: Decimal
    annual_rate_pct: Decimal
    days_since_last_emi: int
    day_count_basis: Literal["ACT_365", "ACT_360"]
    is_floating_rate_individual: bool
    accrued_interest: Decimal
    stated_foreclosure_fee_pct: Decimal
    stated_foreclosure_fee_amount: Decimal
    applicable_foreclosure_fee: Decimal
    foreclosure_fee_waived_rbi: bool
    potential_fee_savings: Decimal
    total_legal_payoff: Decimal
    rbi_zero_fee_alert: str
    plain_language_summary: str
