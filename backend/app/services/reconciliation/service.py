"""Dynamic running-balance reconstruction and reconciliation engine (Phase 4 Stage 3)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from typing import TYPE_CHECKING
from uuid import uuid4

from app.core.config import PaymentAllocationOrder
from app.core.exceptions import ReconciliationError
from app.services.audit.domain import AuditLogEntry, AuditStage
from app.services.contract.domain import LoanContract
from app.services.matching.domain import MatchingResult, MatchStatus
from app.services.reconciliation.domain import (
    BalancePointSource,
    InterestAccrualComparison,
    ReconciliationBalancePoint,
    ReconciliationResult,
    ReconciliationStatus,
)
from app.services.reconciliation.policy import (
    ExcessPaymentHandling,
    ProcessingFeeTreatment,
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
    from app.services.discrepancy.service import DiscrepancyClassificationService
    from app.services.matching.service import TransactionMatchingService

_HIGH_PRECISION_DIGITS = 34

_BUCKET_ORDER_MAP: dict[PaymentAllocationOrder, tuple[str, str, str]] = {
    PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL: ("fee", "interest", "principal"),
    PaymentAllocationOrder.INTEREST_FEES_PRINCIPAL: ("interest", "fee", "principal"),
    PaymentAllocationOrder.INTEREST_PRINCIPAL_FEES: ("interest", "principal", "fee"),
    PaymentAllocationOrder.PRINCIPAL_FIRST: ("principal", "interest", "fee"),
}


@dataclass
class _PaymentAllocationState:
    fee: Decimal
    interest: Decimal
    principal: Decimal
    unapplied: Decimal
    reserve: Decimal


def _effective_date(tx: PostedTransaction) -> date:
    return tx.value_date or tx.transaction_date


class ReconciliationService:
    """Reconstructs dynamic running balances chronologically alongside Shadow Ledger."""

    def __init__(
        self,
        matching_service: "TransactionMatchingService | None" = None,
        discrepancy_service: "DiscrepancyClassificationService | None" = None,
    ) -> None:
        if matching_service is None:
            from app.services.matching.service import TransactionMatchingService

            self._matching = TransactionMatchingService()
        else:
            self._matching = matching_service

        if discrepancy_service is None:
            from app.services.discrepancy.service import DiscrepancyClassificationService

            self._discrepancy = DiscrepancyClassificationService()
        else:
            self._discrepancy = discrepancy_service

    def run_reconciliation(
        self,
        *,
        contract: LoanContract,
        shadow_run: ShadowLedgerRun,
        transactions: Sequence[PostedTransaction],
        policy: ReconciliationPolicyConfig,
        as_of_date: date,
        ingestion_batch_id: str | None = None,
        run_id: str | None = None,
    ) -> ReconciliationResult:
        """Execute matching and chronological dynamic running-balance reconstruction."""
        if as_of_date < contract.disbursement_date:
            raise ReconciliationError(
                f"as_of_date ({as_of_date.isoformat()}) cannot precede contract "
                f"disbursement_date ({contract.disbursement_date.isoformat()}).",
                error_code="INVALID_AS_OF_DATE",
            )

        started_at = datetime.now(timezone.utc)
        assigned_run_id = run_id or f"REC-{uuid4().hex[:12].upper()}"

        precision = policy.monetary_precision
        r_mode = policy.rounding_mode
        zero = quantize_money(Decimal("0"), precision=precision, rounding_mode=r_mode)

        matching_result = self._matching.match_transactions(
            contract=contract,
            shadow_run=shadow_run,
            transactions=transactions,
            policy=policy,
            as_of_date=as_of_date,
        )

        # Build fast lookup maps from deterministic matching output
        match_by_tx: dict[str, list] = {}
        for m in matching_result.matches:
            if m.posted_transaction_uid is not None:
                match_by_tx.setdefault(m.posted_transaction_uid, []).append(m)

        reversal_map = dict(matching_result.reversal_links)
        refund_map = dict(matching_result.refund_links)

        ordered_shadow = sorted(shadow_run.events, key=lambda e: e.event_sequence)
        disb_events = [
            ev
            for ev in ordered_shadow
            if ev.event_type == ShadowEventType.DISBURSEMENT
            and ev.event_date <= as_of_date
        ]
        fee_events = [
            ev
            for ev in ordered_shadow
            if ev.event_type == ShadowEventType.CONTRACTUAL_FEE
            and ev.event_date <= as_of_date
        ]
        emi_events = [
            ev
            for ev in ordered_shadow
            if ev.event_type == ShadowEventType.SCHEDULED_EMI
            and ev.event_date <= as_of_date
        ]
        eligible_txs = sorted(
            [tx for tx in transactions if _effective_date(tx) <= as_of_date],
            key=lambda t: (
                _effective_date(t),
                t.transaction_date,
                t.source_row_number,
                t.transaction_id,
            ),
        )

        # Identify early within-tolerance payments (effective_date < matched EMI due_date)
        # so they wait until the due date accrual rather than recognizing interest early.
        event_by_uid = {ev.event_id: ev for ev in ordered_shadow}
        pending_tolerance_by_event: dict[str, list[PostedTransaction]] = {}
        deferred_tx_uids: set[str] = set()
        for tx in eligible_txs:
            if tx.transaction_type != TransactionType.PAYMENT:
                continue
            tx_matches = match_by_tx.get(tx.transaction_id, [])
            for m in tx_matches:
                if (
                    m.match_status == MatchStatus.WITHIN_TOLERANCE
                    and m.shadow_event_uid is not None
                    and m.shadow_event_uid in event_by_uid
                ):
                    target_ev = event_by_uid[m.shadow_event_uid]
                    if _effective_date(tx) < target_ev.event_date <= as_of_date:
                        pending_tolerance_by_event.setdefault(
                            target_ev.event_id, []
                        ).append(tx)
                        deferred_tx_uids.add(tx.transaction_id)

        # Timeline merge with deterministic same-day ordering:
        # 0 = INITIAL_DISBURSEMENT, 1 = SHADOW_ACCRUAL, 2 = POSTED_TX
        timeline: list[tuple[date, int, int, str, object]] = []
        for idx, ev in enumerate(disb_events):
            timeline.append((ev.event_date, 0, idx, "DISB", ev))
        for idx, ev in enumerate(emi_events):
            timeline.append((ev.event_date, 1, idx, "ACCRUAL", ev))
        for idx, tx in enumerate(eligible_txs):
            if tx.transaction_id in deferred_tx_uids:
                continue
            timeline.append((_effective_date(tx), 2, idx, "TX", tx))

        timeline.sort(key=lambda item: (item[0], item[1], item[2]))

        # Running state buckets
        expected_principal = zero
        reconstructed_principal = zero
        scheduled_principal_due = zero
        interest_due = zero
        fee_due = zero
        unapplied_credit = zero
        advance_reserve = zero
        unreconciled_rev_debit = zero
        unreconciled_ref_debit = zero

        tx_allocations: dict[str, _PaymentAllocationState] = {}
        balance_points: list[ReconciliationBalancePoint] = []
        interest_comparisons: list[InterestAccrualComparison] = []
        seq = 0

        def _record_point(
            ev_date: date,
            source_kind: BalancePointSource,
            source_ref: str,
        ) -> None:
            nonlocal seq
            seq += 1
            balance_points.append(
                ReconciliationBalancePoint(
                    sequence_number=seq,
                    event_date=ev_date,
                    source_kind=source_kind,
                    source_reference=source_ref,
                    expected_principal_balance=quantize_money(
                        expected_principal, precision=precision, rounding_mode=r_mode
                    ),
                    reconstructed_principal_balance=quantize_money(
                        reconstructed_principal, precision=precision, rounding_mode=r_mode
                    ),
                    interest_due=quantize_money(
                        interest_due, precision=precision, rounding_mode=r_mode
                    ),
                    fee_due=quantize_money(
                        fee_due, precision=precision, rounding_mode=r_mode
                    ),
                    unapplied_credit=quantize_money(
                        unapplied_credit, precision=precision, rounding_mode=r_mode
                    ),
                    advance_instalment_reserve=quantize_money(
                        advance_reserve, precision=precision, rounding_mode=r_mode
                    ),
                    unreconciled_reversal_debit=quantize_money(
                        unreconciled_rev_debit, precision=precision, rounding_mode=r_mode
                    ),
                    unreconciled_refund_debit=quantize_money(
                        unreconciled_ref_debit, precision=precision, rounding_mode=r_mode
                    ),
                )
            )

        def _apply_payment_amount(
            payment_uid: str,
            amount: Decimal,
            *,
            is_duplicate: bool,
            allow_curtailment: bool,
        ) -> None:
            nonlocal reconstructed_principal, scheduled_principal_due, interest_due
            nonlocal fee_due, unapplied_credit, advance_reserve

            if is_duplicate:
                unapplied_credit = quantize_money(
                    unapplied_credit + amount, precision=precision, rounding_mode=r_mode
                )
                tx_allocations[payment_uid] = _PaymentAllocationState(
                    fee=zero,
                    interest=zero,
                    principal=zero,
                    unapplied=amount,
                    reserve=zero,
                )
                return

            cash_left = amount
            alloc_fee = zero
            alloc_int = zero
            alloc_prin = zero

            bucket_order = _BUCKET_ORDER_MAP[policy.payment_allocation_order]
            principal_cap = (
                reconstructed_principal
                if allow_curtailment
                else min(scheduled_principal_due, reconstructed_principal)
            )

            for bucket in bucket_order:
                if cash_left <= zero:
                    break
                if bucket == "fee":
                    take = min(cash_left, fee_due)
                    fee_due -= take
                    alloc_fee += take
                    cash_left -= take
                elif bucket == "interest":
                    take = min(cash_left, interest_due)
                    interest_due -= take
                    alloc_int += take
                    cash_left -= take
                elif bucket == "principal":
                    cap_now = (
                        reconstructed_principal
                        if allow_curtailment
                        else min(scheduled_principal_due, reconstructed_principal)
                    )
                    take = min(cash_left, cap_now)
                    reconstructed_principal -= take
                    scheduled_principal_due = max(zero, scheduled_principal_due - take)
                    alloc_prin += take
                    cash_left -= take

            alloc_unapplied = zero
            alloc_reserve = zero
            if cash_left > zero:
                if (
                    policy.excess_payment_handling
                    == ExcessPaymentHandling.ADVANCE_INSTALMENT_RESERVE
                ):
                    advance_reserve = quantize_money(
                        advance_reserve + cash_left,
                        precision=precision,
                        rounding_mode=r_mode,
                    )
                    alloc_reserve = cash_left
                else:
                    # HOLD_UNALLOCATED default (or overpayment past full principal payoff)
                    unapplied_credit = quantize_money(
                        unapplied_credit + cash_left,
                        precision=precision,
                        rounding_mode=r_mode,
                    )
                    alloc_unapplied = cash_left

            tx_allocations[payment_uid] = _PaymentAllocationState(
                fee=alloc_fee,
                interest=alloc_int,
                principal=alloc_prin,
                unapplied=alloc_unapplied,
                reserve=alloc_reserve,
            )

        def _handle_posted_tx(tx: PostedTransaction) -> None:
            nonlocal reconstructed_principal, scheduled_principal_due, interest_due
            nonlocal fee_due, unapplied_credit, advance_reserve
            nonlocal unreconciled_rev_debit, unreconciled_ref_debit

            tx_matches = match_by_tx.get(tx.transaction_id, [])

            if tx.transaction_type == TransactionType.PAYMENT:
                is_dup = any(
                    m.match_status == MatchStatus.DUPLICATE_SUSPECTED for m in tx_matches
                )
                allow_curtail = (
                    policy.excess_payment_handling
                    == ExcessPaymentHandling.PRINCIPAL_CURTAILMENT
                )
                _apply_payment_amount(
                    tx.transaction_id,
                    tx.amount,
                    is_duplicate=is_dup,
                    allow_curtailment=allow_curtail,
                )
                _record_point(
                    _effective_date(tx), BalancePointSource.POSTED_TX, tx.transaction_id
                )

            elif tx.transaction_type == TransactionType.REVERSAL:
                orig_uid = reversal_map.get(tx.transaction_id)
                if orig_uid is not None and orig_uid in tx_allocations:
                    orig_alloc = tx_allocations[orig_uid]
                    fee_due += orig_alloc.fee
                    interest_due += orig_alloc.interest
                    reconstructed_principal += orig_alloc.principal
                    scheduled_principal_due += orig_alloc.principal
                    unapplied_credit = max(zero, unapplied_credit - orig_alloc.unapplied)
                    advance_reserve = max(zero, advance_reserve - orig_alloc.reserve)
                else:
                    unreconciled_rev_debit += tx.amount
                _record_point(
                    _effective_date(tx), BalancePointSource.POSTED_TX, tx.transaction_id
                )

            elif tx.transaction_type == TransactionType.REFUND:
                matched_status = tx_matches[0].match_status if tx_matches else None
                if tx.transaction_id in refund_map:
                    orig_uid = refund_map[tx.transaction_id]
                    orig_alloc = tx_allocations.get(orig_uid)
                    if orig_alloc is not None:
                        rem = tx.amount
                        from_res = min(rem, orig_alloc.reserve)
                        orig_alloc.reserve -= from_res
                        advance_reserve = max(zero, advance_reserve - from_res)
                        rem -= from_res

                        from_unapp = min(rem, orig_alloc.unapplied)
                        orig_alloc.unapplied -= from_unapp
                        unapplied_credit = max(zero, unapplied_credit - from_unapp)
                        rem -= from_unapp

                        from_prin = min(rem, orig_alloc.principal)
                        orig_alloc.principal -= from_prin
                        reconstructed_principal += from_prin
                        scheduled_principal_due += from_prin
                        rem -= from_prin

                        from_int = min(rem, orig_alloc.interest)
                        orig_alloc.interest -= from_int
                        interest_due += from_int
                        rem -= from_int

                        from_fee = min(rem, orig_alloc.fee)
                        orig_alloc.fee -= from_fee
                        fee_due += from_fee
                        rem -= from_fee

                        if rem > zero:
                            unreconciled_ref_debit += rem
                    else:
                        unreconciled_ref_debit += tx.amount
                elif matched_status == MatchStatus.MATCHED_REFUND:
                    used = min(unapplied_credit, tx.amount)
                    unapplied_credit -= used
                    rem = tx.amount - used
                    if rem > policy.amount_tolerance:
                        unreconciled_ref_debit += rem
                else:
                    used = min(unapplied_credit, tx.amount)
                    unapplied_credit -= used
                    rem = tx.amount - used
                    if rem > zero:
                        unreconciled_ref_debit += rem

                _record_point(
                    _effective_date(tx), BalancePointSource.POSTED_TX, tx.transaction_id
                )

            elif tx.transaction_type in {
                TransactionType.FEE_CHARGE,
                TransactionType.LATE_FEE,
            }:
                is_matched_fee = any(
                    m.match_status in {MatchStatus.MATCHED_FEE, MatchStatus.EXACT}
                    for m in tx_matches
                )
                links_processing_fee = any(
                    m.shadow_event_uid is not None for m in tx_matches
                )
                # Only authorized charges increase contractual fee_due;
                # processing fee under BILLED_SEPARATELY is initialized at disbursement.
                if is_matched_fee and not links_processing_fee:
                    fee_due += tx.amount
                _record_point(
                    _effective_date(tx), BalancePointSource.POSTED_TX, tx.transaction_id
                )

            else:
                # INTEREST_CHARGE (informational check; do not double-accrue),
                # PRINCIPAL_ADJUSTMENT (FLAG_FOR_REVIEW), OTHER
                _record_point(
                    _effective_date(tx), BalancePointSource.POSTED_TX, tx.transaction_id
                )

        # Replay timeline
        with localcontext() as ctx:
            ctx.prec = _HIGH_PRECISION_DIGITS
            ctx.rounding = ROUND_HALF_EVEN
            monthly_rate = contract.annual_interest_rate / Decimal("12")

        for _ev_date, _prio, _idx, kind, payload in timeline:
            if kind == "DISB":
                disb_ev: ShadowLedgerEvent = payload  # type: ignore[assignment]
                expected_principal = disb_ev.closing_principal_balance
                reconstructed_principal = quantize_money(
                    contract.principal_amount, precision=precision, rounding_mode=r_mode
                )
                if (
                    policy.processing_fee_treatment
                    == ProcessingFeeTreatment.BILLED_SEPARATELY
                ):
                    for fee_ev in fee_events:
                        fee_due += fee_ev.expected_amount
                _record_point(
                    disb_ev.event_date,
                    BalancePointSource.INITIAL_DISBURSEMENT,
                    disb_ev.schedule_reference,
                )

            elif kind == "ACCRUAL":
                emi_ev: ShadowLedgerEvent = payload  # type: ignore[assignment]
                opening_actual = reconstructed_principal
                if contract.annual_interest_rate == Decimal("0"):
                    dynamic_interest = zero
                else:
                    with localcontext() as ctx:
                        ctx.prec = _HIGH_PRECISION_DIGITS
                        ctx.rounding = ROUND_HALF_EVEN
                        raw_int = opening_actual * monthly_rate
                    dynamic_interest = quantize_money(
                        raw_int, precision=precision, rounding_mode=r_mode
                    )

                shadow_interest = emi_ev.interest_component or zero
                interest_due += dynamic_interest
                scheduled_principal_due = min(
                    reconstructed_principal,
                    scheduled_principal_due + (emi_ev.principal_component or zero),
                )
                expected_principal = emi_ev.closing_principal_balance

                interest_comparisons.append(
                    InterestAccrualComparison(
                        instalment_number=emi_ev.instalment_number or 0,
                        due_date=emi_ev.event_date,
                        opening_actual_principal=opening_actual,
                        dynamic_interest=dynamic_interest,
                        shadow_interest=shadow_interest,
                        interest_delta=dynamic_interest - shadow_interest,
                    )
                )
                _record_point(
                    emi_ev.event_date,
                    BalancePointSource.SHADOW_ACCRUAL,
                    emi_ev.schedule_reference,
                )

                # Apply deferred early within-tolerance payments after due-date accrual
                for deferred_tx in pending_tolerance_by_event.get(emi_ev.event_id, []):
                    _handle_posted_tx(deferred_tx)

                # Under ADVANCE_INSTALMENT_RESERVE, draw down reserve only once due date arrives
                if (
                    policy.excess_payment_handling
                    == ExcessPaymentHandling.ADVANCE_INSTALMENT_RESERVE
                    and advance_reserve > zero
                ):
                    due_target = min(
                        advance_reserve,
                        fee_due + interest_due + scheduled_principal_due,
                    )
                    if due_target > zero:
                        advance_reserve -= due_target
                        rem_draw = due_target
                        for bucket in _BUCKET_ORDER_MAP[policy.payment_allocation_order]:
                            if rem_draw <= zero:
                                break
                            if bucket == "fee":
                                take = min(rem_draw, fee_due)
                                fee_due -= take
                                rem_draw -= take
                            elif bucket == "interest":
                                take = min(rem_draw, interest_due)
                                interest_due -= take
                                rem_draw -= take
                            elif bucket == "principal":
                                take = min(
                                    rem_draw,
                                    min(scheduled_principal_due, reconstructed_principal),
                                )
                                reconstructed_principal -= take
                                scheduled_principal_due = max(
                                    zero, scheduled_principal_due - take
                                )
                                rem_draw -= take
                        _record_point(
                            emi_ev.event_date,
                            BalancePointSource.RESERVE_RELEASE,
                            f"RESERVE:{emi_ev.schedule_reference}",
                        )

            elif kind == "TX":
                _handle_posted_tx(payload)  # type: ignore[arg-type]

        expected_closing = quantize_money(
            expected_principal, precision=precision, rounding_mode=r_mode
        )
        reconstructed_closing = quantize_money(
            reconstructed_principal, precision=precision, rounding_mode=r_mode
        )
        balance_diff = quantize_money(
            reconstructed_closing - expected_closing,
            precision=precision,
            rounding_mode=r_mode,
        )

        exceptions = self._discrepancy.classify_variances(
            contract=contract,
            shadow_run=shadow_run,
            transactions=transactions,
            policy=policy,
            as_of_date=as_of_date,
            matches=matching_result.matches,
            balance_points=balance_points,
            interest_comparisons=interest_comparisons,
            expected_closing_balance=expected_closing,
            reconstructed_closing_balance=reconstructed_closing,
        )

        is_clean = (
            len(exceptions) == 0
            and matching_result.unmatched_expected_count == 0
            and matching_result.unmatched_posted_count == 0
            and abs(balance_diff) <= policy.amount_tolerance
            and unreconciled_rev_debit == zero
            and unreconciled_ref_debit == zero
            and unapplied_credit == zero
        )
        status = (
            ReconciliationStatus.RECONCILED_CLEAN
            if is_clean
            else ReconciliationStatus.RECONCILED_WITH_EXCEPTIONS
        )

        completed_at = datetime.now(timezone.utc)
        by_type: dict[str, int] = {}
        by_severity: dict[str, int] = {}
        for exc in exceptions:
            by_type[exc.exception_type.value] = (
                by_type.get(exc.exception_type.value, 0) + 1
            )
            by_severity[exc.severity.value] = (
                by_severity.get(exc.severity.value, 0) + 1
            )

        audit_logs = (
            AuditLogEntry(
                audit_id=f"AUD-{uuid4().hex[:12].upper()}",
                stage=AuditStage.INPUT_BINDING,
                message=(
                    f"Bound contract '{contract.contract_id}' and Shadow Ledger "
                    f"'{shadow_run.run_id}' as of {as_of_date.isoformat()}."
                ),
                created_at=completed_at,
                details={
                    "policy_version": policy.policy_version,
                    "excess_payment_handling": policy.excess_payment_handling.value,
                    "processing_fee_treatment": policy.processing_fee_treatment.value,
                },
            ),
            AuditLogEntry(
                audit_id=f"AUD-{uuid4().hex[:12].upper()}",
                stage=AuditStage.TRANSACTION_MATCHING,
                message=(
                    f"Matched {matching_result.matched_count} items; "
                    f"unmatched_expected={matching_result.unmatched_expected_count}, "
                    f"unmatched_posted={matching_result.unmatched_posted_count}."
                ),
                created_at=completed_at,
            ),
            AuditLogEntry(
                audit_id=f"AUD-{uuid4().hex[:12].upper()}",
                stage=AuditStage.DYNAMIC_BALANCE_REPLAY,
                message=(
                    f"Reconstructed closing principal {format(reconstructed_closing, 'f')} vs "
                    f"expected {format(expected_closing, 'f')} "
                    f"(diff={format(balance_diff, 'f')})."
                ),
                created_at=completed_at,
                details={
                    "balance_points_count": len(balance_points),
                    "interest_comparisons_count": len(interest_comparisons),
                    "unapplied_credit": format(unapplied_credit, "f"),
                    "advance_instalment_reserve": format(advance_reserve, "f"),
                },
            ),
            AuditLogEntry(
                audit_id=f"AUD-{uuid4().hex[:12].upper()}",
                stage=AuditStage.EXCEPTION_CLASSIFICATION,
                message=(
                    f"Classified {len(exceptions)} investigative exception(s) "
                    f"with status {status.value}."
                ),
                created_at=completed_at,
                details={
                    "exception_count": len(exceptions),
                    "by_type": by_type,
                    "by_severity": by_severity,
                },
            ),
        )

        return ReconciliationResult(
            run_id=assigned_run_id,
            contract_id=contract.contract_id,
            shadow_ledger_run_id=shadow_run.run_id,
            policy_version=policy.policy_version,
            as_of_date=as_of_date,
            policy_config=policy,
            status=status,
            total_expected_events=matching_result.total_expected_events,
            total_posted_transactions=matching_result.total_posted_transactions,
            matched_count=matching_result.matched_count,
            unmatched_expected_count=matching_result.unmatched_expected_count,
            unmatched_posted_count=matching_result.unmatched_posted_count,
            exception_count=len(exceptions),
            expected_closing_balance=expected_closing,
            reconstructed_closing_balance=reconstructed_closing,
            balance_difference=balance_diff,
            started_at=started_at,
            completed_at=completed_at,
            ingestion_batch_id=ingestion_batch_id,
            matches=matching_result.matches,
            exceptions=exceptions,
            balance_points=tuple(balance_points),
            interest_comparisons=tuple(interest_comparisons),
            audit_logs=audit_logs,
        )
