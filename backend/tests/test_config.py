"""Tests for environment configuration, calculation policy, and Decimal helpers."""

from decimal import Decimal

from pydantic import ValidationError
import pytest

from app.core.config import (
    CalculationPolicySettings,
    DayCountConvention,
    PaymentAllocationOrder,
    RoundingMode,
    Settings,
)
from app.utils.decimal_math import quantize_money


def test_default_settings_and_calculation_policy() -> None:
    """Verify explicit default calculation policy uses Decimal tolerances."""
    settings = Settings(_env_file=None)
    policy = settings.to_calculation_policy()

    assert isinstance(policy, CalculationPolicySettings)
    assert policy.currency == "INR"
    assert policy.day_count_convention == DayCountConvention.ACT_365
    assert policy.rounding_mode == RoundingMode.ROUND_HALF_UP
    assert policy.monetary_precision == 2
    assert policy.payment_allocation_order == PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL
    assert isinstance(policy.amount_tolerance, Decimal)
    assert policy.amount_tolerance == Decimal("0.01")


def test_settings_rejects_blank_database_url() -> None:
    """Verify blank database_url raises a Pydantic validation error."""
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url="   ")


def test_settings_rejects_invalid_api_prefix() -> None:
    """Verify api_v1_prefix must begin with '/'."""
    with pytest.raises(ValidationError):
        Settings(_env_file=None, api_v1_prefix="api/v1")


def test_calculation_policy_rejects_invalid_currency_and_precision() -> None:
    """Verify currency format and precision bounds are strictly enforced."""
    with pytest.raises(ValidationError):
        CalculationPolicySettings(currency="IN1")

    with pytest.raises(ValidationError):
        CalculationPolicySettings(monetary_precision=7)

    with pytest.raises(ValidationError):
        CalculationPolicySettings(amount_tolerance=Decimal("-0.01"))


def test_quantize_money_requires_decimal() -> None:
    """Verify quantize_money enforces Decimal inputs and applies explicit rounding."""
    assert quantize_money(Decimal("123.455"), 2, RoundingMode.ROUND_HALF_UP) == Decimal(
        "123.46"
    )
    assert quantize_money(Decimal("123.455"), 2, RoundingMode.ROUND_HALF_EVEN) == Decimal(
        "123.46"
    )
    assert quantize_money(Decimal("123.445"), 2, RoundingMode.ROUND_HALF_EVEN) == Decimal(
        "123.44"
    )

    with pytest.raises(TypeError):
        quantize_money(123.45)  # type: ignore[arg-type]
