"""Unit tests for the pure Decimal amortisation calculation engine."""

from datetime import date
from decimal import Decimal
from fractions import Fraction
import json
from pathlib import Path

import pytest

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.core.exceptions import ContractValidationError, UnsupportedConventionError
from app.services.amortization import AmortizationService, add_months_preserving_anchor
from app.services.contract import LoanContract, PaymentFrequency, RoundingPolicy


def _load_synthetic_500k_contract() -> LoanContract:
    """Load the clearly labelled synthetic 500k / 10% / 36m verification fixture."""
    fixture_path = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "synthetic"
        / "synthetic_fixed_rate_loan_001.json"
    )
    raw = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert raw["metadata"]["dataset_type"] == "SYNTHETIC_GROUND_TRUTH"
    assert raw["metadata"]["is_real_bank_record"] is False

    c = raw["contract"]
    return LoanContract(
        contract_id=c["contract_id"],
        principal_amount=Decimal(c["principal_amount"]),
        annual_interest_rate=Decimal(c["annual_interest_rate"]),
        tenure_months=c["tenure_months"],
        disbursement_date=date.fromisoformat(c["disbursement_date"]),
        first_payment_date=date.fromisoformat(c["first_payment_date"]),
        payment_frequency=PaymentFrequency(c["payment_frequency"]),
        currency=c["currency"],
        day_count_convention=DayCountConvention(c["day_count_convention"]),
        rounding_policy=RoundingPolicy(
            rounding_mode=RoundingMode(c["rounding_policy"]["rounding_mode"]),
            monetary_precision=c["rounding_policy"]["monetary_precision"],
        ),
        payment_allocation_order=PaymentAllocationOrder(c["payment_allocation_order"]),
        applicable_fees=(),
    )


def _independent_exact_emi_oracle(
    principal: int,
    annual_rate: Fraction,
    tenure_months: int,
) -> Decimal:
    """Independent rational-arithmetic oracle using fractions.Fraction."""
    r = annual_rate / 12
    growth = (1 + r) ** tenure_months
    emi_fraction = Fraction(principal) * r * growth / (growth - 1)
    # Exact integer rounding half up:
    num = emi_fraction.numerator * 100
    den = emi_fraction.denominator
    quotient, remainder = divmod(num, den)
    if remainder * 2 >= den:
        quotient += 1
    return Decimal(quotient) / Decimal("100")


def test_synthetic_500k_10pct_36m_emi_and_schedule_invariants() -> None:
    """Independently verify synthetic INR 500,000 / 10% / 36-month amortisation."""
    contract = _load_synthetic_500k_contract()
    engine = AmortizationService()

    schedule = engine.build_expected_schedule(contract)

    # Independent mathematical verification via exact rational Fraction oracle
    oracle_emi = _independent_exact_emi_oracle(
        principal=500000,
        annual_rate=Fraction(1, 10),
        tenure_months=36,
    )
    assert oracle_emi == Decimal("16133.59")
    assert schedule.emi_amount == oracle_emi
    assert len(schedule.items) == 36

    # First instalment hand-checked: interest = 500000 * 0.10 / 12 = 4166.6666... -> 4166.67
    first = schedule.items[0]
    assert first.instalment_number == 1
    assert first.due_date == date(2026, 2, 1)
    assert first.opening_balance == Decimal("500000.00")
    assert first.interest_component == Decimal("4166.67")
    assert first.principal_component == Decimal("11966.92")
    assert first.scheduled_payment == Decimal("16133.59")
    assert first.closing_balance == Decimal("488033.08")
    assert first.rounding_adjustment == Decimal("0.00")

    # Progression and accounting identity across every row
    prev_closing = Decimal("500000.00")
    for idx, item in enumerate(schedule.items, start=1):
        assert item.instalment_number == idx
        assert item.opening_balance == prev_closing
        assert (
            item.opening_balance - item.principal_component == item.closing_balance
        )
        assert (
            item.principal_component + item.interest_component == item.scheduled_payment
        )
        assert isinstance(item.opening_balance, Decimal)
        assert isinstance(item.scheduled_payment, Decimal)
        assert isinstance(item.principal_component, Decimal)
        assert isinstance(item.interest_component, Decimal)
        assert isinstance(item.closing_balance, Decimal)
        prev_closing = item.closing_balance

    # Final instalment settles remaining balance completely and accounts for residual
    last = schedule.items[-1]
    assert last.instalment_number == 36
    assert last.due_date == date(2029, 1, 1)
    assert last.closing_balance == Decimal("0.00")
    assert last.principal_component == last.opening_balance
    assert last.rounding_adjustment == last.scheduled_payment - schedule.emi_amount
    assert schedule.final_instalment_adjustment == last.rounding_adjustment

    # Sum of principal components equals original principal exactly
    assert schedule.total_principal == Decimal("500000.00")
    assert schedule.total_principal + schedule.total_interest == schedule.total_payable


