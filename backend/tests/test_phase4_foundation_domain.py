"""Unit tests for Phase 4 reconciliation policy definitions and domain entities."""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.core.config import (
    CalculationPolicySettings,
    DayCountConvention,
    PaymentAllocationOrder,
    RoundingMode,
)
from app.core.exceptions import ReconciliationError, UnsupportedConventionError
from app.services.audit import AuditLogEntry, AuditStage
from app.services.discrepancy import (
    ExceptionSeverity,
    ExceptionType,
    ReconciliationException,
)
from app.services.matching import MatchConfidence, MatchStatus, TransactionMatch
from app.services.reconciliation import (
    AmbiguousReversalPolicy,
    BalancePointSource,
    DisbursementReconciliationMode,
    ExcessPaymentHandling,
    PrincipalAdjustmentMode,
    ProcessingFeeTreatment,
    ReconciliationBalancePoint,
    ReconciliationPolicyConfig,
    ReconciliationResult,
    ReconciliationStatus,
)


def _valid_policy() -> ReconciliationPolicyConfig:
    return ReconciliationPolicyConfig(
        currency="INR",
        day_count_convention=DayCountConvention.EQUAL_MONTHLY,
        rounding_mode=RoundingMode.ROUND_HALF_UP,
        monetary_precision=2,
        payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
        grace_period_days=3,
        amount_tolerance=Decimal("0.01"),
        date_tolerance_days=1,
    )


def test_reconciliation_policy_enforces_hold_unallocated_default() -> None:
    """Verify HOLD_UNALLOCATED and safe defaults when advance treatment is unspecified."""
    policy = _valid_policy()
    assert policy.excess_payment_handling == ExcessPaymentHandling.HOLD_UNALLOCATED
    assert (
        policy.disbursement_mode
        == DisbursementReconciliationMode.ASSUMED_DISBURSED_ON_CONTRACT_DATE
    )
    assert policy.processing_fee_treatment == ProcessingFeeTreatment.NOT_IN_STATEMENT_SCOPE
    assert (
        policy.ambiguous_reversal_policy
        == AmbiguousReversalPolicy.FLAG_AMBIGUOUS_FOR_REVIEW
    )
    assert policy.principal_adjustment_mode == PrincipalAdjustmentMode.FLAG_FOR_REVIEW

    # Build from CalculationPolicySettings with excess_payment_handling=None
    cfg_settings = CalculationPolicySettings(
        currency="INR",
        day_count_convention=DayCountConvention.EQUAL_MONTHLY,
        rounding_mode=RoundingMode.ROUND_HALF_UP,
        monetary_precision=2,
        payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
    )
    built = ReconciliationPolicyConfig.from_settings(
        cfg_settings, excess_payment_handling=None
    )
    assert built.excess_payment_handling == ExcessPaymentHandling.HOLD_UNALLOCATED

    snapshot = built.to_snapshot_dict()
    assert snapshot["excess_payment_handling"] == "HOLD_UNALLOCATED"
    assert snapshot["amount_tolerance"] == "0.01"


@pytest.mark.parametrize(
    "unsupported_conv",
    [DayCountConvention.ACT_365, DayCountConvention.ACT_360, DayCountConvention.THIRTY_360],
)
def test_reconciliation_policy_rejects_unsupported_day_count_conventions(
    unsupported_conv: DayCountConvention,
) -> None:
    """Ensure Phase 4 policy rejects unimplemented day-count conventions explicitly."""
    with pytest.raises(UnsupportedConventionError):
        ReconciliationPolicyConfig(
            currency="INR",
            day_count_convention=unsupported_conv,
            rounding_mode=RoundingMode.ROUND_HALF_UP,
            monetary_precision=2,
            payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
            grace_period_days=0,
            amount_tolerance=Decimal("0.01"),
            date_tolerance_days=0,
        )


