"""Deterministic, explainable discrepancy classification engine (Phase 4 Stage 4)."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import uuid4

from app.services.contract.domain import LoanContract
from app.services.discrepancy.domain import (
    ExceptionConfidence,
    ExceptionSeverity,
    ExceptionType,
    ReconciliationException,
)
from app.services.matching.domain import MatchStatus, TransactionMatch
from app.services.reconciliation.policy import (
    ExcessPaymentHandling,
    ReconciliationPolicyConfig,
)
from app.services.shadow_ledger.domain import (
    ShadowEventType,
    ShadowLedgerEvent,
    ShadowLedgerRun,
)
from app.services.transactions.domain import PostedTransaction, TransactionType
from app.utils.decimal_math import quantize_money

if TYPE_CHECKING:
    from app.services.reconciliation.domain import (
        InterestAccrualComparison,
        ReconciliationBalancePoint,
    )


def _format_decimal(value: Decimal) -> str:
    return format(value, "f")


def _tx_evidence(tx: PostedTransaction) -> dict[str, object]:
    return {
        "transaction_id": tx.transaction_id,
        "external_reference": tx.external_reference,
        "transaction_type": tx.transaction_type.value,
        "transaction_date": tx.transaction_date.isoformat(),
        "value_date": tx.value_date.isoformat() if tx.value_date else None,
        "amount": _format_decimal(tx.amount),
        "currency": tx.currency,
        "source_file": tx.source_file,
        "source_row_number": tx.source_row_number,
        "ingestion_batch_id": tx.ingestion_batch_id,
    }


def _event_evidence(ev: ShadowLedgerEvent) -> dict[str, object]:
    return {
        "event_id": ev.event_id,
        "event_type": ev.event_type.value,
        "event_date": ev.event_date.isoformat(),
        "schedule_reference": ev.schedule_reference,
        "expected_amount": _format_decimal(ev.expected_amount),
        "expected_closing_balance": _format_decimal(ev.closing_principal_balance),
    }


def _point_evidence(pt: "ReconciliationBalancePoint") -> dict[str, object]:
    return {
        "sequence_number": pt.sequence_number,
        "event_date": pt.event_date.isoformat(),
        "source_kind": pt.source_kind.value,
        "source_reference": pt.source_reference,
        "expected_principal_balance": _format_decimal(pt.expected_principal_balance),
        "reconstructed_principal_balance": _format_decimal(
            pt.reconstructed_principal_balance
        ),
        "interest_due": _format_decimal(pt.interest_due),
        "fee_due": _format_decimal(pt.fee_due),
        "unapplied_credit": _format_decimal(pt.unapplied_credit),
        "advance_instalment_reserve": _format_decimal(pt.advance_instalment_reserve),
        "unreconciled_reversal_debit": _format_decimal(pt.unreconciled_reversal_debit),
        "unreconciled_refund_debit": _format_decimal(pt.unreconciled_refund_debit),
    }


class DiscrepancyClassificationService:
    """Classifies and explains observed reconciliation variances deterministically.

    Every exception is framed strictly as an analytical audit finding requiring review
    and never as a fraud allegation or statutory compliance certification.
    """

    def classify_variances(
        self,
        *,
        contract: LoanContract,
        shadow_run: ShadowLedgerRun,
        transactions: Sequence[PostedTransaction],
        policy: ReconciliationPolicyConfig,
        as_of_date: date,
        matches: Sequence[TransactionMatch],
        balance_points: Sequence["ReconciliationBalancePoint"],
        interest_comparisons: Sequence["InterestAccrualComparison"],
        expected_closing_balance: Decimal,
        reconstructed_closing_balance: Decimal,
    ) -> tuple[ReconciliationException, ...]:
        """Classify all variances from matching and dynamic balance reconstruction."""
        precision = policy.monetary_precision
        r_mode = policy.rounding_mode
        zero = quantize_money(Decimal("0"), precision=precision, rounding_mode=r_mode)

        event_by_uid: dict[str, ShadowLedgerEvent] = {
            ev.event_id: ev for ev in shadow_run.events
        }
        tx_by_uid: dict[str, PostedTransaction] = {
            tx.transaction_id: tx for tx in transactions
        }

        points_by_ref: dict[str, list["ReconciliationBalancePoint"]] = {}
        for pt in balance_points:
            points_by_ref.setdefault(pt.source_reference, []).append(pt)

        def _linked_points(
            ev: ShadowLedgerEvent | None, tx: PostedTransaction | None
        ) -> list[dict[str, object]]:
            refs: list[dict[str, object]] = []
            seen_seq: set[int] = set()
            if ev is not None:
                for pt in points_by_ref.get(ev.schedule_reference, ()):
                    if pt.sequence_number not in seen_seq:
                        refs.append(_point_evidence(pt))
                        seen_seq.add(pt.sequence_number)
                for pt in points_by_ref.get(f"RESERVE:{ev.schedule_reference}", ()):
                    if pt.sequence_number not in seen_seq:
                        refs.append(_point_evidence(pt))
                        seen_seq.add(pt.sequence_number)
            if tx is not None:
                for pt in points_by_ref.get(tx.transaction_id, ()):
                    if pt.sequence_number not in seen_seq:
                        refs.append(_point_evidence(pt))
                        seen_seq.add(pt.sequence_number)
            return refs

        exceptions: list[ReconciliationException] = []

        # Track EMI partial/aggregate totals per shadow_event_uid so we evaluate net shortfalls
        emi_matches_by_event: dict[str, list[TransactionMatch]] = {}
        for m in matches:
            if m.shadow_event_uid is not None:
                emi_matches_by_event.setdefault(m.shadow_event_uid, []).append(m)

        # 1. Missing obligations, partial shortfalls, late/incorrect matches, posted anomalies
        for m in matches:
            ev = (
                event_by_uid.get(m.shadow_event_uid)
                if m.shadow_event_uid is not None
                else None
            )
            tx = (
                tx_by_uid.get(m.posted_transaction_uid)
                if m.posted_transaction_uid is not None
                else None
            )
            bp_refs = _linked_points(ev, tx)

            if m.match_status == MatchStatus.UNMATCHED_EXPECTED and ev is not None:
                if ev.event_type == ShadowEventType.CONTRACTUAL_FEE:
                    exc_type = ExceptionType.MISSING_CONTRACTUAL_FEE
                    severity = ExceptionSeverity.LOW
                    explanation = (
                        f"Expected contractual fee {ev.schedule_reference} of "
                        f"{contract.currency} {_format_decimal(ev.expected_amount)} due "
                        f"{ev.event_date.isoformat()} under {policy.processing_fee_treatment.value} "
                        f"has no matching posted FEE_CHARGE as of {as_of_date.isoformat()}; "
                        f"requires verification against lender fee billing."
                    )
                else:
                    exc_type = ExceptionType.MISSING_PAYMENT
                    severity = ExceptionSeverity.HIGH
                    days_past = (as_of_date - ev.event_date).days
                    explanation = (
                        f"Expected scheduled {ev.event_type.value} ({ev.schedule_reference}) "
                        f"of {contract.currency} {_format_decimal(ev.expected_amount)} due "
                        f"{ev.event_date.isoformat()} has no matching posted transaction as of "
                        f"{as_of_date.isoformat()} ({days_past} days elapsed, grace "
                        f"{policy.grace_period_days} days); flagged for follow-up."
                    )

                exceptions.append(
                    ReconciliationException(
                        exception_id=f"EXC-{uuid4().hex[:12].upper()}",
                        exception_type=exc_type,
                        severity=severity,
                        confidence_level=ExceptionConfidence.EXACT,
                        shadow_event_uid=ev.event_id,
                        posted_transaction_uid=None,
                        expected_amount=ev.expected_amount,
                        actual_amount=zero,
                        difference_amount=-ev.expected_amount,
                        expected_date=ev.event_date,
                        actual_date=None,
                        difference_days=(as_of_date - ev.event_date).days,
                        explanation=explanation,
                        evidence={
                            "confidence_level": ExceptionConfidence.EXACT.value,
                            "policy_version": policy.policy_version,
                            "match_id": m.match_id,
                            "match_status": m.match_status.value,
                            "shadow_event": _event_evidence(ev),
                            "balance_point_references": bp_refs,
                        },
                    )
                )
                continue

            if (
                (
                    m.match_status == MatchStatus.LATE
                    or (
                        m.match_status
                        in {MatchStatus.AGGREGATE, MatchStatus.MULTI_INSTALMENT}
                        and m.difference_days is not None
                        and m.difference_days > policy.grace_period_days
                    )
                )
                and ev is not None
                and tx is not None
            ):
                eff = tx.value_date or tx.transaction_date
                days_late = m.difference_days if m.difference_days is not None else (
                    eff - ev.event_date
                ).days
                severity = (
                    ExceptionSeverity.HIGH
                    if days_late >= 30
                    else ExceptionSeverity.MEDIUM
                )
                conf = (
                    ExceptionConfidence.EXACT
                    if abs(m.difference_amount) <= policy.amount_tolerance
                    else ExceptionConfidence.HIGH
                )
                exceptions.append(
                    ReconciliationException(
                        exception_id=f"EXC-{uuid4().hex[:12].upper()}",
                        exception_type=ExceptionType.LATE_PAYMENT,
                        severity=severity,
                        confidence_level=conf,
                        shadow_event_uid=ev.event_id,
                        posted_transaction_uid=tx.transaction_id,
                        expected_amount=ev.expected_amount,
                        actual_amount=tx.amount,
                        difference_amount=m.difference_amount,
                        expected_date=ev.event_date,
                        actual_date=eff,
                        difference_days=days_late,
                        explanation=(
                            f"Payment {tx.transaction_id} ({_format_decimal(tx.amount)} "
                            f"{tx.currency}) for {ev.schedule_reference} posted on "
                            f"{eff.isoformat()}, which is {days_late} days after due date "
                            f"{ev.event_date.isoformat()} (exceeding {policy.grace_period_days}-day "
                            f"grace period); timing difference requires review under "
                            f"{policy.day_count_convention.value}."
                        ),
                        evidence={
                            "confidence_level": conf.value,
                            "policy_version": policy.policy_version,
                            "match_id": m.match_id,
                            "shadow_event": _event_evidence(ev),
                            "posted_transaction": _tx_evidence(tx),
                            "balance_point_references": bp_refs,
                        },
                    )
                )

            if (
                m.match_status
                in {
                    MatchStatus.WITHIN_TOLERANCE,
                    MatchStatus.MATCHED_FEE,
                    MatchStatus.AGGREGATE,
                    MatchStatus.MULTI_INSTALMENT,
                }
                and tx is not None
            ):
                eff = tx.value_date or tx.transaction_date
                bad_timing = (
                    m.difference_days is not None
                    and abs(m.difference_days) > policy.date_tolerance_days
                    and m.difference_days <= policy.grace_period_days
                )
                bad_amount = (
                    abs(m.difference_amount) > policy.amount_tolerance
                    and m.match_status
                    not in {MatchStatus.AGGREGATE, MatchStatus.MULTI_INSTALMENT}
                )
                if bad_timing or bad_amount:
                    severity = (
                        ExceptionSeverity.MEDIUM
                        if bad_amount
                        else ExceptionSeverity.LOW
                    )
                    exceptions.append(
                        ReconciliationException(
                            exception_id=f"EXC-{uuid4().hex[:12].upper()}",
                            exception_type=ExceptionType.INCORRECT_AMOUNT_OR_DATE,
                            severity=severity,
                            confidence_level=ExceptionConfidence.HIGH,
                            shadow_event_uid=ev.event_id if ev else None,
                            posted_transaction_uid=tx.transaction_id,
                            expected_amount=ev.expected_amount if ev else None,
                            actual_amount=tx.amount,
                            difference_amount=m.difference_amount,
                            expected_date=ev.event_date if ev else None,
                            actual_date=eff,
                            difference_days=m.difference_days,
                            explanation=(
                                f"Transaction {tx.transaction_id} matched {m.match_status.value} "
                                f"with variance outside policy tolerances "
                                f"(amount_diff={_format_decimal(m.difference_amount)}, "
                                f"days_diff={m.difference_days}, tol_amt="
                                f"{_format_decimal(policy.amount_tolerance)}, "
                                f"tol_days={policy.date_tolerance_days}); requires verification."
                            ),
                            evidence={
                                "confidence_level": ExceptionConfidence.HIGH.value,
                                "policy_version": policy.policy_version,
                                "match_id": m.match_id,
                                "shadow_event": _event_evidence(ev) if ev else None,
                                "posted_transaction": _tx_evidence(tx),
                                "balance_point_references": bp_refs,
                            },
                        )
                    )

            if m.match_status == MatchStatus.EXCESS and tx is not None:
                eff = tx.value_date or tx.transaction_date
                handling = policy.excess_payment_handling
                if handling == ExcessPaymentHandling.HOLD_UNALLOCATED:
                    state_note = (
                        "held in unapplied_credit (UNALLOCATED_ADVANCE_CREDIT review state) "
                        "because advance-payment treatment is unspecified on the contract"
                    )
                elif handling == ExcessPaymentHandling.PRINCIPAL_CURTAILMENT:
                    state_note = "applied as immediate principal curtailment"
                else:
                    state_note = (
                        "allocated to advance_instalment_reserve for future due dates "
                        "without recognizing unearned future interest"
                    )
                exceptions.append(
                    ReconciliationException(
                        exception_id=f"EXC-{uuid4().hex[:12].upper()}",
                        exception_type=ExceptionType.EXCESS_PAYMENT,
                        severity=ExceptionSeverity.LOW,
                        confidence_level=ExceptionConfidence.EXACT,
                        shadow_event_uid=None,
                        posted_transaction_uid=tx.transaction_id,
                        expected_amount=zero,
                        actual_amount=m.matched_amount,
                        difference_amount=m.matched_amount,
                        expected_date=None,
                        actual_date=eff,
                        difference_days=None,
                        explanation=(
                            f"Surplus payment of {tx.currency} {_format_decimal(m.matched_amount)} "
                            f"from {tx.transaction_id} (total {_format_decimal(tx.amount)}) "
                            f"exceeded due obligations as of {eff.isoformat()} and was "
                            f"{state_note}; requires confirmation of borrower instruction."
                        ),
                        evidence={
                            "confidence_level": ExceptionConfidence.EXACT.value,
                            "policy_version": policy.policy_version,
                            "excess_payment_handling": handling.value,
                            "match_id": m.match_id,
                            "posted_transaction": _tx_evidence(tx),
                            "balance_point_references": bp_refs,
                        },
                    )
                )

            if m.match_status == MatchStatus.DUPLICATE_SUSPECTED and tx is not None:
                eff = tx.value_date or tx.transaction_date
                exceptions.append(
                    ReconciliationException(
                        exception_id=f"EXC-{uuid4().hex[:12].upper()}",
                        exception_type=ExceptionType.DUPLICATE_PAYMENT,
                        severity=ExceptionSeverity.HIGH,
                        confidence_level=ExceptionConfidence.HIGH,
                        shadow_event_uid=ev.event_id if ev else None,
                        posted_transaction_uid=tx.transaction_id,
                        expected_amount=zero,
                        actual_amount=tx.amount,
                        difference_amount=tx.amount,
                        expected_date=ev.event_date if ev else None,
                        actual_date=eff,
                        difference_days=m.difference_days,
                        explanation=(
                            f"Duplicate-suspected payment {tx.transaction_id} of "
                            f"{tx.currency} {_format_decimal(tx.amount)} on {eff.isoformat()} "
                            f"targeted already-settled {ev.schedule_reference if ev else 'EMI'}; "
                            f"isolated in unapplied_credit without reducing principal and "
                            f"flagged for operational review (not classified as fraud)."
                        ),
                        evidence={
                            "confidence_level": ExceptionConfidence.HIGH.value,
                            "match_confidence": m.confidence_level.value,
                            "policy_version": policy.policy_version,
                            "match_id": m.match_id,
                            "shadow_event": _event_evidence(ev) if ev else None,
                            "posted_transaction": _tx_evidence(tx),
                            "balance_point_references": bp_refs,
                        },
                    )
                )

            if m.match_status == MatchStatus.AMBIGUOUS_REVERSAL and tx is not None:
                eff = tx.value_date or tx.transaction_date
                exceptions.append(
                    ReconciliationException(
                        exception_id=f"EXC-{uuid4().hex[:12].upper()}",
                        exception_type=ExceptionType.AMBIGUOUS_REVERSAL,
                        severity=ExceptionSeverity.HIGH,
                        confidence_level=ExceptionConfidence.LOW,
                        shadow_event_uid=None,
                        posted_transaction_uid=tx.transaction_id,
                        expected_amount=None,
                        actual_amount=tx.amount,
                        difference_amount=tx.amount,
                        expected_date=None,
                        actual_date=eff,
                        difference_days=None,
                        explanation=(
                            f"Reversal {tx.transaction_id} ({tx.currency} "
                            f"{_format_decimal(tx.amount)}) lacks a unique external reference "
                            f"and matches multiple prior identical-amount postings; isolated "
                            f"under unreconciled_reversal_debit for manual review."
                        ),
                        evidence={
                            "confidence_level": ExceptionConfidence.LOW.value,
                            "policy_version": policy.policy_version,
                            "ambiguous_reversal_policy": policy.ambiguous_reversal_policy.value,
                            "match_id": m.match_id,
                            "match_notes": m.notes,
                            "posted_transaction": _tx_evidence(tx),
                            "balance_point_references": bp_refs,
                        },
                    )
                )

            if m.match_status == MatchStatus.AMBIGUOUS_REFUND and tx is not None:
                eff = tx.value_date or tx.transaction_date
                exceptions.append(
                    ReconciliationException(
                        exception_id=f"EXC-{uuid4().hex[:12].upper()}",
                        exception_type=ExceptionType.UNMATCHED_REFUND,
                        severity=ExceptionSeverity.MEDIUM,
                        confidence_level=ExceptionConfidence.LOW,
                        shadow_event_uid=None,
                        posted_transaction_uid=tx.transaction_id,
                        expected_amount=zero,
                        actual_amount=tx.amount,
                        difference_amount=tx.amount,
                        expected_date=None,
                        actual_date=eff,
                        difference_days=None,
                        explanation=(
                            f"Refund {tx.transaction_id} ({tx.currency} "
                            f"{_format_decimal(tx.amount)}) matches multiple candidate "
                            f"overpayments without a unique reference; isolated for audit review."
                        ),
                        evidence={
                            "confidence_level": ExceptionConfidence.LOW.value,
                            "policy_version": policy.policy_version,
                            "match_id": m.match_id,
                            "match_notes": m.notes,
                            "posted_transaction": _tx_evidence(tx),
                            "balance_point_references": bp_refs,
                        },
                    )
                )

            if (
                m.match_status == MatchStatus.AMBIGUOUS_PRINCIPAL_ADJUSTMENT
                and tx is not None
            ):
                eff = tx.value_date or tx.transaction_date
                exceptions.append(
                    ReconciliationException(
                        exception_id=f"EXC-{uuid4().hex[:12].upper()}",
                        exception_type=ExceptionType.AMBIGUOUS_PRINCIPAL_ADJUSTMENT,
                        severity=ExceptionSeverity.MEDIUM,
                        confidence_level=ExceptionConfidence.LOW,
                        shadow_event_uid=None,
                        posted_transaction_uid=tx.transaction_id,
                        expected_amount=None,
                        actual_amount=tx.amount,
                        difference_amount=tx.amount,
                        expected_date=None,
                        actual_date=eff,
                        difference_days=None,
                        explanation=(
                            f"Principal adjustment {tx.transaction_id} ({tx.currency} "
                            f"{_format_decimal(tx.amount)}) does not indicate debit/credit "
                            f"direction in the statement schema; left non-mutating on "
                            f"reconstructed principal pending documentation review."
                        ),
                        evidence={
                            "confidence_level": ExceptionConfidence.LOW.value,
                            "policy_version": policy.policy_version,
                            "principal_adjustment_mode": policy.principal_adjustment_mode.value,
                            "match_id": m.match_id,
                            "posted_transaction": _tx_evidence(tx),
                            "balance_point_references": bp_refs,
                        },
                    )
                )

            if m.match_status == MatchStatus.UNMATCHED_POSTED and tx is not None:
                eff = tx.value_date or tx.transaction_date
                if tx.transaction_type in {
                    TransactionType.FEE_CHARGE,
                    TransactionType.LATE_FEE,
                }:
                    exc_type = ExceptionType.UNEXPECTED_CHARGE
                    severity = ExceptionSeverity.HIGH
                    conf = ExceptionConfidence.EXACT
                    exp_amt = zero
                    explanation = (
                        f"Posted {tx.transaction_type.value} ({tx.transaction_id}) of "
                        f"{tx.currency} {_format_decimal(tx.amount)} on {eff.isoformat()} "
                        f"has no matching contractual authorization or triggering late/bounce "
                        f"event in the contract rules; flagged as unexpected charge for review."
                    )
                elif tx.transaction_type == TransactionType.REVERSAL:
                    exc_type = ExceptionType.ORPHAN_REVERSAL
                    severity = ExceptionSeverity.HIGH
                    conf = ExceptionConfidence.EXACT
                    exp_amt = zero
                    explanation = (
                        f"Reversal {tx.transaction_id} of {tx.currency} "
                        f"{_format_decimal(tx.amount)} on {eff.isoformat()} has no prior "
                        f"matching unreversed transaction; isolated in "
                        f"unreconciled_reversal_debit for verification."
                    )
                elif tx.transaction_type == TransactionType.REFUND:
                    exc_type = ExceptionType.UNMATCHED_REFUND
                    severity = ExceptionSeverity.MEDIUM
                    conf = ExceptionConfidence.MEDIUM
                    exp_amt = zero
                    explanation = (
                        f"Refund {tx.transaction_id} of {tx.currency} "
                        f"{_format_decimal(tx.amount)} on {eff.isoformat()} could not be "
                        f"sourced from unapplied_credit or an identifiable prior overpayment; "
                        f"isolated in unreconciled_refund_debit for audit review."
                    )
                elif tx.transaction_type == TransactionType.INTEREST_CHARGE:
                    exc_type = ExceptionType.INTEREST_CALCULATION_DIFFERENCE
                    severity = ExceptionSeverity.MEDIUM
                    conf = ExceptionConfidence.HIGH
                    exp_amt = ev.interest_component if ev else zero
                    explanation = (
                        f"Posted INTEREST_CHARGE ({tx.transaction_id}) of {tx.currency} "
                        f"{_format_decimal(tx.amount)} on {eff.isoformat()} differs from "
                        f"Shadow Ledger period interest "
                        f"({ev.schedule_reference if ev else 'no matching period'}) by "
                        f"{_format_decimal(m.difference_amount)}; requires interest calculation review."
                    )
                else:
                    exc_type = ExceptionType.INCORRECT_AMOUNT_OR_DATE
                    severity = ExceptionSeverity.MEDIUM
                    conf = ExceptionConfidence.LOW
                    exp_amt = zero
                    explanation = (
                        f"Posted {tx.transaction_type.value} ({tx.transaction_id}) of "
                        f"{tx.currency} {_format_decimal(tx.amount)} on {eff.isoformat()} "
                        f"could not be matched to a Shadow Ledger event; requires review."
                    )

                exceptions.append(
                    ReconciliationException(
                        exception_id=f"EXC-{uuid4().hex[:12].upper()}",
                        exception_type=exc_type,
                        severity=severity,
                        confidence_level=conf,
                        shadow_event_uid=ev.event_id if ev else None,
                        posted_transaction_uid=tx.transaction_id,
                        expected_amount=exp_amt,
                        actual_amount=tx.amount,
                        difference_amount=m.difference_amount,
                        expected_date=ev.event_date if ev else None,
                        actual_date=eff,
                        difference_days=m.difference_days,
                        explanation=explanation,
                        evidence={
                            "confidence_level": conf.value,
                            "policy_version": policy.policy_version,
                            "match_id": m.match_id,
                            "shadow_event": _event_evidence(ev) if ev else None,
                            "posted_transaction": _tx_evidence(tx),
                            "balance_point_references": bp_refs,
                        },
                    )
                )

        # 2. Evaluate PARTIAL_PAYMENT net shortfalls per scheduled EMI event
        for ev_uid, ev_matches in emi_matches_by_event.items():
            ev = event_by_uid.get(ev_uid)
            if ev is None or ev.event_type != ShadowEventType.SCHEDULED_EMI:
                continue
            partial_matches = [
                m for m in ev_matches if m.match_status == MatchStatus.PARTIAL
            ]
            if not partial_matches:
                continue
            total_matched = quantize_money(
                sum((m.matched_amount for m in ev_matches), start=Decimal("0")),
                precision=precision,
                rounding_mode=r_mode,
            )
            shortfall = quantize_money(
                ev.expected_amount - total_matched,
                precision=precision,
                rounding_mode=r_mode,
            )
            if shortfall <= policy.amount_tolerance:
                continue

            primary_match = partial_matches[-1]
            primary_tx = (
                tx_by_uid.get(primary_match.posted_transaction_uid)
                if primary_match.posted_transaction_uid
                else None
            )
            eff = (primary_tx.value_date or primary_tx.transaction_date) if primary_tx else None
            contrib_txs = [
                _tx_evidence(tx_by_uid[m.posted_transaction_uid])
                for m in ev_matches
                if m.posted_transaction_uid and m.posted_transaction_uid in tx_by_uid
            ]
            bp_refs = _linked_points(ev, primary_tx)
            exceptions.append(
                ReconciliationException(
                    exception_id=f"EXC-{uuid4().hex[:12].upper()}",
                    exception_type=ExceptionType.PARTIAL_PAYMENT,
                    severity=ExceptionSeverity.MEDIUM,
                    confidence_level=ExceptionConfidence.EXACT,
                    shadow_event_uid=ev.event_id,
                    posted_transaction_uid=(
                        primary_tx.transaction_id if primary_tx else None
                    ),
                    expected_amount=ev.expected_amount,
                    actual_amount=total_matched,
                    difference_amount=-shortfall,
                    expected_date=ev.event_date,
                    actual_date=eff,
                    difference_days=(eff - ev.event_date).days if eff else None,
                    explanation=(
                        f"Instalment {ev.schedule_reference} due {ev.event_date.isoformat()} "
                        f"for {contract.currency} {_format_decimal(ev.expected_amount)} received "
                        f"{_format_decimal(total_matched)}, leaving an unpaid shortfall of "
                        f"{_format_decimal(shortfall)} which increases subsequent interest accrual."
                    ),
                    evidence={
                        "confidence_level": ExceptionConfidence.EXACT.value,
                        "policy_version": policy.policy_version,
                        "shadow_event": _event_evidence(ev),
                        "contributing_transactions": contrib_txs,
                        "balance_point_references": bp_refs,
                    },
                )
            )

        # 3. Dynamic vs Shadow interest accrual variances per due date
        emi_by_seq: dict[int, ShadowLedgerEvent] = {}
        emi_seq_counter = 0
        for ev in sorted(shadow_run.events, key=lambda e: e.event_sequence):
            if ev.event_type == ShadowEventType.SCHEDULED_EMI:
                emi_seq_counter += 1
                emi_by_seq[emi_seq_counter] = ev

        for comp in interest_comparisons:
            if abs(comp.interest_delta) <= policy.amount_tolerance:
                continue
            ev = emi_by_seq.get(comp.instalment_number)
            bp_refs = _linked_points(ev, None)
            if (
                comp.interest_delta < zero
                and policy.excess_payment_handling
                == ExcessPaymentHandling.PRINCIPAL_CURTAILMENT
            ):
                severity = ExceptionSeverity.INFO
                driver_note = (
                    "lower reconstructed opening principal following prior principal curtailment"
                )
            elif comp.interest_delta > zero:
                severity = ExceptionSeverity.MEDIUM
                driver_note = (
                    "higher reconstructed opening principal caused by prior missing, partial, "
                    "late, or reversed payments"
                )
            else:
                severity = ExceptionSeverity.MEDIUM
                driver_note = "timing or balance difference relative to Shadow Ledger baseline"

            exceptions.append(
                ReconciliationException(
                    exception_id=f"EXC-{uuid4().hex[:12].upper()}",
                    exception_type=ExceptionType.INTEREST_CALCULATION_DIFFERENCE,
                    severity=severity,
                    confidence_level=ExceptionConfidence.EXACT,
                    shadow_event_uid=ev.event_id if ev else None,
                    posted_transaction_uid=None,
                    expected_amount=comp.shadow_interest,
                    actual_amount=comp.dynamic_interest,
                    difference_amount=comp.interest_delta,
                    expected_date=comp.due_date,
                    actual_date=comp.due_date,
                    difference_days=0,
                    explanation=(
                        f"Dynamic EQUAL_MONTHLY interest for instalment {comp.instalment_number} "
                        f"(due {comp.due_date.isoformat()}) on reconstructed principal "
                        f"{_format_decimal(comp.opening_actual_principal)} is "
                        f"{contract.currency} {_format_decimal(comp.dynamic_interest)} versus "
                        f"Shadow Ledger interest {_format_decimal(comp.shadow_interest)} "
                        f"(delta {_format_decimal(comp.interest_delta)}), explained by {driver_note}."
                    ),
                    evidence={
                        "confidence_level": ExceptionConfidence.EXACT.value,
                        "policy_version": policy.policy_version,
                        "instalment_number": comp.instalment_number,
                        "opening_actual_principal": _format_decimal(
                            comp.opening_actual_principal
                        ),
                        "shadow_event": _event_evidence(ev) if ev else None,
                        "balance_point_references": bp_refs,
                    },
                )
            )

        # 4. Terminal outstanding balance mismatch as of as_of_date
        balance_diff = quantize_money(
            reconstructed_closing_balance - expected_closing_balance,
            precision=precision,
            rounding_mode=r_mode,
        )
        if abs(balance_diff) > policy.amount_tolerance:
            final_pt = balance_points[-1] if balance_points else None
            bp_refs = [_point_evidence(final_pt)] if final_pt else []
            last_tx_uid = (
                final_pt.source_reference
                if final_pt and final_pt.source_reference in tx_by_uid
                else None
            )
            exceptions.append(
                ReconciliationException(
                    exception_id=f"EXC-{uuid4().hex[:12].upper()}",
                    exception_type=ExceptionType.OUTSTANDING_BALANCE_MISMATCH,
                    severity=ExceptionSeverity.HIGH,
                    confidence_level=ExceptionConfidence.EXACT,
                    shadow_event_uid=None,
                    posted_transaction_uid=last_tx_uid,
                    expected_amount=expected_closing_balance,
                    actual_amount=reconstructed_closing_balance,
                    difference_amount=balance_diff,
                    expected_date=as_of_date,
                    actual_date=as_of_date,
                    difference_days=0,
                    explanation=(
                        f"As of {as_of_date.isoformat()}, reconstructed closing principal "
                        f"({contract.currency} {_format_decimal(reconstructed_closing_balance)}) "
                        f"differs from Shadow Ledger expected principal "
                        f"({_format_decimal(expected_closing_balance)}) by "
                        f"{_format_decimal(balance_diff)}; variance stems from upstream payment, "
                        f"reversal, curtailment, or interest differences requiring audit verification."
                    ),
                    evidence={
                        "confidence_level": ExceptionConfidence.EXACT.value,
                        "policy_version": policy.policy_version,
                        "as_of_date": as_of_date.isoformat(),
                        "terminal_buckets": (
                            {
                                "interest_due": _format_decimal(final_pt.interest_due),
                                "fee_due": _format_decimal(final_pt.fee_due),
                                "unapplied_credit": _format_decimal(
                                    final_pt.unapplied_credit
                                ),
                                "advance_instalment_reserve": _format_decimal(
                                    final_pt.advance_instalment_reserve
                                ),
                                "unreconciled_reversal_debit": _format_decimal(
                                    final_pt.unreconciled_reversal_debit
                                ),
                                "unreconciled_refund_debit": _format_decimal(
                                    final_pt.unreconciled_refund_debit
                                ),
                            }
                            if final_pt
                            else {}
                        ),
                        "balance_point_references": bp_refs,
                    },
                )
            )

        return tuple(exceptions)
