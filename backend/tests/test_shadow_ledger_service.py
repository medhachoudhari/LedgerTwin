"""Unit tests for the pure, independent Shadow Ledger generation engine."""

from datetime import date
from decimal import Decimal
import json
from pathlib import Path

import pytest

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.core.exceptions import UnsupportedConventionError
from app.services.contract import (
    ContractFee,
    FeeType,
    LoanContract,
    PaymentFrequency,
    RoundingPolicy,
)
from app.services.shadow_ledger import ShadowEventType, ShadowLedgerService


def _load_synthetic_500k_contract() -> LoanContract:
    fixture_path = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "synthetic"
        / "synthetic_fixed_rate_loan_001.json"
    )
    c = json.loads(fixture_path.read_text(encoding="utf-8"))["contract"]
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


def test_shadow_ledger_synthetic_500k_36m_events_and_balances() -> None:
    """Verify full Shadow Ledger event sequence, components, and balance invariants."""
    contract = _load_synthetic_500k_contract()
    service = ShadowLedgerService()

    run = service.generate_shadow_ledger(contract, schedule_run_id=7)

    # 1 DISBURSEMENT + 36 SCHEDULED_EMI = 37 events
    assert run.total_events == 37
    assert len(run.events) == 37
    assert run.emi_amount == Decimal("16133.59")
    assert run.total_expected_principal == Decimal("500000.00")
    assert run.total_expected_fees == Decimal("0.00")

    disb = run.events[0]
    assert disb.event_sequence == 1
    assert disb.event_type == ShadowEventType.DISBURSEMENT
    assert disb.event_date == date(2026, 1, 1)
    assert disb.expected_amount == Decimal("500000.00")
    assert disb.principal_component == Decimal("500000.00")
    assert disb.interest_component is None
    assert disb.opening_principal_balance == Decimal("0.00")
    assert disb.closing_principal_balance == Decimal("500000.00")
    assert disb.schedule_reference == "DISBURSEMENT"

    emi_events = [e for e in run.events if e.event_type == ShadowEventType.SCHEDULED_EMI]
    assert len(emi_events) == 36
    assert emi_events[0].schedule_reference == "RUN-7:INST-001"
    assert emi_events[0].opening_principal_balance == Decimal("500000.00")
    assert emi_events[0].interest_component == Decimal("4166.67")
    assert emi_events[0].principal_component == Decimal("11966.92")
    assert emi_events[0].closing_principal_balance == Decimal("488033.08")

    # Accounting identity across all EMI events
    prev_bal = Decimal("500000.00")
    for ev in emi_events:
        assert isinstance(ev.expected_amount, Decimal)
        assert ev.opening_principal_balance == prev_bal
        assert ev.principal_component is not None and ev.interest_component is not None
        assert ev.principal_component + ev.interest_component == ev.expected_amount
        assert (
            ev.opening_principal_balance - ev.principal_component
            == ev.closing_principal_balance
        )
        prev_bal = ev.closing_principal_balance

    final_ev = emi_events[-1]
    assert final_ev.instalment_number == 36
    assert final_ev.closing_principal_balance == Decimal("0.00")
    assert final_ev.rounding_adjustment == run.final_instalment_adjustment


def test_shadow_ledger_includes_processing_fee_and_excludes_contingent_fees() -> None:
    """Emit unconditional PROCESSING_FEE events only; never invent contingent fees."""
    contract = LoanContract(
        contract_id="SYNTH-FEE-LEDGER",
        principal_amount=Decimal("100000.00"),
        annual_interest_rate=Decimal("0.12"),
        tenure_months=6,
        disbursement_date=date(2026, 1, 15),
        first_payment_date=date(2026, 2, 15),
        payment_frequency=PaymentFrequency.MONTHLY,
        currency="INR",
        day_count_convention=DayCountConvention.EQUAL_MONTHLY,
        rounding_policy=RoundingPolicy(RoundingMode.ROUND_HALF_UP, 2),
        payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
        applicable_fees=(
            ContractFee("ORIG-01", FeeType.PROCESSING_FEE, Decimal("1500.00"), "INR"),
            ContractFee("LATE-01", FeeType.LATE_PAYMENT_FEE, Decimal("500.00"), "INR"),
            ContractFee("BNC-01", FeeType.BOUNCE_FEE, Decimal("350.00"), "INR"),
        ),
    )
    service = ShadowLedgerService()
    run = service.generate_shadow_ledger(contract)

    # 1 DISBURSEMENT + 1 PROCESSING_FEE + 6 SCHEDULED_EMI = 8 events
    assert run.total_events == 8
    fee_events = [e for e in run.events if e.event_type == ShadowEventType.CONTRACTUAL_FEE]
    assert len(fee_events) == 1
    assert fee_events[0].fee_code == "ORIG-01"
    assert fee_events[0].expected_amount == Decimal("1500.00")
    assert fee_events[0].principal_component is None
    assert fee_events[0].interest_component is None
    assert fee_events[0].opening_principal_balance == Decimal("100000.00")
    assert fee_events[0].closing_principal_balance == Decimal("100000.00")
    assert run.total_expected_fees == Decimal("1500.00")
    assert run.total_expected_payable == run.total_expected_principal + run.total_expected_interest + Decimal("1500.00")


