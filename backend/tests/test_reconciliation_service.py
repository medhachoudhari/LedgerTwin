"""Unit tests for Phase 4 Stage 3 dynamic running-balance reconstruction."""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.core.exceptions import ReconciliationError
from app.services.audit import AuditStage
from app.services.contract import (
    ContractFee,
    FeeType,
    LoanContract,
    PaymentFrequency,
    RoundingPolicy,
)
from app.services.matching import MatchStatus
from app.services.reconciliation import (
    AmbiguousReversalPolicy,
    BalancePointSource,
    DisbursementReconciliationMode,
    ExcessPaymentHandling,
    PrincipalAdjustmentMode,
    ProcessingFeeTreatment,
    ReconciliationPolicyConfig,
    ReconciliationService,
    ReconciliationStatus,
)
from app.services.shadow_ledger import ShadowLedgerRun, ShadowLedgerService
from app.services.transactions import PostedTransaction, TransactionType


def _make_contract(
    *,
    contract_id: str = "SYNTH-FIXED-INR-500K-36M",
    principal: Decimal = Decimal("500000.00"),
    annual_rate: Decimal = Decimal("0.10"),
    tenure_months: int = 36,
    allocation_order: PaymentAllocationOrder = (
        PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL
    ),
    fees: tuple[ContractFee, ...] = (),
) -> LoanContract:
    return LoanContract(
        contract_id=contract_id,
        principal_amount=principal,
        annual_interest_rate=annual_rate,
        tenure_months=tenure_months,
        disbursement_date=date(2026, 1, 1),
        first_payment_date=date(2026, 2, 1),
        payment_frequency=PaymentFrequency.MONTHLY,
        currency="INR",
        day_count_convention=DayCountConvention.EQUAL_MONTHLY,
        rounding_policy=RoundingPolicy(RoundingMode.ROUND_HALF_UP, 2),
        payment_allocation_order=allocation_order,
        applicable_fees=fees,
    )


def _make_policy(
    *,
    allocation_order: PaymentAllocationOrder = (
        PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL
    ),
    grace_period_days: int = 0,
    amount_tolerance: Decimal = Decimal("0.01"),
    date_tolerance_days: int = 0,
    disbursement_mode: DisbursementReconciliationMode = (
        DisbursementReconciliationMode.ASSUMED_DISBURSED_ON_CONTRACT_DATE
    ),
    processing_fee_treatment: ProcessingFeeTreatment = (
        ProcessingFeeTreatment.NOT_IN_STATEMENT_SCOPE
    ),
    excess_payment_handling: ExcessPaymentHandling = (
        ExcessPaymentHandling.HOLD_UNALLOCATED
    ),
    ambiguous_reversal_policy: AmbiguousReversalPolicy = (
        AmbiguousReversalPolicy.FLAG_AMBIGUOUS_FOR_REVIEW
    ),
    principal_adjustment_mode: PrincipalAdjustmentMode = (
        PrincipalAdjustmentMode.FLAG_FOR_REVIEW
    ),
) -> ReconciliationPolicyConfig:
    return ReconciliationPolicyConfig(
        currency="INR",
        day_count_convention=DayCountConvention.EQUAL_MONTHLY,
        rounding_mode=RoundingMode.ROUND_HALF_UP,
        monetary_precision=2,
        payment_allocation_order=allocation_order,
        grace_period_days=grace_period_days,
        amount_tolerance=amount_tolerance,
        date_tolerance_days=date_tolerance_days,
        disbursement_mode=disbursement_mode,
        processing_fee_treatment=processing_fee_treatment,
        excess_payment_handling=excess_payment_handling,
        ambiguous_reversal_policy=ambiguous_reversal_policy,
        principal_adjustment_mode=principal_adjustment_mode,
    )


def _make_tx(
    uid: str,
    txn_date: date,
    txn_type: TransactionType,
    amount: Decimal,
    *,
    contract_id: str = "SYNTH-FIXED-INR-500K-36M",
    value_date: date | None = None,
    external_reference: str | None = None,
    row_num: int = 2,
) -> PostedTransaction:
    return PostedTransaction(
        transaction_id=uid,
        contract_id=contract_id,
        external_reference=external_reference,
        transaction_date=txn_date,
        value_date=value_date,
        transaction_type=txn_type,
        amount=amount,
        currency="INR",
        description="Synthetic reconciliation test tx",
        source_file="synthetic_recon_test.csv",
        source_row_number=row_num,
        ingestion_batch_id="BATCH-RECON-TEST",
        row_fingerprint=f"fp-{uid}",
        created_at=datetime.now(timezone.utc),
    )


