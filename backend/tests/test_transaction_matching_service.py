"""Unit tests for the Phase 4 deterministic transaction matching engine."""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.core.exceptions import ReconciliationError
from app.services.contract import (
    ContractFee,
    FeeType,
    LoanContract,
    PaymentFrequency,
    RoundingPolicy,
)
from app.services.matching import (
    MatchConfidence,
    MatchStatus,
    TransactionMatchingService,
)
from app.services.reconciliation import (
    AmbiguousReversalPolicy,
    DisbursementReconciliationMode,
    ExcessPaymentHandling,
    ProcessingFeeTreatment,
    ReconciliationPolicyConfig,
)
from app.services.shadow_ledger import ShadowLedgerRun, ShadowLedgerService
from app.services.transactions import PostedTransaction, TransactionType


def _make_contract(
    *,
    contract_id: str = "SYNTH-MATCH-001",
    tenure_months: int = 3,
    fees: tuple[ContractFee, ...] = (),
) -> LoanContract:
    return LoanContract(
        contract_id=contract_id,
        principal_amount=Decimal("500000.00"),
        annual_interest_rate=Decimal("0.10"),
        tenure_months=tenure_months,
        disbursement_date=date(2026, 1, 1),
        first_payment_date=date(2026, 2, 1),
        payment_frequency=PaymentFrequency.MONTHLY,
        currency="INR",
        day_count_convention=DayCountConvention.EQUAL_MONTHLY,
        rounding_policy=RoundingPolicy(RoundingMode.ROUND_HALF_UP, 2),
        payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
        applicable_fees=fees,
    )


def _make_policy(
    *,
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
) -> ReconciliationPolicyConfig:
    return ReconciliationPolicyConfig(
        currency="INR",
        day_count_convention=DayCountConvention.EQUAL_MONTHLY,
        rounding_mode=RoundingMode.ROUND_HALF_UP,
        monetary_precision=2,
        payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
        grace_period_days=grace_period_days,
        amount_tolerance=amount_tolerance,
        date_tolerance_days=date_tolerance_days,
        disbursement_mode=disbursement_mode,
        processing_fee_treatment=processing_fee_treatment,
        excess_payment_handling=excess_payment_handling,
        ambiguous_reversal_policy=ambiguous_reversal_policy,
    )


def _make_tx(
    uid: str,
    txn_date: date,
    txn_type: TransactionType,
    amount: Decimal,
    *,
    contract_id: str = "SYNTH-MATCH-001",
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
        description="Synthetic match test tx",
        source_file="synthetic_test.csv",
        source_row_number=row_num,
        ingestion_batch_id="BATCH-TEST-01",
        row_fingerprint=f"fp-{uid}",
        created_at=datetime.now(timezone.utc),
    )


def _shadow(contract: LoanContract) -> ShadowLedgerRun:
    return ShadowLedgerService().generate_shadow_ledger(contract)