def test_shadow_ledger_zero_interest_and_month_end_anchors() -> None:
    """Verify zero-interest amortisation and Jan 31 -> Feb 29 -> Mar 31 -> Apr 30 dates."""
    contract = LoanContract(
        contract_id="SYNTH-ZERO-MONTHEND",
        principal_amount=Decimal("1000.00"),
        annual_interest_rate=Decimal("0.00"),
        tenure_months=3,
        disbursement_date=date(2024, 1, 15),
        first_payment_date=date(2024, 1, 31),
        payment_frequency=PaymentFrequency.MONTHLY,
        currency="INR",
        day_count_convention=DayCountConvention.EQUAL_MONTHLY,
        rounding_policy=RoundingPolicy(RoundingMode.ROUND_HALF_UP, 2),
        payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
        applicable_fees=(),
    )
    service = ShadowLedgerService()
    run = service.generate_shadow_ledger(contract)

    emi_events = [e for e in run.events if e.event_type == ShadowEventType.SCHEDULED_EMI]
    assert [e.event_date for e in emi_events] == [
        date(2024, 1, 31),
        date(2024, 2, 29),
        date(2024, 3, 31),
    ]
    assert [e.expected_amount for e in emi_events] == [
        Decimal("333.33"),
        Decimal("333.33"),
        Decimal("333.34"),
    ]
    assert all(e.interest_component == Decimal("0.00") for e in emi_events)
    assert run.total_expected_interest == Decimal("0.00")
    assert run.total_expected_principal == Decimal("1000.00")
    assert run.final_instalment_adjustment == Decimal("0.01")
    assert emi_events[-1].closing_principal_balance == Decimal("0.00")


def test_shadow_ledger_respects_rounding_mode_and_reproducibility() -> None:
    """Verify rounding policy affects calculations and identical inputs are reproducible."""
    base_kwargs = {
        "contract_id": "SYNTH-RND",
        "principal_amount": Decimal("10000.00"),
        "annual_interest_rate": Decimal("0.10"),
        "tenure_months": 7,
        "disbursement_date": date(2026, 1, 1),
        "first_payment_date": date(2026, 2, 1),
        "payment_frequency": PaymentFrequency.MONTHLY,
        "currency": "INR",
        "day_count_convention": DayCountConvention.EQUAL_MONTHLY,
        "payment_allocation_order": PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
        "applicable_fees": (),
    }
    c_up = LoanContract(
        **base_kwargs,  # type: ignore[arg-type]
        rounding_policy=RoundingPolicy(RoundingMode.ROUND_UP, 2),
    )
    c_down = LoanContract(
        **base_kwargs,  # type: ignore[arg-type]
        rounding_policy=RoundingPolicy(RoundingMode.ROUND_DOWN, 2),
    )
    service = ShadowLedgerService()

    run_up_1 = service.generate_shadow_ledger(c_up)
    run_up_2 = service.generate_shadow_ledger(c_up)
    run_down = service.generate_shadow_ledger(c_down)

    assert run_up_1.emi_amount > run_down.emi_amount
    assert run_up_1.contract_snapshot_hash == run_up_2.contract_snapshot_hash
    assert [e.expected_amount for e in run_up_1.events] == [
        e.expected_amount for e in run_up_2.events
    ]
    assert run_up_1.total_expected_principal == Decimal("10000.00")
    assert run_down.total_expected_principal == Decimal("10000.00")


@pytest.mark.parametrize(
    "unsupported_conv",
    [DayCountConvention.ACT_365, DayCountConvention.ACT_360, DayCountConvention.THIRTY_360],
)
def test_shadow_ledger_rejects_unsupported_day_count_conventions(
    unsupported_conv: DayCountConvention,
) -> None:
    """Ensure ShadowLedgerService explicitly rejects unimplemented day-count rules."""
    contract = LoanContract(
        contract_id=f"SYNTH-UNSUP-{unsupported_conv.value}",
        principal_amount=Decimal("100000.00"),
        annual_interest_rate=Decimal("0.10"),
        tenure_months=12,
        disbursement_date=date(2026, 1, 1),
        first_payment_date=date(2026, 2, 1),
        payment_frequency=PaymentFrequency.MONTHLY,
        currency="INR",
        day_count_convention=unsupported_conv,
        rounding_policy=RoundingPolicy(RoundingMode.ROUND_HALF_UP, 2),
        payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
        applicable_fees=(),
    )
    service = ShadowLedgerService()
    with pytest.raises(UnsupportedConventionError):
        service.generate_shadow_ledger(contract)