def _shadow(contract: LoanContract) -> ShadowLedgerRun:
    return ShadowLedgerService().generate_shadow_ledger(contract)


def test_exact_3_instalments_reconciles_cleanly() -> None:
    """Exact EMI payments across first 3 due dates produce zero variance and RECONCILED_CLEAN."""
    contract = _make_contract(tenure_months=36)
    shadow = _shadow(contract)
    policy = _make_policy()
    txs = [
        _make_tx("TX-1", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("16133.59"), row_num=2),
        _make_tx("TX-2", date(2026, 3, 1), TransactionType.PAYMENT, Decimal("16133.59"), row_num=3),
        _make_tx("TX-3", date(2026, 4, 1), TransactionType.PAYMENT, Decimal("16133.59"), row_num=4),
    ]

    result = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=txs,
        policy=policy,
        as_of_date=date(2026, 4, 1),
    )

    assert result.status == ReconciliationStatus.RECONCILED_CLEAN
    assert result.expected_closing_balance == Decimal("463799.23")
    assert result.reconstructed_closing_balance == Decimal("463799.23")
    assert result.balance_difference == Decimal("0.00")
    last_pt = result.balance_points[-1]
    assert last_pt.unapplied_credit == Decimal("0.00")
    assert last_pt.advance_instalment_reserve == Decimal("0.00")
    assert last_pt.unreconciled_reversal_debit == Decimal("0.00")
    assert last_pt.unreconciled_refund_debit == Decimal("0.00")
    assert last_pt.interest_due == Decimal("0.00")
    assert last_pt.fee_due == Decimal("0.00")
    assert len(result.interest_comparisons) == 3
    for comp in result.interest_comparisons:
        assert comp.interest_delta == Decimal("0.00")
    assert any(
        log.stage == AuditStage.DYNAMIC_BALANCE_REPLAY for log in result.audit_logs
    )


def test_full_36_month_schedule_reconciles_to_zero_closing_balance() -> None:
    """Paying all 36 Shadow Ledger scheduled EMIs reconstructs exact 0.00 closing balance."""
    contract = _make_contract(tenure_months=36)
    shadow = _shadow(contract)
    policy = _make_policy()
    emi_events = [
        ev for ev in shadow.events if ev.event_type.value == "SCHEDULED_EMI"
    ]
    txs = [
        _make_tx(
            f"TX-{idx}",
            ev.event_date,
            TransactionType.PAYMENT,
            ev.expected_amount,
            row_num=idx + 1,
        )
        for idx, ev in enumerate(emi_events, start=1)
    ]

    result = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=txs,
        policy=policy,
        as_of_date=date(2029, 1, 1),
    )

    assert result.status == ReconciliationStatus.RECONCILED_CLEAN
    assert result.expected_closing_balance == Decimal("0.00")
    assert result.reconstructed_closing_balance == Decimal("0.00")
    assert result.balance_difference == Decimal("0.00")
    assert all(c.interest_delta == Decimal("0.00") for c in result.interest_comparisons)


def test_partial_payment_increases_next_month_interest_and_principal() -> None:
    """Worked Example 4.C/5: Partial ₹10,000 on 2026-02-01 leaves ₹494,166.67 principal and +₹51.12 interest."""
    contract = _make_contract(tenure_months=36)
    shadow = _shadow(contract)
    policy = _make_policy()
    txs = [
        _make_tx("TX-1", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("10000.00"), row_num=2),
        _make_tx("TX-2", date(2026, 3, 1), TransactionType.PAYMENT, Decimal("16133.59"), row_num=3),
    ]

    result = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=txs,
        policy=policy,
        as_of_date=date(2026, 3, 1),
    )

    assert result.status == ReconciliationStatus.RECONCILED_WITH_EXCEPTIONS

    # Check Feb 1 post-payment checkpoint
    feb1_pay_pt = next(
        pt
        for pt in result.balance_points
        if pt.event_date == date(2026, 2, 1)
        and pt.source_kind == BalancePointSource.POSTED_TX
    )
    assert feb1_pay_pt.reconstructed_principal_balance == Decimal("494166.67")
    assert feb1_pay_pt.expected_principal_balance == Decimal("488033.08")
    assert feb1_pay_pt.interest_due == Decimal("0.00")

    # Check Mar 1 interest accrual comparison: 494166.67 * 0.10 / 12 = 4118.06 vs 4066.94
    assert len(result.interest_comparisons) == 2
    mar_comp = result.interest_comparisons[1]
    assert mar_comp.due_date == date(2026, 3, 1)
    assert mar_comp.shadow_interest == Decimal("4066.94")
    assert mar_comp.opening_actual_principal == Decimal("494166.67")
    assert mar_comp.dynamic_interest == Decimal("4118.06")
    assert mar_comp.interest_delta == Decimal("51.12")

    # After Mar 1 EMI of 16,133.59: 4118.06 interest paid, 12015.53 principal paid -> 482151.14
    assert result.expected_closing_balance == Decimal("475966.43")
    assert result.reconstructed_closing_balance == Decimal("482151.14")
    assert result.balance_difference == Decimal("6184.71")