def test_zero_interest_loan_and_final_instalment_residual() -> None:
    """Verify zero-interest amortisation handles uneven division on final instalment."""
    contract = LoanContract(
        contract_id="SYNTH-ZERO-INT",
        principal_amount=Decimal("1000.00"),
        annual_interest_rate=Decimal("0.00"),
        tenure_months=3,
        disbursement_date=date(2026, 1, 1),
        first_payment_date=date(2026, 2, 1),
        payment_frequency=PaymentFrequency.MONTHLY,
        currency="INR",
        day_count_convention=DayCountConvention.EQUAL_MONTHLY,
        rounding_policy=RoundingPolicy(RoundingMode.ROUND_HALF_UP, 2),
        payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
        applicable_fees=(),
    )
    engine = AmortizationService()
    schedule = engine.build_expected_schedule(contract)

    assert schedule.emi_amount == Decimal("333.33")
    assert schedule.total_interest == Decimal("0.00")
    assert schedule.total_principal == Decimal("1000.00")
    assert schedule.total_payable == Decimal("1000.00")
    assert [item.scheduled_payment for item in schedule.items] == [
        Decimal("333.33"),
        Decimal("333.33"),
        Decimal("333.34"),
    ]
    assert schedule.final_instalment_adjustment == Decimal("0.01")
    assert schedule.items[-1].closing_balance == Decimal("0.00")


def test_payment_date_generation_preserves_month_end_anchor_and_leap_year() -> None:
    """Verify Jan 31 -> Feb 29 (leap) / Feb 28 (non-leap) -> Mar 31 anchor retention."""
    # Leap year 2024
    assert add_months_preserving_anchor(date(2024, 1, 31), 0) == date(2024, 1, 31)
    assert add_months_preserving_anchor(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert add_months_preserving_anchor(date(2024, 1, 31), 2) == date(2024, 3, 31)
    assert add_months_preserving_anchor(date(2024, 1, 31), 3) == date(2024, 4, 30)

    # Non-leap year 2025
    assert add_months_preserving_anchor(date(2025, 1, 31), 1) == date(2025, 2, 28)
    assert add_months_preserving_anchor(date(2025, 1, 31), 2) == date(2025, 3, 31)


@pytest.mark.parametrize(
    "unsupported_convention",
    [
        DayCountConvention.ACT_365,
        DayCountConvention.ACT_360,
        DayCountConvention.THIRTY_360,
    ],
)
def test_rejects_unimplemented_day_count_conventions_explicitly(
    unsupported_convention: DayCountConvention,
) -> None:
    """Ensure Phase 1 does NOT silently approximate ACT_365/ACT_360/30_360 as 1/12."""
    contract = LoanContract(
        contract_id=f"SYNTH-{unsupported_convention.value}",
        principal_amount=Decimal("100000.00"),
        annual_interest_rate=Decimal("0.10"),
        tenure_months=12,
        disbursement_date=date(2026, 1, 1),
        first_payment_date=date(2026, 2, 1),
        payment_frequency=PaymentFrequency.MONTHLY,
        currency="INR",
        day_count_convention=unsupported_convention,
        rounding_policy=RoundingPolicy(RoundingMode.ROUND_HALF_UP, 2),
        payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
        applicable_fees=(),
    )
    engine = AmortizationService()
    with pytest.raises(UnsupportedConventionError):
        engine.build_expected_schedule(contract)


def test_calculate_emi_rejects_python_float() -> None:
    """Verify calculate_emi rejects binary floats."""
    engine = AmortizationService()
    with pytest.raises(ContractValidationError):
        engine.calculate_emi(
            principal_amount=500000.0,  # type: ignore[arg-type]
            annual_interest_rate=Decimal("0.10"),
            tenure_months=36,
            rounding_policy=RoundingPolicy(RoundingMode.ROUND_HALF_UP, 2),
        )


def test_single_instalment_loan_amortisation() -> None:
    """Verify edge case where tenure_months == 1 settles principal + 1 month interest."""
    contract = LoanContract(
        contract_id="SYNTH-1M",
        principal_amount=Decimal("12000.00"),
        annual_interest_rate=Decimal("0.12"),
        tenure_months=1,
        disbursement_date=date(2026, 1, 1),
        first_payment_date=date(2026, 2, 1),
        payment_frequency=PaymentFrequency.MONTHLY,
        currency="INR",
        day_count_convention=DayCountConvention.EQUAL_MONTHLY,
        rounding_policy=RoundingPolicy(RoundingMode.ROUND_HALF_UP, 2),
        payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
        applicable_fees=(),
    )
    engine = AmortizationService()
    schedule = engine.build_expected_schedule(contract)

    assert len(schedule.items) == 1
    assert schedule.emi_amount == Decimal("12120.00")
    assert schedule.items[0].principal_component == Decimal("12000.00")
    assert schedule.items[0].interest_component == Decimal("120.00")
    assert schedule.items[0].closing_balance == Decimal("0.00")
    assert schedule.total_principal == Decimal("12000.00")
