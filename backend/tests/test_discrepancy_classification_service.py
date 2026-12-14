"""Unit tests for Phase 4 Stage 4 DiscrepancyClassificationService."""

from datetime import date, datetime, timezone
from decimal import Decimal

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.services.audit import AuditStage
from app.services.contract import (
    ContractFee,
    FeeType,
    LoanContract,
    PaymentFrequency,
    RoundingPolicy,
)
from app.services.discrepancy import (
    ExceptionConfidence,
    ExceptionSeverity,
    ExceptionType,
)
from app.services.reconciliation import (
    AmbiguousReversalPolicy,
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
    fees: tuple[ContractFee, ...] = (),
) -> LoanContract:
    return LoanContract(
        contract_id=contract_id,
        principal_amount=Decimal("500000.00"),
        annual_interest_rate=Decimal("0.10"),
        tenure_months=36,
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
    grace_period_days: int = 3,
    amount_tolerance: Decimal = Decimal("0.01"),
    date_tolerance_days: int = 1,
    processing_fee_treatment: ProcessingFeeTreatment = (
        ProcessingFeeTreatment.NOT_IN_STATEMENT_SCOPE
    ),
    excess_payment_handling: ExcessPaymentHandling = (
        ExcessPaymentHandling.HOLD_UNALLOCATED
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
        disbursement_mode=DisbursementReconciliationMode.ASSUMED_DISBURSED_ON_CONTRACT_DATE,
        processing_fee_treatment=processing_fee_treatment,
        excess_payment_handling=excess_payment_handling,
        ambiguous_reversal_policy=AmbiguousReversalPolicy.FLAG_AMBIGUOUS_FOR_REVIEW,
        principal_adjustment_mode=PrincipalAdjustmentMode.FLAG_FOR_REVIEW,
    )


def _make_tx(
    uid: str,
    txn_date: date,
    txn_type: TransactionType,
    amount: Decimal,
    *,
    external_reference: str | None = None,
    row_num: int = 2,
) -> PostedTransaction:
    return PostedTransaction(
        transaction_id=uid,
        contract_id="SYNTH-FIXED-INR-500K-36M",
        external_reference=external_reference,
        transaction_date=txn_date,
        value_date=None,
        transaction_type=txn_type,
        amount=amount,
        currency="INR",
        description="Synthetic Stage 4 test tx",
        source_file="synthetic_stage4.csv",
        source_row_number=row_num,
        ingestion_batch_id="BATCH-S4",
        row_fingerprint=f"fp-{uid}",
        created_at=datetime.now(timezone.utc),
    )


def _shadow(contract: LoanContract) -> ShadowLedgerRun:
    return ShadowLedgerService().generate_shadow_ledger(contract)


def test_clean_payments_produce_zero_exceptions_and_classification_audit() -> None:
    """Exact schedule payments yield 0 discrepancies and clean EXCEPTION_CLASSIFICATION audit log."""
    contract = _make_contract()
    shadow = _shadow(contract)
    policy = _make_policy()
    txs = [
        _make_tx("TX-1", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("16133.59"), row_num=2),
        _make_tx("TX-2", date(2026, 3, 2), TransactionType.PAYMENT, Decimal("16133.59"), row_num=3),
    ]

    result = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=txs,
        policy=policy,
        as_of_date=date(2026, 3, 2),
    )

    assert result.status == ReconciliationStatus.RECONCILED_CLEAN
    assert result.exception_count == 0
    assert result.exceptions == ()
    assert any(
        log.stage == AuditStage.EXCEPTION_CLASSIFICATION for log in result.audit_logs
    )