def test_exact_tolerance_late_missing_and_not_yet_due_matching() -> None:
    """Verify EXACT, HIGH (tolerance/grace), MEDIUM (late), UNMATCHED_EXPECTED, and NOT_YET_DUE."""
    contract = _make_contract(tenure_months=5)
    shadow = _shadow(contract)
    emi = shadow.emi_amount  # 141114.66? Wait: 5m on 500k -> let's use shadow.emi_amount directly
    policy = _make_policy(
        grace_period_days=3,
        amount_tolerance=Decimal("0.01"),
        date_tolerance_days=1,
    )

    txs = [
        # Inst 1 (2026-02-01): exact date & exact amount -> EXACT
        _make_tx("TXN-1", date(2026, 2, 1), TransactionType.PAYMENT, emi, external_reference="R1", row_num=2),
        # Inst 2 (2026-03-01): 2 days late (within grace 3) & -0.01 within tolerance -> HIGH
        _make_tx(
            "TXN-2",
            date(2026, 3, 3),
            TransactionType.PAYMENT,
            emi - Decimal("0.01"),
            external_reference="R2",
            row_num=3,
        ),
        # Inst 3 (2026-04-01): 10 days late (> grace 3) -> MEDIUM (LATE)
        _make_tx("TXN-3", date(2026, 4, 11), TransactionType.PAYMENT, emi, external_reference="R3", row_num=4),
        # Inst 4 (2026-05-01): omitted, as_of_date = 2026-05-10 -> UNMATCHED_EXPECTED (NONE)
        # Inst 5 (2026-06-01): future -> NOT_YET_DUE (NONE)
    ]

    result = TransactionMatchingService().match_transactions(
        contract=contract,
        shadow_run=shadow,
        transactions=txs,
        policy=policy,
        as_of_date=date(2026, 5, 10),
    )

    assert result.matched_count == 3
    assert result.unmatched_expected_count == 1
    assert result.unmatched_posted_count == 0
    assert result.not_yet_due_count == 1

    by_tx = {m.posted_transaction_uid: m for m in result.matches if m.posted_transaction_uid}
    assert by_tx["TXN-1"].match_status == MatchStatus.EXACT
    assert by_tx["TXN-1"].confidence_level == MatchConfidence.EXACT
    assert "src=synthetic_test.csv#2" in by_tx["TXN-1"].notes
    assert "ref=R1" in by_tx["TXN-1"].notes

    assert by_tx["TXN-2"].match_status == MatchStatus.WITHIN_TOLERANCE
    assert by_tx["TXN-2"].confidence_level == MatchConfidence.HIGH
    assert by_tx["TXN-2"].difference_days == 2
    assert by_tx["TXN-2"].difference_amount == Decimal("-0.01")

    assert by_tx["TXN-3"].match_status == MatchStatus.LATE
    assert by_tx["TXN-3"].confidence_level == MatchConfidence.MEDIUM
    assert by_tx["TXN-3"].difference_days == 10

    statuses = {m.match_status for m in result.matches}
    assert MatchStatus.UNMATCHED_EXPECTED in statuses
    assert MatchStatus.NOT_YET_DUE in statuses
    assert MatchStatus.INFO_INITIAL_BALANCE in statuses


def test_partial_and_multiple_payments_for_one_instalment() -> None:
    """Verify multiple partial payments aggregate to settle a single EMI (N:1)."""
    contract = _make_contract(tenure_months=36)
    shadow = _shadow(contract)
    # 500k / 10% / 36m -> EMI = 16133.59
    assert shadow.emi_amount == Decimal("16133.59")

    txs = [
        _make_tx("TXN-P1", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("8000.00"), row_num=2),
        _make_tx("TXN-P2", date(2026, 2, 10), TransactionType.PAYMENT, Decimal("8133.59"), row_num=3),
    ]
    result = TransactionMatchingService().match_transactions(
        contract=contract,
        shadow_run=shadow,
        transactions=txs,
        policy=_make_policy(),
        as_of_date=date(2026, 2, 15),
    )

    by_tx = {m.posted_transaction_uid: m for m in result.matches if m.posted_transaction_uid}
    assert by_tx["TXN-P1"].match_status == MatchStatus.PARTIAL
    assert by_tx["TXN-P1"].confidence_level == MatchConfidence.MEDIUM
    assert by_tx["TXN-P2"].match_status == MatchStatus.AGGREGATE
    assert by_tx["TXN-P2"].confidence_level == MatchConfidence.MEDIUM
    assert by_tx["TXN-P1"].shadow_event_uid == by_tx["TXN-P2"].shadow_event_uid
    assert (
        by_tx["TXN-P1"].allocated_interest + by_tx["TXN-P2"].allocated_interest
        == Decimal("4166.67")
    )
    assert (
        by_tx["TXN-P1"].allocated_principal + by_tx["TXN-P2"].allocated_principal
        == Decimal("11966.92")
    )
    assert result.unmatched_expected_count == 0