def test_reconciliation_policy_rejects_float_and_invalid_bounds() -> None:
    """Verify strict Decimal and bounds validation on ReconciliationPolicyConfig."""
    with pytest.raises(Exception):
        ReconciliationPolicyConfig(
            currency="INR",
            day_count_convention=DayCountConvention.EQUAL_MONTHLY,
            rounding_mode=RoundingMode.ROUND_HALF_UP,
            monetary_precision=2,
            payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
            grace_period_days=0,
            amount_tolerance=0.01,  # type: ignore[arg-type]
            date_tolerance_days=0,
        )

    with pytest.raises(ReconciliationError):
        ReconciliationPolicyConfig(
            currency="IN1",
            day_count_convention=DayCountConvention.EQUAL_MONTHLY,
            rounding_mode=RoundingMode.ROUND_HALF_UP,
            monetary_precision=2,
            payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
            grace_period_days=0,
            amount_tolerance=Decimal("0.01"),
            date_tolerance_days=0,
        )

    with pytest.raises(ReconciliationError):
        ReconciliationPolicyConfig(
            currency="INR",
            day_count_convention=DayCountConvention.EQUAL_MONTHLY,
            rounding_mode=RoundingMode.ROUND_HALF_UP,
            monetary_precision=7,
            payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
            grace_period_days=0,
            amount_tolerance=Decimal("0.01"),
            date_tolerance_days=0,
        )


def test_phase4_domain_entities_enforce_decimal_and_invariants() -> None:
    """Verify TransactionMatch, Exception, BalancePoint, Result, and AuditLog invariants."""
    now = datetime.now(timezone.utc)
    policy = _valid_policy()

    match = TransactionMatch(
        match_id="MAT-001",
        shadow_event_uid="SLE-001",
        posted_transaction_uid="TXN-001",
        match_status=MatchStatus.EXACT,
        confidence_level=MatchConfidence.EXACT,
        matched_amount=Decimal("16133.59"),
        difference_amount=Decimal("0.00"),
        difference_days=0,
        allocated_principal=Decimal("11966.92"),
        allocated_interest=Decimal("4166.67"),
        allocated_fees=Decimal("0.00"),
        notes="Exact EMI match",
    )
    assert match.matched_amount == Decimal("16133.59")

    # Missing both references rejected
    with pytest.raises(ReconciliationError):
        TransactionMatch(
            match_id="MAT-BAD",
            match_status=MatchStatus.UNMATCHED_EXPECTED,
            confidence_level=MatchConfidence.NONE,
            matched_amount=Decimal("0.00"),
            difference_amount=Decimal("0.00"),
            allocated_principal=Decimal("0.00"),
            allocated_interest=Decimal("0.00"),
            allocated_fees=Decimal("0.00"),
        )

    # Float in balance point rejected
    with pytest.raises(Exception):
        ReconciliationBalancePoint(
            sequence_number=1,
            event_date=date(2026, 2, 1),
            source_kind=BalancePointSource.SHADOW_ACCRUAL,
            source_reference="INST-001",
            expected_principal_balance=488033.08,  # type: ignore[arg-type]
            reconstructed_principal_balance=Decimal("488033.08"),
            interest_due=Decimal("0.00"),
            fee_due=Decimal("0.00"),
            unapplied_credit=Decimal("0.00"),
            advance_instalment_reserve=Decimal("0.00"),
            unreconciled_reversal_debit=Decimal("0.00"),
            unreconciled_refund_debit=Decimal("0.00"),
        )

    exc = ReconciliationException(
        exception_id="EXC-001",
        exception_type=ExceptionType.EXCESS_PAYMENT,
        severity=ExceptionSeverity.LOW,
        explanation="Surplus held in unapplied_credit under HOLD_UNALLOCATED.",
        posted_transaction_uid="TXN-002",
        expected_amount=Decimal("16133.59"),
        actual_amount=Decimal("35000.00"),
        difference_amount=Decimal("18866.41"),
        evidence={"review_state": "UNALLOCATED_ADVANCE_CREDIT"},
    )
    assert exc.difference_amount == Decimal("18866.41")

    with pytest.raises(ReconciliationError):
        AuditLogEntry(
            audit_id="AUD-001",
            stage=AuditStage.INPUT_BINDING,
            message="   ",
            created_at=now,
        )

    result = ReconciliationResult(
        run_id="REC-001",
        contract_id="C1",
        shadow_ledger_run_id="SLR-001",
        policy_version="1.0.0",
        as_of_date=date(2026, 2, 1),
        policy_config=policy,
        status=ReconciliationStatus.RECONCILED_CLEAN,
        total_expected_events=2,
        total_posted_transactions=1,
        matched_count=1,
        unmatched_expected_count=0,
        unmatched_posted_count=0,
        exception_count=0,
        expected_closing_balance=Decimal("488033.08"),
        reconstructed_closing_balance=Decimal("488033.08"),
        balance_difference=Decimal("0.00"),
        started_at=now,
        completed_at=now,
        matches=(match,),
    )
    assert result.balance_difference == Decimal("0.00")