def test_late_payment_same_month_vs_crossing_next_due_date() -> None:
    """Worked Example (Section 5 Late Payment): Same-month delay causes 0 delta; crossing Mar 1 causes +99.73."""
    contract = _make_contract(tenure_months=36)
    shadow = _shadow(contract)
    policy = _make_policy()

    # Case A: Late within same billing month (2026-02-15) -> principal reduced before Mar 1
    res_same_month = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx("TX-A1", date(2026, 2, 15), TransactionType.PAYMENT, Decimal("16133.59"), row_num=2),
            _make_tx("TX-A2", date(2026, 3, 1), TransactionType.PAYMENT, Decimal("16133.59"), row_num=3),
        ],
        policy=policy,
        as_of_date=date(2026, 3, 1),
    )
    assert res_same_month.interest_comparisons[1].dynamic_interest == Decimal("4066.94")
    assert res_same_month.interest_comparisons[1].interest_delta == Decimal("0.00")
    assert res_same_month.reconstructed_closing_balance == Decimal("475966.43")

    # Case B: Late crossing Mar 1 (paid 2026-03-05, no payment on Feb 1 or Mar 1)
    res_cross_due = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx("TX-B1", date(2026, 3, 5), TransactionType.PAYMENT, Decimal("16133.59"), row_num=2),
        ],
        policy=policy,
        as_of_date=date(2026, 3, 5),
    )
    # On Mar 1 principal was still 500,000.00 -> Mar 1 interest = 4166.67 (+99.73 delta)
    mar_comp = res_cross_due.interest_comparisons[1]
    assert mar_comp.opening_actual_principal == Decimal("500000.00")
    assert mar_comp.dynamic_interest == Decimal("4166.67")
    assert mar_comp.interest_delta == Decimal("99.73")

    # Cumulative interest due before Mar 5 payment = 4166.67 + 4166.67 = 8333.34
    # Payment 16133.59 clears 8333.34 interest, remaining 7800.25 reduces principal -> 492199.75
    assert res_cross_due.reconstructed_closing_balance == Decimal("492199.75")
    assert res_cross_due.balance_points[-1].interest_due == Decimal("0.00")


def test_arrears_catchup_lump_sum_on_next_due_date_accrues_before_payment() -> None:
    """Worked Example (Same-day Accrual Before Payment): Missing Feb 1, paying ₹32,267.18 on Mar 1."""
    contract = _make_contract(tenure_months=36)
    shadow = _shadow(contract)
    policy = _make_policy()

    result = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx("TX-LUMP", date(2026, 3, 1), TransactionType.PAYMENT, Decimal("32267.18"), row_num=2),
        ],
        policy=policy,
        as_of_date=date(2026, 3, 1),
    )

    # Same-day order: SHADOW_ACCRUAL on Mar 1 accrues 4166.67 on 500,000 before payment clears 8333.34 int
    mar_comp = result.interest_comparisons[1]
    assert mar_comp.dynamic_interest == Decimal("4166.67")
    assert mar_comp.interest_delta == Decimal("99.73")
    assert result.reconstructed_closing_balance == Decimal("476066.16")
    assert result.expected_closing_balance == Decimal("475966.43")
    assert result.balance_difference == Decimal("99.73")


