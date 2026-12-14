"""Unit tests for loan contract domain validation and Decimal enforcement."""

from datetime import date
from decimal import Decimal

import pytest

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.core.exceptions import ContractValidationError, UnsupportedConventionError
from app.services.contract import (
    ContractFee,
    ContractValidationService,
    FeeType,
    LoanContract,
    PaymentFrequency,
    RoundingPolicy,
)


def _valid_contract_kwargs() -> dict[str, object]:
    return {
        "contract_id": "SYNTH-VAL-001",
        "principal_amount": Decimal("500000.00"),
        "annual_interest_rate": Decimal("0.10"),
        "tenure_months": 36,
        "disbursement_date": date(2026, 1, 1),
        "first_payment_date": date(2026, 2, 1),
        "payment_frequency": PaymentFrequency.MONTHLY,
        "currency": "INR",
        "day_count_convention": DayCountConvention.EQUAL_MONTHLY,
        "rounding_mode": RoundingMode.ROUND_HALF_UP,
        "monetary_precision": 2,
        "payment_allocation_order": PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
        "applicable_fees": (),
    }


def test_build_valid_contract_with_explicit_fee() -> None:
    """Verify valid contract and matching-currency fee construct cleanly."""
    service = ContractValidationService()
    fee = service.build_fee(
        fee_code="PROC_01",
        fee_type=FeeType.PROCESSING_FEE,
        amount=Decimal("2500.00"),
        currency="inr",
        description="Synthetic origination fee",
    )
    kwargs = _valid_contract_kwargs()
    kwargs["applicable_fees"] = (fee,)
    contract = service.build_validated_contract(**kwargs)  # type: ignore[arg-type]

    assert contract.contract_id == "SYNTH-VAL-001"
    assert contract.currency == "INR"
    assert len(contract.applicable_fees) == 1
    assert contract.applicable_fees[0].amount == Decimal("2500.00")


@pytest.mark.parametrize(
    "bad_principal",
    [Decimal("0.00"), Decimal("-100.00"), 500000.0, Decimal("500000.123")],
)
def test_rejects_invalid_principal(bad_principal: object) -> None:
    """Reject zero, negative, float, and over-precision principal amounts."""
    service = ContractValidationService()
    kwargs = _valid_contract_kwargs()
    kwargs["principal_amount"] = bad_principal
    with pytest.raises(ContractValidationError):
        service.build_validated_contract(**kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_rate",
    [Decimal("-0.01"), Decimal("1.05"), 0.10],
)
def test_rejects_invalid_interest_rate(bad_rate: object) -> None:
    """Reject negative, >100%, and float interest rates."""
    service = ContractValidationService()
    kwargs = _valid_contract_kwargs()
    kwargs["annual_interest_rate"] = bad_rate
    with pytest.raises(ContractValidationError):
        service.build_validated_contract(**kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_tenure", [0, -12, 601, True])
def test_rejects_invalid_tenure(bad_tenure: object) -> None:
    """Reject non-positive, oversized, or boolean tenures."""
    service = ContractValidationService()
    kwargs = _valid_contract_kwargs()
    kwargs["tenure_months"] = bad_tenure
    with pytest.raises(ContractValidationError):
        service.build_validated_contract(**kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("disbursement", "first_payment"),
    [
        (date(2026, 2, 1), date(2026, 2, 1)),
        (date(2026, 2, 10), date(2026, 2, 1)),
        (date(2026, 1, 1), date(2027, 6, 1)),
    ],
)
def test_rejects_inconsistent_contractual_dates(
    disbursement: date,
    first_payment: date,
) -> None:
    """Reject first_payment_date on/before disbursement_date or > 366 days later."""
    service = ContractValidationService()
    kwargs = _valid_contract_kwargs()
    kwargs["disbursement_date"] = disbursement
    kwargs["first_payment_date"] = first_payment
    with pytest.raises(ContractValidationError):
        service.build_validated_contract(**kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_frequency",
    [PaymentFrequency.WEEKLY, PaymentFrequency.QUARTERLY, "BIWEEKLY"],
)
def test_rejects_unsupported_payment_frequency(bad_frequency: object) -> None:
    """Explicitly reject unsupported payment frequencies rather than defaulting."""
    service = ContractValidationService()
    kwargs = _valid_contract_kwargs()
    kwargs["payment_frequency"] = bad_frequency
    with pytest.raises(UnsupportedConventionError):
        service.build_validated_contract(**kwargs)  # type: ignore[arg-type]


def test_rejects_mismatched_fee_currency_and_duplicate_fee_code() -> None:
    """Reject fees whose currency differs from contract or whose fee_code repeats."""
    with pytest.raises(ContractValidationError):
        LoanContract(
            contract_id="SYNTH-FEE-ERR",
            principal_amount=Decimal("100000.00"),
            annual_interest_rate=Decimal("0.08"),
            tenure_months=12,
            disbursement_date=date(2026, 1, 1),
            first_payment_date=date(2026, 2, 1),
            payment_frequency=PaymentFrequency.MONTHLY,
            currency="INR",
            day_count_convention=DayCountConvention.EQUAL_MONTHLY,
            rounding_policy=RoundingPolicy(RoundingMode.ROUND_HALF_UP, 2),
            payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
            applicable_fees=(
                ContractFee("F1", FeeType.PROCESSING_FEE, Decimal("100.00"), "USD"),
            ),
        )

    with pytest.raises(ContractValidationError):
        LoanContract(
            contract_id="SYNTH-FEE-DUP",
            principal_amount=Decimal("100000.00"),
            annual_interest_rate=Decimal("0.08"),
            tenure_months=12,
            disbursement_date=date(2026, 1, 1),
            first_payment_date=date(2026, 2, 1),
            payment_frequency=PaymentFrequency.MONTHLY,
            currency="INR",
            day_count_convention=DayCountConvention.EQUAL_MONTHLY,
            rounding_policy=RoundingPolicy(RoundingMode.ROUND_HALF_UP, 2),
            payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
            applicable_fees=(
                ContractFee("F1", FeeType.PROCESSING_FEE, Decimal("100.00"), "INR"),
                ContractFee("F1", FeeType.OTHER_FEE, Decimal("50.00"), "INR"),
            ),
        )