def test_one_payment_covering_arrears_vs_excess_hold_unallocated() -> None:
    """Verify arrears catch-up (1:N) and HOLD_UNALLOCATED safeguarding future EMIs."""
    contract = _make_contract(tenure_months=36)
    shadow = _shadow(contract)

    # Catch-up: 32,267.18 on 2026-03-01 covers Inst 1 (overdue) + Inst 2 (due)
    tx_catchup = _make_tx(
        "TXN-CATCH", date(2026, 3, 1), TransactionType.PAYMENT, Decimal("32267.18"), row_num=2
    )
    res_catchup = TransactionMatchingService().match_transactions(
        contract=contract,
        shadow_run=shadow,
        transactions=[tx_catchup],
        policy=_make_policy(),
        as_of_date=date(2026, 3, 5),
    )
    catch_matches = [
        m for m in res_catchup.matches if m.posted_transaction_uid == "TXN-CATCH"
    ]
    assert len(catch_matches) == 2
    assert catch_matches[0].match_status == MatchStatus.LATE
    assert catch_matches[1].match_status == MatchStatus.MULTI_INSTALMENT
    assert res_catchup.unapplied_credit == Decimal("0.00")

    # Excess on 2026-02-01 (35,000.00): must NOT settle future Inst 2 or Inst 3
    tx_excess = _make_tx(
        "TXN-EXC", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("35000.00"), row_num=2
    )
    res_excess = TransactionMatchingService().match_transactions(
        contract=contract,
        shadow_run=shadow,
        transactions=[tx_excess],
        policy=_make_policy(excess_payment_handling=ExcessPaymentHandling.HOLD_UNALLOCATED),
        as_of_date=date(2026, 2, 5),
    )
    exc_matches = [
        m for m in res_excess.matches if m.posted_transaction_uid == "TXN-EXC"
    ]
    assert [m.match_status for m in exc_matches] == [
        MatchStatus.EXACT,
        MatchStatus.EXCESS,
    ]
    assert exc_matches[0].matched_amount == Decimal("16133.59")
    assert exc_matches[1].matched_amount == Decimal("18866.41")
    assert res_excess.unapplied_credit == Decimal("18866.41")


def test_duplicate_payment_detection_does_not_silently_accept() -> None:
    """Verify distinct-reference duplicate debit in same cycle flags DUPLICATE_SUSPECTED."""
    contract = _make_contract(tenure_months=36)
    shadow = _shadow(contract)
    txs = [
        _make_tx("TXN-1", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("16133.59"), external_reference="UTR-1", row_num=2),
        _make_tx("TXN-2", date(2026, 2, 2), TransactionType.PAYMENT, Decimal("16133.59"), external_reference="UTR-2", row_num=3),
    ]
    result = TransactionMatchingService().match_transactions(
        contract=contract,
        shadow_run=shadow,
        transactions=txs,
        policy=_make_policy(),
        as_of_date=date(2026, 3, 5),
    )

    assert result.duplicate_suspected_uids == ("TXN-2",)
    assert result.unmatched_posted_count == 1
    assert result.unmatched_expected_count == 1  # Inst 2 (2026-03-01) remains unpaid!
    dup_match = next(m for m in result.matches if m.posted_transaction_uid == "TXN-2")
    assert dup_match.match_status == MatchStatus.DUPLICATE_SUSPECTED
    assert dup_match.confidence_level == MatchConfidence.LOW
    assert result.unapplied_credit == Decimal("16133.59")