def test_excess_payment_all_three_modes_and_no_future_interest_recognition() -> None:
    """Worked Example 2: ₹35,000 payment on 2026-02-01 across HOLD_UNALLOCATED, PRINCIPAL_CURTAILMENT, ADVANCE_RESERVE."""
    contract = _make_contract(tenure_months=36)
    shadow = _shadow(contract)
    tx_overpay = [
        _make_tx("TX-EXC", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("35000.00"), row_num=2),
    ]

    # Mode A (mandatory default): HOLD_UNALLOCATED
    res_hold = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=tx_overpay,
        policy=_make_policy(excess_payment_handling=ExcessPaymentHandling.HOLD_UNALLOCATED),
        as_of_date=date(2026, 2, 1),
    )
    assert res_hold.reconstructed_closing_balance == Decimal("488033.08")
    assert res_hold.balance_points[-1].unapplied_credit == Decimal("18866.41")
    assert res_hold.balance_points[-1].advance_instalment_reserve == Decimal("0.00")
    assert len(res_hold.interest_comparisons) == 1  # No future interest recognized!

    # Mode B: PRINCIPAL_CURTAILMENT
    res_curtail = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=tx_overpay,
        policy=_make_policy(excess_payment_handling=ExcessPaymentHandling.PRINCIPAL_CURTAILMENT),
        as_of_date=date(2026, 3, 1),
    )
    feb_pt = next(
        pt
        for pt in res_curtail.balance_points
        if pt.event_date == date(2026, 2, 1)
        and pt.source_kind == BalancePointSource.POSTED_TX
    )
    assert feb_pt.reconstructed_principal_balance == Decimal("469166.67")
    assert res_curtail.balance_points[-1].unapplied_credit == Decimal("0.00")
    # Mar 1 dynamic interest = 469166.67 * 0.10 / 12 = 3909.72
    assert res_curtail.interest_comparisons[1].dynamic_interest == Decimal("3909.72")
    assert res_curtail.interest_comparisons[1].interest_delta == Decimal("-157.22")

    # Mode C: ADVANCE_INSTALMENT_RESERVE across Feb 1, Mar 1, Apr 1
    policy_adv = _make_policy(
        excess_payment_handling=ExcessPaymentHandling.ADVANCE_INSTALMENT_RESERVE
    )
    res_adv_feb = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=tx_overpay,
        policy=policy_adv,
        as_of_date=date(2026, 2, 1),
    )
    assert res_adv_feb.reconstructed_closing_balance == Decimal("488033.08")
    assert res_adv_feb.balance_points[-1].advance_instalment_reserve == Decimal("18866.41")
    assert len(res_adv_feb.interest_comparisons) == 1  # No unearned future interest!

    res_adv_mar = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=tx_overpay,
        policy=policy_adv,
        as_of_date=date(2026, 3, 1),
    )
    assert res_adv_mar.reconstructed_closing_balance == Decimal("475966.43")
    assert res_adv_mar.balance_points[-1].advance_instalment_reserve == Decimal("2732.82")

    res_adv_apr = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=tx_overpay,
        policy=policy_adv,
        as_of_date=date(2026, 4, 1),
    )
    # Apr 1 accrues 3966.39 interest; remaining reserve 2732.82 covers 2732.82 -> 1233.57 interest due
    assert res_adv_apr.balance_points[-1].advance_instalment_reserve == Decimal("0.00")
    assert res_adv_apr.reconstructed_closing_balance == Decimal("475966.43")
    assert res_adv_apr.balance_points[-1].interest_due == Decimal("1233.57")


