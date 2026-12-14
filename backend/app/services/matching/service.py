"""Deterministic transaction matching engine (Phase 4 Stage 2)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from app.core.config import PaymentAllocationOrder
from app.core.exceptions import ReconciliationError
from app.services.contract.domain import FeeType, LoanContract
from app.services.matching.domain import (
    MatchConfidence,
    MatchingResult,
    MatchStatus,
    TransactionMatch,
)
from app.services.reconciliation.policy import (
    AmbiguousReversalPolicy,
    DisbursementReconciliationMode,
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


@dataclass
class _InstalmentState:
    event: ShadowLedgerEvent
    remaining_due: Decimal
    interest_remaining: Decimal
    principal_remaining: Decimal
    settled_by_uids: list[str]


def _effective_date(tx: PostedTransaction) -> date:
    return tx.value_date or tx.transaction_date


def _truncate_notes(text: str, limit: int = 500) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _tx_provenance(tx: PostedTransaction) -> str:
    ref = tx.external_reference or "NONE"
    eff = _effective_date(tx).isoformat()
    return (
        f"src={tx.source_file}#{tx.source_row_number}, "
        f"batch={tx.ingestion_batch_id}, ref={ref}, eff={eff}"
    )


def _allocate_due_components(
    applied: Decimal,
    interest_rem: Decimal,
    principal_rem: Decimal,
    order: PaymentAllocationOrder,
    precision: int,
    rounding_mode,
) -> tuple[Decimal, Decimal]:
    """Allocate an applied EMI payment amount between interest and principal buckets."""
    zero = quantize_money(Decimal("0"), precision=precision, rounding_mode=rounding_mode)
    remaining = applied
    alloc_int = zero
    alloc_prin = zero

    if order == PaymentAllocationOrder.PRINCIPAL_FIRST:
        alloc_prin = min(remaining, principal_rem)
        remaining -= alloc_prin
        alloc_int = min(remaining, interest_rem)
    else:
        alloc_int = min(remaining, interest_rem)
        remaining -= alloc_int
        alloc_prin = min(remaining, principal_rem)
        remaining -= alloc_prin
        # Minor positive tolerance rounding (<= amount_tolerance) attaches to principal
        if remaining > zero:
            alloc_prin += remaining

    return (
        quantize_money(alloc_int, precision=precision, rounding_mode=rounding_mode),
        quantize_money(alloc_prin, precision=precision, rounding_mode=rounding_mode),
    )


class TransactionMatchingService:
    """Deterministically pairs Shadow Ledger events against imported posted transactions."""

    def match_transactions(
        self,
        *,
        contract: LoanContract,
        shadow_run: ShadowLedgerRun,
        transactions: Sequence[PostedTransaction],
        policy: ReconciliationPolicyConfig,
        as_of_date: date,
    ) -> MatchingResult:
        """Execute deterministic matching without dynamic balance simulation."""
        self._validate_inputs(
            contract=contract,
            shadow_run=shadow_run,
            transactions=transactions,
            policy=policy,
        )

        precision = policy.monetary_precision
        r_mode = policy.rounding_mode
        zero = quantize_money(Decimal("0"), precision=precision, rounding_mode=r_mode)

        ordered_events = sorted(shadow_run.events, key=lambda e: e.event_sequence)
        eligible_txs = sorted(
            [tx for tx in transactions if _effective_date(tx) <= as_of_date],
            key=lambda t: (
                _effective_date(t),
                t.transaction_date,
                t.source_row_number,
                t.transaction_id,
            ),
        )

        matches: list[TransactionMatch] = []
        consumed_tx_uids: set[str] = set()
        reversed_tx_uids: list[str] = []
        duplicate_suspected_uids: list[str] = []
        ambiguous_reversal_uids: list[str] = []
        reversal_links: list[tuple[str, str]] = []
        refund_links: list[tuple[str, str]] = []

        # 1. Disbursement handling
        disb_events = [
            ev for ev in ordered_events if ev.event_type == ShadowEventType.DISBURSEMENT
        ]
        self._match_disbursement_events(
            disb_events=disb_events,
            eligible_txs=eligible_txs,
            policy=policy,
            zero=zero,
            matches=matches,
            consumed_tx_uids=consumed_tx_uids,
        )

        # 2. Pre-EMI Reversal pairing
        self._pair_reversals(
            eligible_txs=eligible_txs,
            policy=policy,
            zero=zero,
            matches=matches,
            consumed_tx_uids=consumed_tx_uids,
            reversed_tx_uids=reversed_tx_uids,
            ambiguous_reversal_uids=ambiguous_reversal_uids,
            reversal_links=reversal_links,
        )

        # 3. Processing fee / contractual fee handling
        fee_events = [
            ev
            for ev in ordered_events
            if ev.event_type == ShadowEventType.CONTRACTUAL_FEE
        ]
        self._match_contractual_fees(
            fee_events=fee_events,
            eligible_txs=eligible_txs,
            policy=policy,
            zero=zero,
            matches=matches,
            consumed_tx_uids=consumed_tx_uids,
        )

        # 4. Chronological PAYMENT & REFUND matching against SCHEDULED_EMI obligations
        emi_states = [
            _InstalmentState(
                event=ev,
                remaining_due=ev.expected_amount,
                interest_remaining=ev.interest_component or zero,
                principal_remaining=ev.principal_component or zero,
                settled_by_uids=[],
            )
            for ev in ordered_events
            if ev.event_type == ShadowEventType.SCHEDULED_EMI
        ]

        unapplied_credit = zero
        unapplied_sources: list[tuple[PostedTransaction, Decimal]] = []
        refundable_allocations: list[tuple[PostedTransaction, Decimal]] = []

        for tx in eligible_txs:
            if tx.transaction_id in consumed_tx_uids:
                continue
            if tx.transaction_type == TransactionType.PAYMENT:
                unapplied_credit = self._process_payment(
                    tx=tx,
                    emi_states=emi_states,
                    policy=policy,
                    zero=zero,
                    precision=precision,
                    rounding_mode=r_mode,
                    matches=matches,
                    consumed_tx_uids=consumed_tx_uids,
                    duplicate_suspected_uids=duplicate_suspected_uids,
                    unapplied_credit=unapplied_credit,
                    unapplied_sources=unapplied_sources,
                    refundable_allocations=refundable_allocations,
                )
            elif tx.transaction_type == TransactionType.REFUND:
                unapplied_credit = self._process_refund(
                    tx=tx,
                    policy=policy,
                    zero=zero,
                    matches=matches,
                    consumed_tx_uids=consumed_tx_uids,
                    unapplied_credit=unapplied_credit,
                    unapplied_sources=unapplied_sources,
                    refundable_allocations=refundable_allocations,
                    refund_links=refund_links,
                )

        # 5. Remaining posted fees, interest charges, principal adjustments, and OTHER
        self._match_remaining_posted_transactions(
            contract=contract,
            eligible_txs=eligible_txs,
            emi_states=emi_states,
            reversed_tx_uids=reversed_tx_uids,
            policy=policy,
            zero=zero,
            matches=matches,
            consumed_tx_uids=consumed_tx_uids,
        )

        # 6. Classify remaining unpaid SCHEDULED_EMI obligations (UNMATCHED_EXPECTED vs NOT_YET_DUE)
        for state in emi_states:
            if state.remaining_due <= policy.amount_tolerance:
                continue
            if state.settled_by_uids:
                # Partial payment match(es) already exist for this instalment;
                # if past grace period, Stage 3/4 discrepancy engine will flag shortfall.
                continue

            grace_cutoff = state.event.event_date + timedelta(
                days=policy.grace_period_days
            )
            if grace_cutoff < as_of_date:
                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=state.event.event_id,
                        posted_transaction_uid=None,
                        match_status=MatchStatus.UNMATCHED_EXPECTED,
                        confidence_level=MatchConfidence.NONE,
                        matched_amount=zero,
                        difference_amount=-state.event.expected_amount,
                        difference_days=None,
                        allocated_principal=zero,
                        allocated_interest=zero,
                        allocated_fees=zero,
                        notes=_truncate_notes(
                            f"Missing payment for {state.event.schedule_reference} "
                            f"(due {state.event.event_date.isoformat()}, grace cutoff "
                            f"{grace_cutoff.isoformat()} < as_of {as_of_date.isoformat()})."
                        ),
                    )
                )
            else:
                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=state.event.event_id,
                        posted_transaction_uid=None,
                        match_status=MatchStatus.NOT_YET_DUE,
                        confidence_level=MatchConfidence.NONE,
                        matched_amount=zero,
                        difference_amount=zero,
                        difference_days=None,
                        allocated_principal=zero,
                        allocated_interest=zero,
                        allocated_fees=zero,
                        notes=_truncate_notes(
                            f"{state.event.schedule_reference} due {state.event.event_date.isoformat()} "
                            f"is not yet past grace as of {as_of_date.isoformat()}."
                        ),
                    )
                )

        matched_statuses = {
            MatchStatus.EXACT,
            MatchStatus.WITHIN_TOLERANCE,
            MatchStatus.LATE,
            MatchStatus.PARTIAL,
            MatchStatus.AGGREGATE,
            MatchStatus.EXCESS,
            MatchStatus.MULTI_INSTALMENT,
            MatchStatus.REVERSED,
            MatchStatus.MATCHED_REFUND,
            MatchStatus.MATCHED_FEE,
            MatchStatus.INTEREST_CONFIRMED,
        }
        unmatched_posted_statuses = {
            MatchStatus.UNMATCHED_POSTED,
            MatchStatus.AMBIGUOUS_REVERSAL,
            MatchStatus.AMBIGUOUS_REFUND,
            MatchStatus.AMBIGUOUS_PRINCIPAL_ADJUSTMENT,
            MatchStatus.DUPLICATE_SUSPECTED,
        }

        matched_count = sum(1 for m in matches if m.match_status in matched_statuses)
        unmatched_expected_count = sum(
            1 for m in matches if m.match_status == MatchStatus.UNMATCHED_EXPECTED
        )
        unmatched_posted_count = sum(
            1 for m in matches if m.match_status in unmatched_posted_statuses
        )
        not_yet_due_count = sum(
            1 for m in matches if m.match_status == MatchStatus.NOT_YET_DUE
        )

        return MatchingResult(
            contract_id=contract.contract_id,
            shadow_ledger_run_id=shadow_run.run_id,
            as_of_date=as_of_date,
            total_expected_events=len(ordered_events),
            total_posted_transactions=len(eligible_txs),
            matched_count=matched_count,
            unmatched_expected_count=unmatched_expected_count,
            unmatched_posted_count=unmatched_posted_count,
            not_yet_due_count=not_yet_due_count,
            unapplied_credit=quantize_money(
                unapplied_credit, precision=precision, rounding_mode=r_mode
            ),
            reversed_transaction_uids=tuple(reversed_tx_uids),
            duplicate_suspected_uids=tuple(duplicate_suspected_uids),
            ambiguous_reversal_uids=tuple(ambiguous_reversal_uids),
            matches=tuple(matches),
            reversal_links=tuple(reversal_links),
            refund_links=tuple(refund_links),
        )

    @staticmethod
    def _validate_inputs(
        *,
        contract: LoanContract,
        shadow_run: ShadowLedgerRun,
        transactions: Sequence[PostedTransaction],
        policy: ReconciliationPolicyConfig,
    ) -> None:
        if shadow_run.contract_id != contract.contract_id:
            raise ReconciliationError(
                "Cross-contract mismatch between LoanContract and ShadowLedgerRun.",
                error_code="CROSS_CONTRACT_MISMATCH",
                details={
                    "contract_id": contract.contract_id,
                    "shadow_contract_id": shadow_run.contract_id,
                },
            )
        if policy.currency != contract.currency:
            raise ReconciliationError(
                "Policy currency does not match contract currency.",
                error_code="POLICY_CONTRACT_MISMATCH",
            )
        if policy.day_count_convention != contract.day_count_convention:
            raise ReconciliationError(
                "Policy day_count_convention does not match contract day_count_convention.",
                error_code="POLICY_CONTRACT_MISMATCH",
            )
        for tx in transactions:
            if tx.contract_id != contract.contract_id:
                raise ReconciliationError(
                    f"Transaction '{tx.transaction_id}' belongs to contract '{tx.contract_id}', "
                    f"expected '{contract.contract_id}'.",
                    error_code="CROSS_CONTRACT_MISMATCH",
                )
            if tx.currency != contract.currency:
                raise ReconciliationError(
                    f"Transaction '{tx.transaction_id}' currency '{tx.currency}' "
                    f"does not match contract currency '{contract.currency}'.",
                    error_code="CURRENCY_MISMATCH",
                )

    @staticmethod
    def _match_disbursement_events(
        *,
        disb_events: list[ShadowLedgerEvent],
        eligible_txs: list[PostedTransaction],
        policy: ReconciliationPolicyConfig,
        zero: Decimal,
        matches: list[TransactionMatch],
        consumed_tx_uids: set[str],
    ) -> None:
        for ev in disb_events:
            if (
                policy.disbursement_mode
                == DisbursementReconciliationMode.ASSUMED_DISBURSED_ON_CONTRACT_DATE
            ):
                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=ev.event_id,
                        posted_transaction_uid=None,
                        match_status=MatchStatus.INFO_INITIAL_BALANCE,
                        confidence_level=MatchConfidence.NONE,
                        matched_amount=zero,
                        difference_amount=zero,
                        difference_days=None,
                        allocated_principal=zero,
                        allocated_interest=zero,
                        allocated_fees=zero,
                        notes=_truncate_notes(
                            f"Initial disbursement {format(ev.expected_amount, 'f')} {ev.currency} "
                            "assumed on contract disbursement_date under ASSUMED_DISBURSED_ON_CONTRACT_DATE."
                        ),
                    )
                )
                continue

            # VERIFY_DISBURSEMENT_POSTING
            candidates = [
                tx
                for tx in eligible_txs
                if tx.transaction_id not in consumed_tx_uids
                and tx.transaction_type
                in {TransactionType.OTHER, TransactionType.PRINCIPAL_ADJUSTMENT}
                and abs((_effective_date(tx) - ev.event_date).days)
                <= policy.date_tolerance_days
                and abs(tx.amount - ev.expected_amount) <= policy.amount_tolerance
            ]
            if candidates:
                chosen = candidates[0]
                consumed_tx_uids.add(chosen.transaction_id)
                diff_days = (_effective_date(chosen) - ev.event_date).days
                diff_amt = chosen.amount - ev.expected_amount
                is_exact = diff_days == 0 and diff_amt == zero
                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=ev.event_id,
                        posted_transaction_uid=chosen.transaction_id,
                        match_status=(
                            MatchStatus.EXACT
                            if is_exact
                            else MatchStatus.WITHIN_TOLERANCE
                        ),
                        confidence_level=(
                            MatchConfidence.EXACT
                            if is_exact
                            else MatchConfidence.HIGH
                        ),
                        matched_amount=chosen.amount,
                        difference_amount=diff_amt,
                        difference_days=diff_days,
                        allocated_principal=chosen.amount,
                        allocated_interest=zero,
                        allocated_fees=zero,
                        notes=_truncate_notes(
                            f"Matched disbursement posting ({_tx_provenance(chosen)}, sched={ev.schedule_reference})."
                        ),
                    )
                )
            else:
                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=ev.event_id,
                        posted_transaction_uid=None,
                        match_status=MatchStatus.UNMATCHED_EXPECTED,
                        confidence_level=MatchConfidence.NONE,
                        matched_amount=zero,
                        difference_amount=-ev.expected_amount,
                        difference_days=None,
                        allocated_principal=zero,
                        allocated_interest=zero,
                        allocated_fees=zero,
                        notes="Disbursement posting missing under VERIFY_DISBURSEMENT_POSTING.",
                    )
                )

    @staticmethod
    def _pair_reversals(
        *,
        eligible_txs: list[PostedTransaction],
        policy: ReconciliationPolicyConfig,
        zero: Decimal,
        matches: list[TransactionMatch],
        consumed_tx_uids: set[str],
        reversed_tx_uids: list[str],
        ambiguous_reversal_uids: list[str],
        reversal_links: list[tuple[str, str]],
    ) -> None:
        reversible_types = {
            TransactionType.PAYMENT,
            TransactionType.FEE_CHARGE,
            TransactionType.LATE_FEE,
        }
        reversals = [
            tx
            for tx in eligible_txs
            if tx.transaction_id not in consumed_tx_uids
            and tx.transaction_type == TransactionType.REVERSAL
        ]

        for rev in reversals:
            rev_eff = _effective_date(rev)
            pool = [
                cand
                for cand in eligible_txs
                if cand.transaction_id not in consumed_tx_uids
                and cand.transaction_type in reversible_types
                and _effective_date(cand) <= rev_eff
                and cand.amount == rev.amount
            ]

            ref_matches: list[PostedTransaction] = []
            rev_ref = (rev.external_reference or "").strip()
            if rev_ref:
                ref_matches = [
                    c for c in pool if (c.external_reference or "").strip() == rev_ref
                ]

            candidates = ref_matches if ref_matches else pool

            if len(candidates) == 1:
                orig = candidates[0]
                consumed_tx_uids.add(orig.transaction_id)
                consumed_tx_uids.add(rev.transaction_id)
                reversed_tx_uids.append(orig.transaction_id)
                reversal_links.append((rev.transaction_id, orig.transaction_id))
                diff_days = (rev_eff - _effective_date(orig)).days
                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=None,
                        posted_transaction_uid=orig.transaction_id,
                        match_status=MatchStatus.REVERSED,
                        confidence_level=MatchConfidence.MEDIUM,
                        matched_amount=orig.amount,
                        difference_amount=zero,
                        difference_days=0,
                        allocated_principal=zero,
                        allocated_interest=zero,
                        allocated_fees=zero,
                        notes=_truncate_notes(
                            f"Original transaction reversed by {rev.transaction_id} "
                            f"({_tx_provenance(orig)})."
                        ),
                    )
                )
                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=None,
                        posted_transaction_uid=rev.transaction_id,
                        match_status=MatchStatus.REVERSED,
                        confidence_level=MatchConfidence.MEDIUM,
                        matched_amount=rev.amount,
                        difference_amount=zero,
                        difference_days=diff_days,
                        allocated_principal=zero,
                        allocated_interest=zero,
                        allocated_fees=zero,
                        notes=_truncate_notes(
                            f"Reversal linked to {orig.transaction_id} "
                            f"({'external_reference' if ref_matches else 'unique exact-amount'} match; "
                            f"{_tx_provenance(rev)})."
                        ),
                    )
                )
            elif len(candidates) == 0:
                consumed_tx_uids.add(rev.transaction_id)
                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=None,
                        posted_transaction_uid=rev.transaction_id,
                        match_status=MatchStatus.UNMATCHED_POSTED,
                        confidence_level=MatchConfidence.NONE,
                        matched_amount=zero,
                        difference_amount=rev.amount,
                        difference_days=None,
                        allocated_principal=zero,
                        allocated_interest=zero,
                        allocated_fees=zero,
                        notes=_truncate_notes(
                            f"Orphan reversal: no prior unreversed transaction matching "
                            f"{format(rev.amount, 'f')} ({_tx_provenance(rev)})."
                        ),
                    )
                )
            else:
                # Multiple matching candidates
                if (
                    policy.ambiguous_reversal_policy
                    == AmbiguousReversalPolicy.MATCH_MOST_RECENT_LIFO
                ):
                    orig = candidates[-1]
                    consumed_tx_uids.add(orig.transaction_id)
                    consumed_tx_uids.add(rev.transaction_id)
                    reversed_tx_uids.append(orig.transaction_id)
                    reversal_links.append((rev.transaction_id, orig.transaction_id))
                    cand_ids = ", ".join(c.transaction_id for c in candidates)
                    diff_days = (rev_eff - _effective_date(orig)).days
                    matches.append(
                        TransactionMatch(
                            match_id=f"MAT-{uuid4().hex[:12].upper()}",
                            shadow_event_uid=None,
                            posted_transaction_uid=orig.transaction_id,
                            match_status=MatchStatus.REVERSED,
                            confidence_level=MatchConfidence.LOW,
                            matched_amount=orig.amount,
                            difference_amount=zero,
                            difference_days=0,
                            allocated_principal=zero,
                            allocated_interest=zero,
                            allocated_fees=zero,
                            notes=_truncate_notes(
                                f"Reversed via MATCH_MOST_RECENT_LIFO by {rev.transaction_id} "
                                f"from candidates [{cand_ids}] ({_tx_provenance(orig)})."
                            ),
                        )
                    )
                    matches.append(
                        TransactionMatch(
                            match_id=f"MAT-{uuid4().hex[:12].upper()}",
                            shadow_event_uid=None,
                            posted_transaction_uid=rev.transaction_id,
                            match_status=MatchStatus.REVERSED,
                            confidence_level=MatchConfidence.LOW,
                            matched_amount=rev.amount,
                            difference_amount=zero,
                            difference_days=diff_days,
                            allocated_principal=zero,
                            allocated_interest=zero,
                            allocated_fees=zero,
                            notes=_truncate_notes(
                                f"Ambiguous reversal linked LIFO to {orig.transaction_id}; "
                                f"candidates [{cand_ids}] ({_tx_provenance(rev)})."
                            ),
                        )
                    )
                else:
                    consumed_tx_uids.add(rev.transaction_id)
                    ambiguous_reversal_uids.append(rev.transaction_id)
                    cand_ids = ", ".join(c.transaction_id for c in candidates)
                    matches.append(
                        TransactionMatch(
                            match_id=f"MAT-{uuid4().hex[:12].upper()}",
                            shadow_event_uid=None,
                            posted_transaction_uid=rev.transaction_id,
                            match_status=MatchStatus.AMBIGUOUS_REVERSAL,
                            confidence_level=MatchConfidence.LOW,
                            matched_amount=zero,
                            difference_amount=rev.amount,
                            difference_days=None,
                            allocated_principal=zero,
                            allocated_interest=zero,
                            allocated_fees=zero,
                            notes=_truncate_notes(
                                f"Ambiguous reversal under FLAG_AMBIGUOUS_FOR_REVIEW; "
                                f"matches candidates [{cand_ids}] ({_tx_provenance(rev)})."
                            ),
                        )
                    )

    @staticmethod
    def _match_contractual_fees(
        *,
        fee_events: list[ShadowLedgerEvent],
        eligible_txs: list[PostedTransaction],
        policy: ReconciliationPolicyConfig,
        zero: Decimal,
        matches: list[TransactionMatch],
        consumed_tx_uids: set[str],
    ) -> None:
        for ev in fee_events:
            if policy.processing_fee_treatment in {
                ProcessingFeeTreatment.NOT_IN_STATEMENT_SCOPE,
                ProcessingFeeTreatment.DEDUCTED_FROM_DISBURSEMENT,
            }:
                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=ev.event_id,
                        posted_transaction_uid=None,
                        match_status=MatchStatus.EXCLUDED_BY_SCOPE,
                        confidence_level=MatchConfidence.NONE,
                        matched_amount=zero,
                        difference_amount=zero,
                        difference_days=None,
                        allocated_principal=zero,
                        allocated_interest=zero,
                        allocated_fees=zero,
                        notes=_truncate_notes(
                            f"Contractual fee {ev.schedule_reference} excluded by "
                            f"processing_fee_treatment={policy.processing_fee_treatment.value}."
                        ),
                    )
                )
                continue

            # BILLED_SEPARATELY
            candidates = [
                tx
                for tx in eligible_txs
                if tx.transaction_id not in consumed_tx_uids
                and tx.transaction_type == TransactionType.FEE_CHARGE
                and abs(tx.amount - ev.expected_amount) <= policy.amount_tolerance
            ]
            # Prefer nearest date within tolerance, or earliest matching fee charge
            within_tol = [
                tx
                for tx in candidates
                if abs((_effective_date(tx) - ev.event_date).days)
                <= policy.date_tolerance_days
            ]
            chosen = within_tol[0] if within_tol else (candidates[0] if candidates else None)
            if chosen is not None:
                consumed_tx_uids.add(chosen.transaction_id)
                diff_days = (_effective_date(chosen) - ev.event_date).days
                diff_amt = chosen.amount - ev.expected_amount
                if diff_days == 0 and diff_amt == zero:
                    status, conf = MatchStatus.EXACT, MatchConfidence.EXACT
                elif abs(diff_days) <= policy.date_tolerance_days:
                    status, conf = MatchStatus.MATCHED_FEE, MatchConfidence.HIGH
                else:
                    status, conf = MatchStatus.MATCHED_FEE, MatchConfidence.MEDIUM
                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=ev.event_id,
                        posted_transaction_uid=chosen.transaction_id,
                        match_status=status,
                        confidence_level=conf,
                        matched_amount=chosen.amount,
                        difference_amount=diff_amt,
                        difference_days=diff_days,
                        allocated_principal=zero,
                        allocated_interest=zero,
                        allocated_fees=chosen.amount,
                        notes=_truncate_notes(
                            f"Matched processing fee {ev.schedule_reference} ({_tx_provenance(chosen)})."
                        ),
                    )
                )
            else:
                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=ev.event_id,
                        posted_transaction_uid=None,
                        match_status=MatchStatus.UNMATCHED_EXPECTED,
                        confidence_level=MatchConfidence.NONE,
                        matched_amount=zero,
                        difference_amount=-ev.expected_amount,
                        difference_days=None,
                        allocated_principal=zero,
                        allocated_interest=zero,
                        allocated_fees=zero,
                        notes=_truncate_notes(
                            f"Missing contractual fee {ev.schedule_reference} under BILLED_SEPARATELY."
                        ),
                    )
                )

    @staticmethod
    def _find_duplicate_settled_emi(
        *,
        tx: PostedTransaction,
        emi_states: list[_InstalmentState],
        policy: ReconciliationPolicyConfig,
    ) -> _InstalmentState | None:
        eff = _effective_date(tx)
        for idx, state in enumerate(emi_states):
            if state.remaining_due > policy.amount_tolerance or not state.settled_by_uids:
                continue
            earliest_win = state.event.event_date - timedelta(
                days=policy.date_tolerance_days
            )
            if idx + 1 < len(emi_states):
                next_due = emi_states[idx + 1].event.event_date
                in_window = earliest_win <= eff < next_due
            else:
                latest_win = state.event.event_date + timedelta(
                    days=max(policy.date_tolerance_days, policy.grace_period_days, 31)
                )
                in_window = earliest_win <= eff <= latest_win
            if (
                in_window
                and abs(tx.amount - state.event.expected_amount) <= policy.amount_tolerance
            ):
                return state
        return None

    def _process_payment(
        self,
        *,
        tx: PostedTransaction,
        emi_states: list[_InstalmentState],
        policy: ReconciliationPolicyConfig,
        zero: Decimal,
        precision: int,
        rounding_mode,
        matches: list[TransactionMatch],
        consumed_tx_uids: set[str],
        duplicate_suspected_uids: list[str],
        unapplied_credit: Decimal,
        unapplied_sources: list[tuple[PostedTransaction, Decimal]],
        refundable_allocations: list[tuple[PostedTransaction, Decimal]],
    ) -> Decimal:
        eff = _effective_date(tx)
        consumed_tx_uids.add(tx.transaction_id)

        eligible_open = [
            state
            for state in emi_states
            if state.remaining_due > policy.amount_tolerance
            and state.event.event_date <= eff + timedelta(days=policy.date_tolerance_days)
        ]

        if not eligible_open:
            dup_target = self._find_duplicate_settled_emi(
                tx=tx, emi_states=emi_states, policy=policy
            )
            if dup_target is not None:
                duplicate_suspected_uids.append(tx.transaction_id)
                diff_days = (eff - dup_target.event.event_date).days
                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=dup_target.event.event_id,
                        posted_transaction_uid=tx.transaction_id,
                        match_status=MatchStatus.DUPLICATE_SUSPECTED,
                        confidence_level=MatchConfidence.LOW,
                        matched_amount=zero,
                        difference_amount=tx.amount,
                        difference_days=diff_days,
                        allocated_principal=zero,
                        allocated_interest=zero,
                        allocated_fees=zero,
                        notes=_truncate_notes(
                            f"Suspected duplicate payment for already-settled "
                            f"{dup_target.event.schedule_reference} (orig={dup_target.settled_by_uids[0]}; "
                            f"{_tx_provenance(tx)})."
                        ),
                    )
                )
                unapplied_sources.append((tx, tx.amount))
                return unapplied_credit + tx.amount

            # Early / unscheduled excess payment with no due EMI
            matches.append(
                TransactionMatch(
                    match_id=f"MAT-{uuid4().hex[:12].upper()}",
                    shadow_event_uid=None,
                    posted_transaction_uid=tx.transaction_id,
                    match_status=MatchStatus.EXCESS,
                    confidence_level=MatchConfidence.MEDIUM,
                    matched_amount=tx.amount,
                    difference_amount=tx.amount,
                    difference_days=None,
                    allocated_principal=zero,
                    allocated_interest=zero,
                    allocated_fees=zero,
                    notes=_truncate_notes(
                        f"Excess/advance payment held under {policy.excess_payment_handling.value} "
                        f"with no due instalment as of {eff.isoformat()} ({_tx_provenance(tx)})."
                    ),
                )
            )
            unapplied_sources.append((tx, tx.amount))
            return unapplied_credit + tx.amount

        cash_left = tx.amount
        settled_count_for_tx = 0

        for state in eligible_open:
            if cash_left <= zero:
                break

            due_before = state.remaining_due
            diff_days = (eff - state.event.event_date).days
            had_prior_partial = len(state.settled_by_uids) > 0

            # Full single-EMI settlement within tolerance (and no extra cash left beyond tolerance)
            if (
                not had_prior_partial
                and settled_count_for_tx == 0
                and abs(cash_left - due_before) <= policy.amount_tolerance
            ):
                applied = cash_left
                diff_amt = applied - due_before
                if diff_days == 0 and diff_amt == zero:
                    status, conf = MatchStatus.EXACT, MatchConfidence.EXACT
                elif (
                    abs(diff_days) <= policy.date_tolerance_days
                    or 0 < diff_days <= policy.grace_period_days
                ):
                    status, conf = MatchStatus.WITHIN_TOLERANCE, MatchConfidence.HIGH
                else:
                    status, conf = MatchStatus.LATE, MatchConfidence.MEDIUM

                alloc_int, alloc_prin = _allocate_due_components(
                    applied,
                    state.interest_remaining,
                    state.principal_remaining,
                    policy.payment_allocation_order,
                    precision,
                    rounding_mode,
                )
                state.remaining_due = zero
                state.interest_remaining = max(zero, state.interest_remaining - alloc_int)
                state.principal_remaining = max(zero, state.principal_remaining - alloc_prin)
                state.settled_by_uids.append(tx.transaction_id)
                cash_left = zero
                settled_count_for_tx += 1

                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=state.event.event_id,
                        posted_transaction_uid=tx.transaction_id,
                        match_status=status,
                        confidence_level=conf,
                        matched_amount=applied,
                        difference_amount=diff_amt,
                        difference_days=diff_days,
                        allocated_principal=alloc_prin,
                        allocated_interest=alloc_int,
                        allocated_fees=zero,
                        notes=_truncate_notes(
                            f"Matched {state.event.schedule_reference} ({status.value}; "
                            f"{_tx_provenance(tx)})."
                        ),
                    )
                )
            elif cash_left < due_before - policy.amount_tolerance:
                # Partial payment (either first partial or partial top-up still short)
                applied = cash_left
                alloc_int, alloc_prin = _allocate_due_components(
                    applied,
                    state.interest_remaining,
                    state.principal_remaining,
                    policy.payment_allocation_order,
                    precision,
                    rounding_mode,
                )
                state.remaining_due = quantize_money(
                    due_before - applied, precision=precision, rounding_mode=rounding_mode
                )
                state.interest_remaining = max(zero, state.interest_remaining - alloc_int)
                state.principal_remaining = max(zero, state.principal_remaining - alloc_prin)
                state.settled_by_uids.append(tx.transaction_id)
                cash_left = zero
                settled_count_for_tx += 1

                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=state.event.event_id,
                        posted_transaction_uid=tx.transaction_id,
                        match_status=MatchStatus.PARTIAL,
                        confidence_level=MatchConfidence.MEDIUM,
                        matched_amount=applied,
                        difference_amount=-state.remaining_due,
                        difference_days=diff_days,
                        allocated_principal=alloc_prin,
                        allocated_interest=alloc_int,
                        allocated_fees=zero,
                        notes=_truncate_notes(
                            f"Partial payment for {state.event.schedule_reference}; "
                            f"remaining due {format(state.remaining_due, 'f')} "
                            f"({_tx_provenance(tx)})."
                        ),
                    )
                )
            else:
                # cash_left settles this instalment completely (either AGGREGATE top-up,
                # MULTI_INSTALMENT catch-up, or first leg of an EXCESS payment)
                applied = min(cash_left, due_before)
                diff_amt = (
                    cash_left - due_before
                    if abs(cash_left - due_before) <= policy.amount_tolerance
                    else zero
                )
                if diff_amt != zero:
                    applied = cash_left
                    cash_left = zero
                else:
                    cash_left = quantize_money(
                        cash_left - applied, precision=precision, rounding_mode=rounding_mode
                    )

                if had_prior_partial:
                    status, conf = MatchStatus.AGGREGATE, MatchConfidence.MEDIUM
                elif settled_count_for_tx > 0:
                    status, conf = MatchStatus.MULTI_INSTALMENT, MatchConfidence.MEDIUM
                elif diff_days > policy.grace_period_days:
                    status, conf = MatchStatus.LATE, MatchConfidence.MEDIUM
                elif diff_days == 0 and diff_amt == zero:
                    status, conf = MatchStatus.EXACT, MatchConfidence.EXACT
                else:
                    status, conf = MatchStatus.WITHIN_TOLERANCE, MatchConfidence.HIGH

                alloc_int, alloc_prin = _allocate_due_components(
                    applied,
                    state.interest_remaining,
                    state.principal_remaining,
                    policy.payment_allocation_order,
                    precision,
                    rounding_mode,
                )
                state.remaining_due = zero
                state.interest_remaining = max(zero, state.interest_remaining - alloc_int)
                state.principal_remaining = max(zero, state.principal_remaining - alloc_prin)
                state.settled_by_uids.append(tx.transaction_id)
                settled_count_for_tx += 1

                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=state.event.event_id,
                        posted_transaction_uid=tx.transaction_id,
                        match_status=status,
                        confidence_level=conf,
                        matched_amount=applied,
                        difference_amount=diff_amt,
                        difference_days=diff_days,
                        allocated_principal=alloc_prin,
                        allocated_interest=alloc_int,
                        allocated_fees=zero,
                        notes=_truncate_notes(
                            f"Settled {state.event.schedule_reference} ({status.value}; "
                            f"{_tx_provenance(tx)})."
                        ),
                    )
                )

        if cash_left > policy.amount_tolerance:
            # Remaining surplus past all due/overdue obligations (never auto-settles future EMIs)
            matches.append(
                TransactionMatch(
                    match_id=f"MAT-{uuid4().hex[:12].upper()}",
                    shadow_event_uid=None,
                    posted_transaction_uid=tx.transaction_id,
                    match_status=MatchStatus.EXCESS,
                    confidence_level=MatchConfidence.MEDIUM,
                    matched_amount=cash_left,
                    difference_amount=cash_left,
                    difference_days=None,
                    allocated_principal=zero,
                    allocated_interest=zero,
                    allocated_fees=zero,
                    notes=_truncate_notes(
                        f"Excess surplus {format(cash_left, 'f')} beyond due obligations "
                        f"under {policy.excess_payment_handling.value} ({_tx_provenance(tx)})."
                    ),
                )
            )
            if policy.excess_payment_handling.value == "HOLD_UNALLOCATED":
                unapplied_sources.append((tx, cash_left))
                unapplied_credit = quantize_money(
                    unapplied_credit + cash_left,
                    precision=precision,
                    rounding_mode=rounding_mode,
                )
            else:
                refundable_allocations.append((tx, cash_left))

        return unapplied_credit

    @staticmethod
    def _process_refund(
        *,
        tx: PostedTransaction,
        policy: ReconciliationPolicyConfig,
        zero: Decimal,
        matches: list[TransactionMatch],
        consumed_tx_uids: set[str],
        unapplied_credit: Decimal,
        unapplied_sources: list[tuple[PostedTransaction, Decimal]],
        refundable_allocations: list[tuple[PostedTransaction, Decimal]],
        refund_links: list[tuple[str, str]],
    ) -> Decimal:
        consumed_tx_uids.add(tx.transaction_id)
        ref = (tx.external_reference or "").strip()

        # Case 1: Refund drawn from unapplied_credit pool
        if unapplied_credit + policy.amount_tolerance >= tx.amount and unapplied_credit > zero:
            ref_matched = bool(
                ref
                and any(
                    (src.external_reference or "").strip() == ref
                    for src, _ in unapplied_sources
                )
            )
            conf = MatchConfidence.HIGH if ref_matched else MatchConfidence.MEDIUM
            new_unapplied = max(zero, unapplied_credit - tx.amount)
            matches.append(
                TransactionMatch(
                    match_id=f"MAT-{uuid4().hex[:12].upper()}",
                    shadow_event_uid=None,
                    posted_transaction_uid=tx.transaction_id,
                    match_status=MatchStatus.MATCHED_REFUND,
                    confidence_level=conf,
                    matched_amount=tx.amount,
                    difference_amount=zero,
                    difference_days=None,
                    allocated_principal=zero,
                    allocated_interest=zero,
                    allocated_fees=zero,
                    notes=_truncate_notes(
                        f"Refund matched against unapplied_credit ({format(unapplied_credit, 'f')} available; "
                        f"{_tx_provenance(tx)})."
                    ),
                )
            )
            return new_unapplied

        # Case 2: Refund against identifiable allocated overpayment (e.g., curtailment/reserve)
        alloc_candidates = [
            (idx, src, amt)
            for idx, (src, amt) in enumerate(refundable_allocations)
            if amt + policy.amount_tolerance >= tx.amount
        ]
        if ref:
            ref_alloc = [
                c
                for c in alloc_candidates
                if (c[1].external_reference or "").strip() == ref
            ]
            if ref_alloc:
                alloc_candidates = ref_alloc

        if len(alloc_candidates) == 1:
            idx, src, amt = alloc_candidates[0]
            refundable_allocations[idx] = (src, max(zero, amt - tx.amount))
            refund_links.append((tx.transaction_id, src.transaction_id))
            matches.append(
                TransactionMatch(
                    match_id=f"MAT-{uuid4().hex[:12].upper()}",
                    shadow_event_uid=None,
                    posted_transaction_uid=tx.transaction_id,
                    match_status=MatchStatus.MATCHED_REFUND,
                    confidence_level=MatchConfidence.MEDIUM,
                    matched_amount=tx.amount,
                    difference_amount=zero,
                    difference_days=(_effective_date(tx) - _effective_date(src)).days,
                    allocated_principal=zero,
                    allocated_interest=zero,
                    allocated_fees=zero,
                    notes=_truncate_notes(
                        f"Refund matched to allocated overpayment {src.transaction_id} "
                        f"({_tx_provenance(tx)})."
                    ),
                )
            )
            return unapplied_credit

        if len(alloc_candidates) > 1:
            cand_ids = ", ".join(c[1].transaction_id for c in alloc_candidates)
            matches.append(
                TransactionMatch(
                    match_id=f"MAT-{uuid4().hex[:12].upper()}",
                    shadow_event_uid=None,
                    posted_transaction_uid=tx.transaction_id,
                    match_status=MatchStatus.AMBIGUOUS_REFUND,
                    confidence_level=MatchConfidence.LOW,
                    matched_amount=zero,
                    difference_amount=tx.amount,
                    difference_days=None,
                    allocated_principal=zero,
                    allocated_interest=zero,
                    allocated_fees=zero,
                    notes=_truncate_notes(
                        f"Ambiguous refund matching multiple overpayments [{cand_ids}] "
                        f"({_tx_provenance(tx)})."
                    ),
                )
            )
            return unapplied_credit

        # Case 3: Unidentified original transaction / over-refund
        matches.append(
            TransactionMatch(
                match_id=f"MAT-{uuid4().hex[:12].upper()}",
                shadow_event_uid=None,
                posted_transaction_uid=tx.transaction_id,
                match_status=MatchStatus.UNMATCHED_POSTED,
                confidence_level=MatchConfidence.NONE,
                matched_amount=zero,
                difference_amount=tx.amount,
                difference_days=None,
                allocated_principal=zero,
                allocated_interest=zero,
                allocated_fees=zero,
                notes=_truncate_notes(
                    f"Unmatched refund {format(tx.amount, 'f')}: insufficient unapplied_credit "
                    f"({format(unapplied_credit, 'f')}) and no identifiable overpayment ({_tx_provenance(tx)})."
                ),
            )
        )
        return unapplied_credit

    @staticmethod
    def _match_remaining_posted_transactions(
        *,
        contract: LoanContract,
        eligible_txs: list[PostedTransaction],
        emi_states: list[_InstalmentState],
        reversed_tx_uids: list[str],
        policy: ReconciliationPolicyConfig,
        zero: Decimal,
        matches: list[TransactionMatch],
        consumed_tx_uids: set[str],
    ) -> None:
        has_reversal = len(reversed_tx_uids) > 0

        for tx in eligible_txs:
            if tx.transaction_id in consumed_tx_uids:
                continue
            eff = _effective_date(tx)

            if tx.transaction_type == TransactionType.LATE_FEE:
                has_late_or_unpaid = any(
                    (
                        (
                            state.event.event_date <= eff
                            and state.remaining_due > policy.amount_tolerance
                        )
                        or any(
                            m.shadow_event_uid == state.event.event_id
                            and (
                                m.match_status == MatchStatus.LATE
                                or (
                                    m.match_status
                                    in {
                                        MatchStatus.AGGREGATE,
                                        MatchStatus.MULTI_INSTALMENT,
                                    }
                                    and m.difference_days is not None
                                    and m.difference_days > policy.grace_period_days
                                )
                            )
                            for m in matches
                        )
                    )
                    for state in emi_states
                )
                consumed_tx_uids.add(tx.transaction_id)
                authorized = [
                    f
                    for f in contract.applicable_fees
                    if f.fee_type == FeeType.LATE_PAYMENT_FEE
                    and abs(tx.amount - f.amount) <= policy.amount_tolerance
                ]
                if authorized and has_late_or_unpaid:
                    matches.append(
                        TransactionMatch(
                            match_id=f"MAT-{uuid4().hex[:12].upper()}",
                            shadow_event_uid=None,
                            posted_transaction_uid=tx.transaction_id,
                            match_status=MatchStatus.MATCHED_FEE,
                            confidence_level=MatchConfidence.MEDIUM,
                            matched_amount=tx.amount,
                            difference_amount=tx.amount - authorized[0].amount,
                            difference_days=None,
                            allocated_principal=zero,
                            allocated_interest=zero,
                            allocated_fees=tx.amount,
                            notes=_truncate_notes(
                                f"Authorized late fee matching {authorized[0].fee_code} "
                                f"({_tx_provenance(tx)})."
                            ),
                        )
                    )
                else:
                    matches.append(
                        TransactionMatch(
                            match_id=f"MAT-{uuid4().hex[:12].upper()}",
                            shadow_event_uid=None,
                            posted_transaction_uid=tx.transaction_id,
                            match_status=MatchStatus.UNMATCHED_POSTED,
                            confidence_level=MatchConfidence.NONE,
                            matched_amount=zero,
                            difference_amount=tx.amount,
                            difference_days=None,
                            allocated_principal=zero,
                            allocated_interest=zero,
                            allocated_fees=zero,
                            notes=_truncate_notes(
                                f"Unexpected late fee: no matching contractual fee rule or trigger "
                                f"({_tx_provenance(tx)})."
                            ),
                        )
                    )
            elif tx.transaction_type == TransactionType.FEE_CHARGE:
                consumed_tx_uids.add(tx.transaction_id)
                allowed_types = {FeeType.PREPAYMENT_FEE, FeeType.OTHER_FEE}
                if has_reversal:
                    allowed_types.add(FeeType.BOUNCE_FEE)
                authorized = [
                    f
                    for f in contract.applicable_fees
                    if f.fee_type in allowed_types
                    and abs(tx.amount - f.amount) <= policy.amount_tolerance
                ]
                if authorized:
                    matches.append(
                        TransactionMatch(
                            match_id=f"MAT-{uuid4().hex[:12].upper()}",
                            shadow_event_uid=None,
                            posted_transaction_uid=tx.transaction_id,
                            match_status=MatchStatus.MATCHED_FEE,
                            confidence_level=MatchConfidence.MEDIUM,
                            matched_amount=tx.amount,
                            difference_amount=tx.amount - authorized[0].amount,
                            difference_days=None,
                            allocated_principal=zero,
                            allocated_interest=zero,
                            allocated_fees=tx.amount,
                            notes=_truncate_notes(
                                f"Authorized fee matching {authorized[0].fee_code} "
                                f"({_tx_provenance(tx)})."
                            ),
                        )
                    )
                else:
                    matches.append(
                        TransactionMatch(
                            match_id=f"MAT-{uuid4().hex[:12].upper()}",
                            shadow_event_uid=None,
                            posted_transaction_uid=tx.transaction_id,
                            match_status=MatchStatus.UNMATCHED_POSTED,
                            confidence_level=MatchConfidence.NONE,
                            matched_amount=zero,
                            difference_amount=tx.amount,
                            difference_days=None,
                            allocated_principal=zero,
                            allocated_interest=zero,
                            allocated_fees=zero,
                            notes=_truncate_notes(
                                f"Unexpected fee charge: no contractual authorization "
                                f"({_tx_provenance(tx)})."
                            ),
                        )
                    )
            elif tx.transaction_type == TransactionType.INTEREST_CHARGE:
                consumed_tx_uids.add(tx.transaction_id)
                same_period = [
                    s
                    for s in emi_states
                    if (s.event.event_date.year, s.event.event_date.month)
                    == (eff.year, eff.month)
                    or abs((eff - s.event.event_date).days)
                    <= policy.date_tolerance_days
                ]
                target_state = same_period[0] if same_period else None
                if target_state is not None and target_state.event.interest_component is not None:
                    expected_int = target_state.event.interest_component
                    diff_int = tx.amount - expected_int
                    if abs(diff_int) <= policy.amount_tolerance:
                        matches.append(
                            TransactionMatch(
                                match_id=f"MAT-{uuid4().hex[:12].upper()}",
                                shadow_event_uid=target_state.event.event_id,
                                posted_transaction_uid=tx.transaction_id,
                                match_status=MatchStatus.INTEREST_CONFIRMED,
                                confidence_level=MatchConfidence.MEDIUM,
                                matched_amount=tx.amount,
                                difference_amount=diff_int,
                                difference_days=(eff - target_state.event.event_date).days,
                                allocated_principal=zero,
                                allocated_interest=tx.amount,
                                allocated_fees=zero,
                                notes=_truncate_notes(
                                    f"Interest charge confirmed against {target_state.event.schedule_reference} "
                                    f"({_tx_provenance(tx)})."
                                ),
                            )
                        )
                    else:
                        matches.append(
                            TransactionMatch(
                                match_id=f"MAT-{uuid4().hex[:12].upper()}",
                                shadow_event_uid=target_state.event.event_id,
                                posted_transaction_uid=tx.transaction_id,
                                match_status=MatchStatus.UNMATCHED_POSTED,
                                confidence_level=MatchConfidence.NONE,
                                matched_amount=zero,
                                difference_amount=diff_int,
                                difference_days=(eff - target_state.event.event_date).days,
                                allocated_principal=zero,
                                allocated_interest=zero,
                                allocated_fees=zero,
                                notes=_truncate_notes(
                                    f"Interest charge {format(tx.amount, 'f')} differs from "
                                    f"{target_state.event.schedule_reference} interest {format(expected_int, 'f')} "
                                    f"({_tx_provenance(tx)})."
                                ),
                            )
                        )
                else:
                    matches.append(
                        TransactionMatch(
                            match_id=f"MAT-{uuid4().hex[:12].upper()}",
                            shadow_event_uid=None,
                            posted_transaction_uid=tx.transaction_id,
                            match_status=MatchStatus.UNMATCHED_POSTED,
                            confidence_level=MatchConfidence.NONE,
                            matched_amount=zero,
                            difference_amount=tx.amount,
                            difference_days=None,
                            allocated_principal=zero,
                            allocated_interest=zero,
                            allocated_fees=zero,
                            notes=_truncate_notes(
                                f"Unmatched interest charge with no matching monthly instalment "
                                f"({_tx_provenance(tx)})."
                            ),
                        )
                    )
            elif tx.transaction_type == TransactionType.PRINCIPAL_ADJUSTMENT:
                consumed_tx_uids.add(tx.transaction_id)
                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=None,
                        posted_transaction_uid=tx.transaction_id,
                        match_status=MatchStatus.AMBIGUOUS_PRINCIPAL_ADJUSTMENT,
                        confidence_level=MatchConfidence.LOW,
                        matched_amount=zero,
                        difference_amount=tx.amount,
                        difference_days=None,
                        allocated_principal=zero,
                        allocated_interest=zero,
                        allocated_fees=zero,
                        notes=_truncate_notes(
                            f"Principal adjustment lacks debit/credit direction under "
                            f"{policy.principal_adjustment_mode.value} ({_tx_provenance(tx)})."
                        ),
                    )
                )
            else:
                consumed_tx_uids.add(tx.transaction_id)
                matches.append(
                    TransactionMatch(
                        match_id=f"MAT-{uuid4().hex[:12].upper()}",
                        shadow_event_uid=None,
                        posted_transaction_uid=tx.transaction_id,
                        match_status=MatchStatus.UNMATCHED_POSTED,
                        confidence_level=MatchConfidence.NONE,
                        matched_amount=zero,
                        difference_amount=tx.amount,
                        difference_days=None,
                        allocated_principal=zero,
                        allocated_interest=zero,
                        allocated_fees=zero,
                        notes=_truncate_notes(
                            f"Unmatched posted transaction ({tx.transaction_type.value}; "
                            f"{_tx_provenance(tx)})."
                        ),
                    )
                )
