"""Pydantic v2 API schemas for loan contracts and calculation policies."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.services.contract.domain import FeeType, PaymentFrequency


class RoundingPolicySchema(BaseModel):
    """Explicit rounding mode and monetary precision."""

    rounding_mode: RoundingMode
    monetary_precision: StrictInt = Field(ge=0, le=6)


class ContractFeeCreateRequest(BaseModel):
    """Explicit fee definition attached to a loan contract."""

    fee_code: str = Field(min_length=1, max_length=64)
    fee_type: FeeType
    amount: Decimal = Field(ge=Decimal("0"))
    currency: str = Field(min_length=3, max_length=3)
    description: str | None = Field(default=None, max_length=255)


class ContractFeeResponse(BaseModel):
    """Persisted contractual fee representation."""

    model_config = ConfigDict(from_attributes=True)

    fee_code: str
    fee_type: FeeType
    amount: Decimal
    currency: str
    description: str | None = None


class ContractPolicySnapshotResponse(BaseModel):
    """Persisted calculation policy snapshot bound to a contract."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    policy_version: str
    currency: str
    day_count_convention: DayCountConvention
    rounding_mode: RoundingMode
    monetary_precision: int
    payment_allocation_order: PaymentAllocationOrder
    grace_period_days: int
    amount_tolerance: Decimal
    date_tolerance_days: int


class ContractCreateRequest(BaseModel):
    """Request payload for creating and validating a fixed-rate loan contract.

    All core contractual terms and calculation-policy fields are explicitly
    required so defaults are never silently substituted.
    """

    contract_id: str = Field(min_length=1, max_length=64)
    principal_amount: Decimal = Field(gt=Decimal("0"))
    annual_interest_rate: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    tenure_months: StrictInt = Field(ge=1, le=600)
    disbursement_date: date
    first_payment_date: date
    payment_frequency: PaymentFrequency
    currency: str = Field(min_length=3, max_length=3)
    day_count_convention: DayCountConvention
    rounding_policy: RoundingPolicySchema
    payment_allocation_order: PaymentAllocationOrder
    applicable_fees: list[ContractFeeCreateRequest]

    @field_validator("principal_amount", "annual_interest_rate", mode="after")
    @classmethod
    def ensure_finite_decimal(cls, value: Decimal) -> Decimal:
        """Reject NaN or Inf Decimal values."""
        if not value.is_finite():
            raise ValueError("Monetary and rate fields must be finite decimals.")
        return value


class ContractResponse(BaseModel):
    """Persisted fixed-rate loan contract response."""

    contract_id: str
    loan_type: str
    principal_amount: Decimal
    annual_interest_rate: Decimal
    tenure_months: int
    disbursement_date: date
    first_payment_date: date
    payment_frequency: PaymentFrequency
    currency: str
    calculation_policy: ContractPolicySnapshotResponse
    applicable_fees: list[ContractFeeResponse]
    created_at: datetime
    updated_at: datetime