def test_reversal_matching_clear_orphan_and_ambiguous_policies() -> None:
    """Verify reference-linked, unique-amount, orphan, and ambiguous reversal handling."""
    contract = _make_contract(tenure_months=36)
    shadow = _shadow(contract)

    # 1. Clear external_reference reversal reopens Inst 1 as UNMATCHED_EXPECTED
    txs_clear = [
        _make_tx("TXN-1", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("16133.59"), external_reference="UTR-1", row_num=2),
        _make_tx("TXN-REV", date(2026, 2, 4), TransactionType.REVERSAL, Decimal("16133.59"), external_reference="UTR-1", row_num=3),
    ]
    res_clear = TransactionMatchingService().match_transactions(
        contract=contract,
        shadow_run=shadow,
        transactions=txs_clear,
        policy=_make_policy(),
        as_of_date=date(2026, 2, 10),
    )
    assert res_clear.reversed_transaction_uids == ("TXN-1",)
    assert res_clear.unmatched_expected_count == 1
    rev_match = next(m for m in res_clear.matches if m.posted_transaction_uid == "TXN-REV")
    assert rev_match.match_status == MatchStatus.REVERSED
    assert rev_match.confidence_level == MatchConfidence.MEDIUM

    # 2. Ambiguous reversal (2 prior payments, blank/new ref) under FLAG_AMBIGUOUS_FOR_REVIEW
    txs_ambig = [
        _make_tx("TXN-1", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("16133.59"), external_reference="UTR-1", row_num=2),
        _make_tx("TXN-2", date(2026, 3, 1), TransactionType.PAYMENT, Decimal("16133.59"), external_reference="UTR-2", row_num=3),
        _make_tx("TXN-REV", date(2026, 3, 5), TransactionType.REVERSAL, Decimal("16133.59"), external_reference="REV-NEW", row_num=4),
    ]
    res_flag = TransactionMatchingService().match_transactions(
        contract=contract,
        shadow_run=shadow,
        transactions=txs_ambig,
        policy=_make_policy(
            ambiguous_reversal_policy=AmbiguousReversalPolicy.FLAG_AMBIGUOUS_FOR_REVIEW
        ),
        as_of_date=date(2026, 3, 10),
    )
    assert res_flag.ambiguous_reversal_uids == ("TXN-REV",)
    assert res_flag.reversed_transaction_uids == ()
    amb_match = next(m for m in res_flag.matches if m.posted_transaction_uid == "TXN-REV")
    assert amb_match.match_status == MatchStatus.AMBIGUOUS_REVERSAL
    assert amb_match.confidence_level == MatchConfidence.LOW
    assert "TXN-1" in amb_match.notes and "TXN-2" in amb_match.notes

    # 3. Same ambiguous reversal under MATCH_MOST_RECENT_LIFO reverses TXN-2
    res_lifo = TransactionMatchingService().match_transactions(
        contract=contract,
        shadow_run=shadow,
        transactions=txs_ambig,
        policy=_make_policy(
            ambiguous_reversal_policy=AmbiguousReversalPolicy.MATCH_MOST_RECENT_LIFO
        ),
        as_of_date=date(2026, 3, 10),
    )
    assert res_lifo.reversed_transaction_uids == ("TXN-2",)
    lifo_rev = next(m for m in res_lifo.matches if m.posted_transaction_uid == "TXN-REV")
    assert lifo_rev.confidence_level == MatchConfidence.LOW

    # 4. Orphan reversal -> UNMATCHED_POSTED (NONE)
    res_orphan = TransactionMatchingService().match_transactions(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx("TXN-ORPH", date(2026, 2, 5), TransactionType.REVERSAL, Decimal("5000.00"), row_num=2)
        ],
        policy=_make_policy(),
        as_of_date=date(2026, 2, 10),
    )
    assert res_orphan.unmatched_posted_count == 1
    orph_m = next(m for m in res_orphan.matches if m.posted_transaction_uid == "TXN-ORPH")
    assert orph_m.match_status == MatchStatus.UNMATCHED_POSTED
    assert orph_m.confidence_level == MatchConfidence.NONE


def test_refund_matching_three_cases_and_chronological_causality() -> None:
    """Verify Case 1 (unapplied_credit), Case 2 (allocated overpayment), Case 3 (unmatched)."""
    contract = _make_contract(tenure_months=36)
    shadow = _shadow(contract)

    # Case 1: Excess payment 20,000.00 -> unapplied_credit 3,866.41 -> REFUND 3,866.41
    txs_case1 = [
        _make_tx("TXN-PAY", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("20000.00"), external_reference="UTR-EX", row_num=2),
        _make_tx("TXN-REF", date(2026, 2, 5), TransactionType.REFUND, Decimal("3866.41"), external_reference="UTR-EX", row_num=3),
    ]
    res1 = TransactionMatchingService().match_transactions(
        contract=contract,
        shadow_run=shadow,
        transactions=txs_case1,
        policy=_make_policy(),
        as_of_date=date(2026, 2, 10),
    )
    ref_m1 = next(m for m in res1.matches if m.posted_transaction_uid == "TXN-REF")
    assert ref_m1.match_status == MatchStatus.MATCHED_REFUND
    assert ref_m1.confidence_level == MatchConfidence.HIGH
    assert res1.unapplied_credit == Decimal("0.00")

    # Case 2: Under PRINCIPAL_CURTAILMENT, refund matched against allocated overpayment
    res2 = TransactionMatchingService().match_transactions(
        contract=contract,
        shadow_run=shadow,
        transactions=txs_case1,
        policy=_make_policy(
            excess_payment_handling=ExcessPaymentHandling.PRINCIPAL_CURTAILMENT
        ),
        as_of_date=date(2026, 2, 10),
    )
    ref_m2 = next(m for m in res2.matches if m.posted_transaction_uid == "TXN-REF")
    assert ref_m2.match_status == MatchStatus.MATCHED_REFUND
    assert ref_m2.confidence_level == MatchConfidence.MEDIUM

    # Case 3: Refund BEFORE overpayment cannot match future unapplied_credit (causal order)
    txs_causal = [
        _make_tx("TXN-EARLY-REF", date(2026, 1, 20), TransactionType.REFUND, Decimal("2500.00"), row_num=2),
        _make_tx("TXN-PAY", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("20000.00"), row_num=3),
    ]
    res3 = TransactionMatchingService().match_transactions(
        contract=contract,
        shadow_run=shadow,
        transactions=txs_causal,
        policy=_make_policy(),
        as_of_date=date(2026, 2, 10),
    )
    ref_m3 = next(m for m in res3.matches if m.posted_transaction_uid == "TXN-EARLY-REF")
    assert ref_m3.match_status == MatchStatus.UNMATCHED_POSTED
    assert ref_m3.confidence_level == MatchConfidence.NONE