def test_partial_payment_triggers_partial_interest_and_balance_exceptions_with_links() -> None:
    """Partial payment classifies PARTIAL_PAYMENT, INTEREST_CALCULATION_DIFFERENCE, and OUTSTANDING_BALANCE_MISMATCH."""
    contract = _make_contract()
    shadow = _shadow(contract)
    policy = _make_policy()

    # Single partial payment on Feb 1 -> INST-001 shortfall on TX-PART
    res_feb = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx("TX-PART", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("10000.00"), row_num=2),
        ],
        policy=policy,
        as_of_date=date(2026, 2, 1),
    )
    feb_part = next(
        e for e in res_feb.exceptions if e.exception_type == ExceptionType.PARTIAL_PAYMENT
    )
    assert feb_part.severity == ExceptionSeverity.MEDIUM
    assert feb_part.confidence_level == ExceptionConfidence.EXACT
    assert feb_part.posted_transaction_uid == "TX-PART"
    assert feb_part.shadow_event_uid is not None
    assert feb_part.expected_amount == Decimal("16133.59")
    assert feb_part.actual_amount == Decimal("10000.00")
    assert feb_part.difference_amount == Decimal("-6133.59")
    assert len(feb_part.evidence["balance_point_references"]) >= 1

    # Carrying forward into Mar 1 with 16,133.59 -> FIFO clears INST-001 late and leaves INST-002 partial on TX-OK2
    txs = [
        _make_tx("TX-PART", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("10000.00"), row_num=2),
        _make_tx("TX-OK2", date(2026, 3, 1), TransactionType.PAYMENT, Decimal("16133.59"), row_num=3),
    ]
    result = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=txs,
        policy=policy,
        as_of_date=date(2026, 3, 1),
    )

    assert result.status == ReconciliationStatus.RECONCILED_WITH_EXCEPTIONS
    by_type = {exc.exception_type: exc for exc in result.exceptions}
    assert set(by_type.keys()) == {
        ExceptionType.LATE_PAYMENT,
        ExceptionType.PARTIAL_PAYMENT,
        ExceptionType.INTEREST_CALCULATION_DIFFERENCE,
        ExceptionType.OUTSTANDING_BALANCE_MISMATCH,
    }

    p_exc = by_type[ExceptionType.PARTIAL_PAYMENT]
    assert p_exc.severity == ExceptionSeverity.MEDIUM
    assert p_exc.confidence_level == ExceptionConfidence.EXACT
    assert p_exc.posted_transaction_uid == "TX-OK2"
    assert p_exc.difference_amount == Decimal("-6133.59")

    int_exc = by_type[ExceptionType.INTEREST_CALCULATION_DIFFERENCE]
    assert int_exc.severity == ExceptionSeverity.MEDIUM
    assert int_exc.confidence_level == ExceptionConfidence.EXACT
    assert int_exc.shadow_event_uid is not None
    assert int_exc.difference_amount == Decimal("51.12")

    bal_exc = by_type[ExceptionType.OUTSTANDING_BALANCE_MISMATCH]
    assert bal_exc.severity == ExceptionSeverity.HIGH
    assert bal_exc.confidence_level == ExceptionConfidence.EXACT
    assert bal_exc.difference_amount == Decimal("6184.71")
    assert len(bal_exc.evidence["balance_point_references"]) == 1


