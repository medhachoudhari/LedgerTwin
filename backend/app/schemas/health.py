"""Pydantic v2 response schemas for application health and policy inspection."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode


class CalculationPolicyResponse(BaseModel):
    """Public representation of active default calculation policy settings."""

    model_config = ConfigDict(from_attributes=True)

    currency: str
    day_count_convention: DayCountConvention
    rounding_mode: RoundingMode
    monetary_precision: int
    payment_allocation_order: PaymentAllocationOrder
    grace_period_days: int
    amount_tolerance: Decimal
    date_tolerance_days: int


class HealthResponse(BaseModel):
    """Health check response payload."""

    status: Literal["ok", "degraded"]
    app_name: str
    app_env: str
    version: str
    database_connected: bool
    supported_initial_loan_type: str
    default_calculation_policy: CalculationPolicyResponse