def test_fees_interest_charges_principal_adjustment_and_cross_contract_guard() -> None:
    """Verify fee scope rules, authorized vs unexpected fees, interest/adjustment, and isolation."""
    contract = _make_contract(
        tenure_months=36,
        fees=(
            ContractFee("ORIG-1", FeeType.PROCESSING_FEE, Decimal("1500.00"), "INR"),
            ContractFee("LATE-1", FeeType.LATE_PAYMENT_FEE, Decimal("500.00"), "INR"),
        ),
    )
    shadow = _shadow(contract)
    policy = _make_policy(
        processing_fee_treatment=ProcessingFeeTreatment.BILLED_SEPARATELY
    )
    txs = [
        _make_tx("TXN-ORIG", date(2026, 1, 1), TransactionType.FEE_CHARGE, Decimal("1500.00"), row_num=2),
        _make_tx("TXN-LATE-PAY", date(2026, 2, 10), TransactionType.PAYMENT, Decimal("16133.59"), row_num=3),
        _make_tx("TXN-LATE-FEE", date(2026, 2, 11), TransactionType.LATE_FEE, Decimal("500.00"), row_num=4),
        _make_tx("TXN-UNEXP-FEE", date(2026, 2, 12), TransactionType.FEE_CHARGE, Decimal("999.00"), row_num=5),
        _make_tx("TXN-INT-OK", date(2026, 2, 1), TransactionType.INTEREST_CHARGE, Decimal("4166.67"), row_num=6),
        _make_tx("TXN-ADJ", date(2026, 2, 15), TransactionType.PRINCIPAL_ADJUSTMENT, Decimal("2000.00"), row_num=7),
    ]

    result = TransactionMatchingService().match_transactions(
        contract=contract,
        shadow_run=shadow,
        transactions=txs,
        policy=policy,
        as_of_date=date(2026, 2, 20),
    )
    by_tx = {m.posted_transaction_uid: m for m in result.matches if m.posted_transaction_uid}
    assert by_tx["TXN-ORIG"].match_status == MatchStatus.EXACT
    assert by_tx["TXN-LATE-FEE"].match_status == MatchStatus.MATCHED_FEE
    assert by_tx["TXN-UNEXP-FEE"].match_status == MatchStatus.UNMATCHED_POSTED
    assert by_tx["TXN-INT-OK"].match_status == MatchStatus.INTEREST_CONFIRMED
    assert by_tx["TXN-ADJ"].match_status == MatchStatus.AMBIGUOUS_PRINCIPAL_ADJUSTMENT
    assert by_tx["TXN-ADJ"].confidence_level == MatchConfidence.LOW

    # Cross-contract guard
    foreign_tx = _make_tx(
        "TXN-OTHER",
        date(2026, 2, 1),
        TransactionType.PAYMENT,
        Decimal("16133.59"),
        contract_id="OTHER-CONTRACT",
    )
    with pytest.raises(ReconciliationError) as exc:
        TransactionMatchingService().match_transactions(
            contract=contract,
            shadow_run=shadow,
            transactions=[foreign_tx],
            policy=policy,
            as_of_date=date(2026, 2, 20),
        )
    assert exc.value.error_code == "CROSS_CONTRACT_MISMATCH"