def test_missing_late_grace_timing_and_duplicate_payment_classifications() -> None:
    """Verify MISSING_PAYMENT, INCORRECT_AMOUNT_OR_DATE (timing), LATE_PAYMENT (MEDIUM & HIGH), and DUPLICATE_PAYMENT."""
    contract = _make_contract()
    shadow = _shadow(contract)
    policy = _make_policy(grace_period_days=3, date_tolerance_days=1)

    txs = [
        # Inst 1 (Feb 1): +2 days late -> within 3-day grace, outside 1-day tolerance -> INCORRECT_AMOUNT_OR_DATE (LOW)
        _make_tx("TX-GRACE", date(2026, 2, 3), TransactionType.PAYMENT, Decimal("16133.59"), external_reference="R1", row_num=2),
        # Duplicate of Inst 1 on Feb 4 -> DUPLICATE_PAYMENT (HIGH)
        _make_tx("TX-DUP", date(2026, 2, 4), TransactionType.PAYMENT, Decimal("16133.59"), external_reference="R1B", row_num=3),
        # Inst 2 (Mar 1): 10 days late -> LATE_PAYMENT (MEDIUM)
        _make_tx("TX-LATE10", date(2026, 3, 11), TransactionType.PAYMENT, Decimal("16133.59"), external_reference="R2", row_num=4),
        # Inst 3 (Apr 1): 35 days late -> LATE_PAYMENT (HIGH)
        _make_tx("TX-LATE35", date(2026, 5, 6), TransactionType.PAYMENT, Decimal("16133.59"), external_reference="R3", row_num=5),
        # Inst 4 (May 1) & Inst 5 (Jun 1) omitted -> MISSING_PAYMENT by Jun 10!
    ]

    result = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=txs,
        policy=policy,
        as_of_date=date(2026, 6, 10),
    )

    types = [e.exception_type for e in result.exceptions]
    assert ExceptionType.INCORRECT_AMOUNT_OR_DATE in types
    assert ExceptionType.DUPLICATE_PAYMENT in types
    assert types.count(ExceptionType.LATE_PAYMENT) == 2
    assert types.count(ExceptionType.MISSING_PAYMENT) == 2

    dup_exc = next(
        e for e in result.exceptions if e.exception_type == ExceptionType.DUPLICATE_PAYMENT
    )
    assert dup_exc.severity == ExceptionSeverity.HIGH
    assert dup_exc.posted_transaction_uid == "TX-DUP"
    assert "not classified as fraud" in dup_exc.explanation.lower()

    late_excs = [
        e for e in result.exceptions if e.exception_type == ExceptionType.LATE_PAYMENT
    ]
    assert {e.severity for e in late_excs} == {
        ExceptionSeverity.MEDIUM,
        ExceptionSeverity.HIGH,
    }

    for exc in result.exceptions:
        assert "fraud" not in exc.explanation.lower() or "not classified as fraud" in exc.explanation.lower()


def test_excess_unexpected_charges_reversals_refunds_interest_and_adjustments() -> None:
    """Verify EXCESS_PAYMENT, UNEXPECTED_CHARGE, MISSING_CONTRACTUAL_FEE, ORPHAN/AMBIGUOUS_REVERSAL, UNMATCHED_REFUND, and AMBIGUOUS_PRINCIPAL_ADJUSTMENT."""
    contract = _make_contract(
        fees=(
            ContractFee("PROC-1", FeeType.PROCESSING_FEE, Decimal("2500.00"), "INR"),
        )
    )
    shadow = _shadow(contract)
    policy = _make_policy(
        processing_fee_treatment=ProcessingFeeTreatment.BILLED_SEPARATELY,
        excess_payment_handling=ExcessPaymentHandling.HOLD_UNALLOCATED,
    )

    txs = [
        # Missing FEE_CHARGE for PROC-1 -> MISSING_CONTRACTUAL_FEE (LOW)
        # Unexpected fee -> UNEXPECTED_CHARGE (HIGH)
        _make_tx("TX-FEE", date(2026, 1, 10), TransactionType.FEE_CHARGE, Decimal("750.00"), row_num=2),
        # Unexpected late fee (no late payment trigger) -> UNEXPECTED_CHARGE (HIGH)
        _make_tx("TX-LFEE", date(2026, 1, 15), TransactionType.LATE_FEE, Decimal("500.00"), row_num=3),
        # Unmatched refund -> UNMATCHED_REFUND (MEDIUM)
        _make_tx("TX-REF", date(2026, 1, 20), TransactionType.REFUND, Decimal("1200.00"), row_num=4),
        # Orphan reversal -> ORPHAN_REVERSAL (HIGH)
        _make_tx("TX-ORPH-REV", date(2026, 1, 22), TransactionType.REVERSAL, Decimal("999.00"), row_num=5),
        # Principal adjustment without direction -> AMBIGUOUS_PRINCIPAL_ADJUSTMENT (MEDIUM)
        _make_tx("TX-PADJ", date(2026, 1, 25), TransactionType.PRINCIPAL_ADJUSTMENT, Decimal("1500.00"), row_num=6),
        # Divergent INTEREST_CHARGE -> INTEREST_CALCULATION_DIFFERENCE (MEDIUM)
        _make_tx("TX-INT", date(2026, 2, 1), TransactionType.INTEREST_CHARGE, Decimal("4500.00"), row_num=7),
        # Excess payment 25,000 -> settles EMI 16,133.59 + surplus 8,866.41 -> EXCESS_PAYMENT (LOW)
        _make_tx("TX-EXC", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("25000.00"), row_num=8),
    ]

    result = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=txs,
        policy=policy,
        as_of_date=date(2026, 2, 5),
    )

    by_type: dict[ExceptionType, list] = {}
    for exc in result.exceptions:
        by_type.setdefault(exc.exception_type, []).append(exc)

    assert ExceptionType.MISSING_CONTRACTUAL_FEE in by_type
    assert by_type[ExceptionType.MISSING_CONTRACTUAL_FEE][0].severity == ExceptionSeverity.LOW

    assert len(by_type[ExceptionType.UNEXPECTED_CHARGE]) == 2
    assert all(e.severity == ExceptionSeverity.HIGH for e in by_type[ExceptionType.UNEXPECTED_CHARGE])

    assert ExceptionType.UNMATCHED_REFUND in by_type
    assert ExceptionType.ORPHAN_REVERSAL in by_type
    assert ExceptionType.AMBIGUOUS_PRINCIPAL_ADJUSTMENT in by_type
    assert ExceptionType.INTEREST_CALCULATION_DIFFERENCE in by_type

    exc_over = by_type[ExceptionType.EXCESS_PAYMENT][0]
    assert exc_over.severity == ExceptionSeverity.LOW
    assert exc_over.actual_amount == Decimal("8866.41")
    assert "UNALLOCATED_ADVANCE_CREDIT" in exc_over.explanation