def test_linked_reversal_restores_exact_buckets_and_orphan_reversal_isolates_debit() -> None:
    """Linked reversal restores exact interest+principal; orphan/ambiguous reversal isolates debit."""
    contract = _make_contract(tenure_months=36)
    shadow = _shadow(contract)
    policy = _make_policy()

    # Linked reversal of Feb 1 EMI on 2026-02-05
    res_linked = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx(
                "TX-PAY",
                date(2026, 2, 1),
                TransactionType.PAYMENT,
                Decimal("16133.59"),
                external_reference="UTR-100",
                row_num=2,
            ),
            _make_tx(
                "TX-REV",
                date(2026, 2, 5),
                TransactionType.REVERSAL,
                Decimal("16133.59"),
                external_reference="UTR-100",
                row_num=3,
            ),
        ],
        policy=policy,
        as_of_date=date(2026, 2, 5),
    )
    assert res_linked.reconstructed_closing_balance == Decimal("500000.00")
    assert res_linked.balance_points[-1].interest_due == Decimal("4166.67")
    assert res_linked.balance_points[-1].unreconciled_reversal_debit == Decimal("0.00")

    # Orphan reversal (no matching original payment)
    res_orphan = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx(
                "TX-ORPHAN-REV",
                date(2026, 2, 5),
                TransactionType.REVERSAL,
                Decimal("5000.00"),
                external_reference="NO-SUCH-UTR",
                row_num=2,
            ),
        ],
        policy=policy,
        as_of_date=date(2026, 2, 5),
    )
    assert res_orphan.balance_points[-1].unreconciled_reversal_debit == Decimal("5000.00")
    assert res_orphan.reconstructed_closing_balance == Decimal("500000.00")

    # Ambiguous reversal (two identical candidate payments, no unique ref) -> isolated under FLAG_AMBIGUOUS_FOR_REVIEW
    res_ambig = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx("TX-P1", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("8000.00"), row_num=2),
            _make_tx("TX-P2", date(2026, 2, 2), TransactionType.PAYMENT, Decimal("8000.00"), row_num=3),
            _make_tx("TX-AREV", date(2026, 2, 4), TransactionType.REVERSAL, Decimal("8000.00"), row_num=4),
        ],
        policy=policy,
        as_of_date=date(2026, 2, 5),
    )
    assert res_ambig.balance_points[-1].unreconciled_reversal_debit == Decimal("8000.00")


def test_refund_three_cases_unapplied_overpayment_and_unmatched() -> None:
    """Refund Case 1 draws unapplied credit, Case 2 restores curtailed principal, Case 3 creates unreconciled debit."""
    contract = _make_contract(tenure_months=36)
    shadow = _shadow(contract)

    # Case 1: Overpay 20,000 under HOLD_UNALLOCATED -> unapplied credit 3,866.41; refund 3,866.41
    res_c1 = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx(
                "TX-OVER",
                date(2026, 2, 1),
                TransactionType.PAYMENT,
                Decimal("20000.00"),
                external_reference="UTR-OV1",
                row_num=2,
            ),
            _make_tx(
                "TX-REF1",
                date(2026, 2, 3),
                TransactionType.REFUND,
                Decimal("3866.41"),
                external_reference="UTR-OV1",
                row_num=3,
            ),
        ],
        policy=_make_policy(excess_payment_handling=ExcessPaymentHandling.HOLD_UNALLOCATED),
        as_of_date=date(2026, 2, 5),
    )
    assert res_c1.balance_points[-1].unapplied_credit == Decimal("0.00")
    assert res_c1.reconstructed_closing_balance == Decimal("488033.08")
    assert res_c1.balance_points[-1].unreconciled_refund_debit == Decimal("0.00")

    # Case 2: Overpay 20,000 under PRINCIPAL_CURTAILMENT -> principal 484,166.67; refund 3,866.41 restores to 488,033.08
    res_c2 = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx(
                "TX-OVER2",
                date(2026, 2, 1),
                TransactionType.PAYMENT,
                Decimal("20000.00"),
                external_reference="UTR-OV2",
                row_num=2,
            ),
            _make_tx(
                "TX-REF2",
                date(2026, 2, 3),
                TransactionType.REFUND,
                Decimal("3866.41"),
                external_reference="UTR-OV2",
                row_num=3,
            ),
        ],
        policy=_make_policy(excess_payment_handling=ExcessPaymentHandling.PRINCIPAL_CURTAILMENT),
        as_of_date=date(2026, 2, 5),
    )
    assert res_c2.reconstructed_closing_balance == Decimal("488033.08")
    assert res_c2.balance_points[-1].unreconciled_refund_debit == Decimal("0.00")

    # Case 3: Unmatched / over-refund isolates debit cleanly
    res_c3 = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx(
                "TX-REF-ORPHAN",
                date(2026, 2, 3),
                TransactionType.REFUND,
                Decimal("1500.00"),
                external_reference="UTR-MISSING",
                row_num=2,
            ),
        ],
        policy=_make_policy(),
        as_of_date=date(2026, 2, 5),
    )
    assert res_c3.balance_points[-1].unreconciled_refund_debit == Decimal("1500.00")