def test_ambiguous_reversal_and_curtailment_info_interest_saving() -> None:
    """Verify AMBIGUOUS_REVERSAL classification and INFO severity on negative interest delta from curtailment."""
    contract = _make_contract()
    shadow = _shadow(contract)

    # Ambiguous reversal: two identical partial payments followed by unreferenced reversal
    res_ambig = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx("TX-P1", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("8000.00"), row_num=2),
            _make_tx("TX-P2", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("8000.00"), row_num=3),
            _make_tx("TX-REV", date(2026, 2, 2), TransactionType.REVERSAL, Decimal("8000.00"), row_num=4),
        ],
        policy=_make_policy(),
        as_of_date=date(2026, 2, 5),
    )
    ambig_exc = next(
        e for e in res_ambig.exceptions if e.exception_type == ExceptionType.AMBIGUOUS_REVERSAL
    )
    assert ambig_exc.severity == ExceptionSeverity.HIGH
    assert ambig_exc.confidence_level == ExceptionConfidence.LOW
    assert ambig_exc.posted_transaction_uid == "TX-REV"

    # Principal curtailment yields INFO severity for lower dynamic interest (-157.22)
    res_curt = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx("TX-CURT", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("35000.00"), row_num=2),
        ],
        policy=_make_policy(
            excess_payment_handling=ExcessPaymentHandling.PRINCIPAL_CURTAILMENT
        ),
        as_of_date=date(2026, 3, 1),
    )
    int_exc = next(
        e
        for e in res_curt.exceptions
        if e.exception_type == ExceptionType.INTEREST_CALCULATION_DIFFERENCE
    )
    assert int_exc.severity == ExceptionSeverity.INFO
    assert int_exc.difference_amount == Decimal("-157.22")


def test_split_payment_without_shortfall_does_not_trigger_partial_exception() -> None:
    """Two payments (8000 + 8133.59) settling Inst 1 on due date emit 0 PARTIAL_PAYMENT shortfall exceptions."""
    contract = _make_contract()
    shadow = _shadow(contract)
    policy = _make_policy()

    result = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[
            _make_tx("TX-S1", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("8000.00"), row_num=2),
            _make_tx("TX-S2", date(2026, 2, 1), TransactionType.PAYMENT, Decimal("8133.59"), row_num=3),
        ],
        policy=policy,
        as_of_date=date(2026, 2, 5),
    )

    assert result.status == ReconciliationStatus.RECONCILED_CLEAN
    assert result.exception_count == 0
    assert result.reconstructed_closing_balance == Decimal("488033.08")