def test_early_within_tolerance_payment_defers_principal_reduction_until_due_date() -> None:
    """Early payment within date_tolerance_days must not reduce principal before the due date accrues interest."""
    contract = _make_contract(tenure_months=36)
    shadow = _shadow(contract)
    policy = _make_policy(date_tolerance_days=2)

    # Paid Jan 31 instead of Feb 1 (within 2-day tolerance)
    result = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx("TX-EARLY", date(2026, 1, 31), TransactionType.PAYMENT, Decimal("16133.59"), row_num=2),
        ],
        policy=policy,
        as_of_date=date(2026, 2, 1),
    )
    assert result.status == ReconciliationStatus.RECONCILED_CLEAN
    assert result.interest_comparisons[0].dynamic_interest == Decimal("4166.67")
    assert result.reconstructed_closing_balance == Decimal("488033.08")
    assert result.balance_difference == Decimal("0.00")


def test_principal_first_allocation_and_processing_fee_with_late_fee_and_non_mutation_types() -> None:
    """Test PRINCIPAL_FIRST waterfall, BILLED_SEPARATELY fee, authorized LATE_FEE, INTEREST_CHARGE, and PRINCIPAL_ADJUSTMENT."""
    contract = _make_contract(
        tenure_months=36,
        allocation_order=PaymentAllocationOrder.PRINCIPAL_FIRST,
        fees=(
            ContractFee("PROC-1", FeeType.PROCESSING_FEE, Decimal("2500.00"), "INR"),
            ContractFee("LATE-1", FeeType.LATE_PAYMENT_FEE, Decimal("500.00"), "INR"),
        ),
    )
    shadow = _shadow(contract)
    policy = _make_policy(
        allocation_order=PaymentAllocationOrder.PRINCIPAL_FIRST,
        processing_fee_treatment=ProcessingFeeTreatment.BILLED_SEPARATELY,
        grace_period_days=5,
        principal_adjustment_mode=PrincipalAdjustmentMode.FLAG_FOR_REVIEW,
    )

    txs = [
        _make_tx("TX-PFEE", date(2026, 1, 1), TransactionType.FEE_CHARGE, Decimal("2500.00"), row_num=2),
        _make_tx("TX-PFEE-PAY", date(2026, 1, 1), TransactionType.PAYMENT, Decimal("2500.00"), row_num=3),
        # Unexpected lender interest charge and unconfirmed principal adjustment must not mutate balances
        _make_tx("TX-INTCHG", date(2026, 1, 15), TransactionType.INTEREST_CHARGE, Decimal("999.00"), row_num=4),
        _make_tx("TX-PADJ", date(2026, 1, 20), TransactionType.PRINCIPAL_ADJUSTMENT, Decimal("1000.00"), row_num=5),
        # Authorized late fee + Feb 1 partial payment under PRINCIPAL_FIRST
        _make_tx("TX-LFEE", date(2026, 2, 1), TransactionType.LATE_FEE, Decimal("500.00"), row_num=6),
        _make_tx("TX-EMI1-PART", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("10000.00"), row_num=7),
    ]

    result = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=txs,
        policy=policy,
        as_of_date=date(2026, 2, 1),
    )

    # Under PRINCIPAL_FIRST, 10,000 reduces principal first (500,000 -> 490,000), leaving 4,166.67 int + 500 fee due
    last_pt = result.balance_points[-1]
    assert last_pt.reconstructed_principal_balance == Decimal("490000.00")
    assert last_pt.interest_due == Decimal("4166.67")
    assert last_pt.fee_due == Decimal("500.00")
    assert last_pt.unapplied_credit == Decimal("0.00")


def test_duplicate_payment_ignored_in_balance_and_invalid_as_of_date_rejected() -> None:
    """Duplicate payments are not double-counted in balance; as_of_date before disbursement raises ReconciliationError."""
    contract = _make_contract(tenure_months=36)
    shadow = _shadow(contract)
    policy = _make_policy()

    with pytest.raises(ReconciliationError, match="disbursement_date"):
        ReconciliationService().run_reconciliation(
            contract=contract,
            shadow_run=shadow,
            transactions=[],
            policy=policy,
            as_of_date=date(2025, 12, 31),
        )

    res = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx("TX-1", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("16133.59"), row_num=2),
            _make_tx("TX-DUP", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("16133.59"), row_num=3),
        ],
        policy=policy,
        as_of_date=date(2026, 2, 1),
    )
    dup_match = next(m for m in res.matches if m.posted_transaction_uid == "TX-DUP")
    assert dup_match.match_status == MatchStatus.DUPLICATE_SUSPECTED
    assert res.status == ReconciliationStatus.RECONCILED_WITH_EXCEPTIONS
    assert res.reconstructed_closing_balance == Decimal("488033.08")
    assert res.balance_points[-1].unapplied_credit == Decimal("16133.59")
