"""Compare payments, fees and other statement rows with the floating-rate Shadow Ledger.

Reuses the existing deterministic matching engine (payments to instalments, partial / late / multi-instalment
payments, duplicates, reversals, refunds, contractual fees) by presenting the floating ledger to it as a
Shadow Ledger run. Interest rows are NOT passed to it: interest is verified period by period (and with the rate
reasoning) by the rate-verification module, so matching them here would duplicate and contradict that analysis.

Every row is then classified three ways:
  CONTRACTUALLY_EXPLAINED       it agrees with what the confirmed terms and recorded fees say;
  REQUIRES_CLARIFICATION        it differs, or can be read several ways, and needs an explanation from the lender;
  UNSUPPORTED_BY_EVIDENCE       a charge with no basis in the recorded contract fees or any document proposal.
Classification describes the available evidence. It is not a finding that anything is wrong.
"""

from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from app.core.config import DayCountConvention
from app.services.contract.domain import FeeType, LoanContract
from app.services.floating.domain import FloatingLedger
from app.services.matching.domain import MatchStatus
from app.services.matching.service import TransactionMatchingService
from app.services.reconciliation.policy import ReconciliationPolicyConfig
from app.services.shadow_ledger.domain import ShadowEventType, ShadowLedgerEvent, ShadowLedgerRun, ShadowLedgerStatus
from app.services.transactions.domain import PostedTransaction, TransactionType
from app.utils.decimal_math import quantize_money

EXPLAINED = "CONTRACTUALLY_EXPLAINED"
CLARIFY = "REQUIRES_CLARIFICATION"
UNSUPPORTED = "UNSUPPORTED_BY_EVIDENCE"

_EXPLAINED = {MatchStatus.EXACT, MatchStatus.WITHIN_TOLERANCE, MatchStatus.MATCHED_FEE, MatchStatus.INTEREST_CONFIRMED}
_INFO = {MatchStatus.NOT_YET_DUE, MatchStatus.INFO_INITIAL_BALANCE, MatchStatus.EXCLUDED_BY_SCOPE}
_DOC_KEYWORDS = {
    TransactionType.LATE_FEE: ("late", "penal"),
    TransactionType.FEE_CHARGE: ("processing", "administrative", "prepayment", "foreclosure", "cheque", "bounce", "penal"),
    TransactionType.OTHER: ("processing", "administrative", "prepayment", "foreclosure", "cheque", "bounce", "penal", "late"),
}

WHAT_TO_ASK = {
    MatchStatus.UNMATCHED_EXPECTED: "Please confirm whether the instalment due {date} was received and, if so, the date and amount credited.",
    MatchStatus.PARTIAL: "Please explain why only part of the instalment due {date} was credited, and how the shortfall was treated.",
    MatchStatus.LATE: "Please confirm the date the payment for the instalment due {date} was credited and whether any late charge was applied.",
    MatchStatus.DUPLICATE_SUSPECTED: "Please confirm whether the payment of {amount} on {date} (statement row {row}) was applied twice, and how it was allocated.",
    MatchStatus.EXCESS: "Please explain how the amount above the instalment on {date} was applied.",
    MatchStatus.UNMATCHED_POSTED: "Please explain the basis for the {amount} charge posted on {date} (statement row {row}), citing the contract clause.",
}


def build_floating_shadow_run(contract: LoanContract, ledger: FloatingLedger) -> ShadowLedgerRun:
    """Present the floating ledger to the matching engine. Contingent fees are not generated, as in the fixed engine."""
    prec, mode = contract.rounding_policy.monetary_precision, contract.rounding_policy.rounding_mode
    zero = quantize_money(Decimal("0"), prec, mode)
    principal = quantize_money(contract.principal_amount, prec, mode)
    events: list[ShadowLedgerEvent] = []
    now = datetime.now(timezone.utc)

    def ev(seq, d, typ, amt, pc, ic, op, cl, adj, ref, inst, fee, desc) -> ShadowLedgerEvent:
        return ShadowLedgerEvent(
            event_id=f"SLE-{uuid4().hex[:16].upper()}", contract_id=contract.contract_id, event_sequence=seq, event_date=d,
            event_type=typ, expected_amount=amt, principal_component=pc, interest_component=ic, opening_principal_balance=op,
            closing_principal_balance=cl, rounding_adjustment=adj, currency=contract.currency,
            policy_version="floating-1.0", schedule_reference=ref, instalment_number=inst, fee_code=fee, description=desc, created_at=now)

    seq = 1
    events.append(ev(seq, contract.disbursement_date, ShadowEventType.DISBURSEMENT, principal, principal, None, zero, principal, zero,
                     "DISBURSEMENT", None, None, "Contractual principal disbursement"))
    total_fees = zero
    for fee in contract.applicable_fees:
        if fee.fee_type != FeeType.PROCESSING_FEE:
            continue
        amt = quantize_money(fee.amount, prec, mode)
        total_fees += amt
        seq += 1
        events.append(ev(seq, contract.disbursement_date, ShadowEventType.CONTRACTUAL_FEE, amt, None, None, principal, principal, zero,
                         f"FEE:{fee.fee_code}", None, fee.fee_code, fee.description or "Contractual PROCESSING_FEE"))
    for r in ledger.rows:
        seq += 1
        events.append(ev(seq, r.due_date, ShadowEventType.SCHEDULED_EMI, r.scheduled_payment, r.principal_component, r.interest_component,
                         r.opening_balance, r.closing_balance, r.rounding_adjustment, f"FLOAT:INST-{r.instalment_number:03d}",
                         r.instalment_number, None, f"Scheduled EMI {r.instalment_number}/{ledger.instalments}"))
    return ShadowLedgerRun(
        run_id=f"FSR-{ledger.calculation_fingerprint[:12].upper()}", contract_id=contract.contract_id, generated_at=now,
        policy_version="floating-1.0", schedule_run_id=None, contract_snapshot={"floating_fingerprint": ledger.calculation_fingerprint},
        contract_snapshot_hash=ledger.calculation_fingerprint, total_events=len(events), emi_amount=ledger.rows[0].scheduled_payment,
        total_expected_principal=principal, total_expected_interest=ledger.total_interest, total_expected_fees=total_fees,
        total_expected_payable=ledger.total_paid + total_fees, final_instalment_adjustment=ledger.rows[-1].rounding_adjustment,
        generation_status=ShadowLedgerStatus.COMPLETED, events=tuple(events))


def _f(d) -> str | None:
    return None if d is None else format(d, "f")


def reconcile_payments(
    contract: LoanContract,
    ledger: FloatingLedger,
    transactions: list[PostedTransaction],
    policy: ReconciliationPolicyConfig,
    *,
    as_of_date: date,
    document_charges: list[dict],
    lender_reported_outstanding: Decimal | None,
) -> dict:
    # The matching stage never computes interest, so day count is irrelevant to it; the floating terms carry the real one.
    contract_for_matching = replace(contract, day_count_convention=DayCountConvention.EQUAL_MONTHLY)
    shadow = build_floating_shadow_run(contract_for_matching, ledger)
    non_interest = [t for t in transactions if t.transaction_type != TransactionType.INTEREST_CHARGE]
    result = TransactionMatchingService().match_transactions(
        contract=contract_for_matching, shadow_run=shadow, transactions=non_interest, policy=policy, as_of_date=as_of_date)
    ev_by_id = {e.event_id: e for e in shadow.events}
    tx_by_id = {t.transaction_id: t for t in non_interest}
    zero = quantize_money(Decimal("0"), policy.monetary_precision, policy.rounding_mode)

    items: list[dict] = []
    informational = {"not_yet_due": 0, "excluded_by_scope": 0, "initial_balance": 0}
    for m in result.matches:
        if m.match_status in _INFO:
            key = {MatchStatus.NOT_YET_DUE: "not_yet_due", MatchStatus.EXCLUDED_BY_SCOPE: "excluded_by_scope"}.get(m.match_status, "initial_balance")
            informational[key] += 1
            continue
        event = ev_by_id.get(m.shadow_event_uid) if m.shadow_event_uid else None
        tx = tx_by_id.get(m.posted_transaction_uid) if m.posted_transaction_uid else None
        inst = event.instalment_number if event else None
        classification, reason, doc_refs = EXPLAINED, "Agrees with the confirmed terms and recorded fees.", []
        if m.match_status not in _EXPLAINED:
            classification, reason = CLARIFY, m.notes or m.match_status.value
            if m.match_status == MatchStatus.UNMATCHED_POSTED and tx is not None and tx.transaction_type in _DOC_KEYWORDS:
                kws = _DOC_KEYWORDS[tx.transaction_type]
                doc_refs = [c for c in document_charges if any(k in c["value"].lower() for k in kws)]
                if doc_refs:
                    reason = ("No fee of this amount is recorded for the contract, but an uploaded document mentions a related charge "
                              "(listed). Whether it applies, and on what basis, is unverified.")
                else:
                    classification = UNSUPPORTED
                    reason = ("No fee of this type and amount is recorded for the contract, and no uploaded document proposes a related "
                              "charge. This does not show the charge is wrong, only that no contractual evidence for it is on file.")
        d = (event.event_date if event else (tx.value_date or tx.transaction_date if tx else None))
        question = None
        if classification != EXPLAINED:
            tmpl = WHAT_TO_ASK.get(m.match_status)
            if tmpl:
                question = tmpl.format(date=d.isoformat() if d else "?", amount=_f(tx.amount) if tx else "", row=tx.source_row_number if tx else "")
        items.append({
            "match_id": m.match_id, "match_status": m.match_status.value, "confidence": m.confidence_level.value,
            "classification": classification, "reason": reason, "document_references": doc_refs, "question_for_lender": question,
            "instalment_number": inst, "expected_date": event.event_date.isoformat() if event else None,
            "expected_amount": _f(event.expected_amount) if event else None,
            "matched_amount": _f(m.matched_amount), "difference_amount": _f(m.difference_amount), "difference_days": m.difference_days,
            "allocated_principal": _f(m.allocated_principal), "allocated_interest": _f(m.allocated_interest), "allocated_fees": _f(m.allocated_fees),
            "statement_row": None if tx is None else {
                "transaction_id": tx.transaction_id, "date": (tx.value_date or tx.transaction_date).isoformat(), "type": tx.transaction_type.value,
                "amount": _f(tx.amount), "source_file": tx.source_file, "source_row_number": tx.source_row_number,
                "external_reference": tx.external_reference},
            "notes": m.notes})

    counts = {EXPLAINED: 0, CLARIFY: 0, UNSUPPORTED: 0}
    for i in items:
        counts[i["classification"]] += 1

    due_rows = [r for r in ledger.rows if r.due_date <= as_of_date]
    expected_closing = due_rows[-1].closing_balance if due_rows else quantize_money(contract.principal_amount, policy.monetary_precision, policy.rounding_mode)
    allocated_principal = sum((m.allocated_principal for m in result.matches), zero)
    scheduled_principal_due = sum((r.principal_component for r in due_rows), zero)
    implied = quantize_money(contract.principal_amount, policy.monetary_precision, policy.rounding_mode) - allocated_principal
    posted_payments = sum((t.amount for t in non_interest if t.transaction_type == TransactionType.PAYMENT and (t.value_date or t.transaction_date) <= as_of_date), zero)
    due_total = sum((r.scheduled_payment for r in due_rows), zero)
    balance = {
        "expected_outstanding_principal_at_as_of": _f(expected_closing),
        "scheduled_principal_due_to_date": _f(scheduled_principal_due),
        "principal_allocated_by_matched_payments": _f(allocated_principal),
        "principal_implied_by_matched_payments": _f(implied),
        "implied_minus_expected": _f(implied - expected_closing),
        "scheduled_payments_due_to_date": _f(due_total),
        "payments_posted_to_date": _f(posted_payments),
        "unapplied_credit": _f(result.unapplied_credit),
        "basis": ("DERIVED: starting principal less the principal portion of each matched payment, using the expected split of each "
                  "instalment. It does not re-accrue extra interest on any shortfall and is not a lender-reported balance."),
        "lender_reported_outstanding": _f(lender_reported_outstanding),
        "lender_reported_minus_expected": _f(lender_reported_outstanding - expected_closing) if lender_reported_outstanding is not None else None,
        "lender_reported_minus_implied": _f(lender_reported_outstanding - implied) if lender_reported_outstanding is not None else None,
        "lender_balance_note": (None if lender_reported_outstanding is not None else
                                "The statement carries no balance column. Supply the lender's reported outstanding principal for the as-of date to compare it."),
    }
    return {
        "as_of_date": as_of_date.isoformat(),
        "floating_run_fingerprint": ledger.calculation_fingerprint,
        "scope": ["PAYMENT", "FEE_CHARGE", "LATE_FEE", "REVERSAL", "REFUND", "PRINCIPAL_ADJUSTMENT", "OTHER"],
        "interest_rows_excluded": sum(1 for t in transactions if t.transaction_type == TransactionType.INTEREST_CHARGE),
        "interest_note": "Interest charges are verified in the rate verification, not here.",
        "policy": policy.to_snapshot_dict(),
        "summary": {"total_rows_compared": len(non_interest), "items": len(items), "by_classification": counts,
                    "matched": result.matched_count, "unmatched_expected": result.unmatched_expected_count,
                    "unmatched_posted": result.unmatched_posted_count, "informational": informational,
                    "duplicate_suspected": len(result.duplicate_suspected_uids), "reversed": len(result.reversed_transaction_uids)},
        "items": items, "balance": balance,
        "assumptions": [
            "Payments are matched to instalments by the existing deterministic engine (oldest instalment first), using the floating ledger's expected amounts.",
            "Processing fees are treated as outside the statement scope unless the policy says otherwise; late, bounce and other fees need a recorded contractual fee to be 'explained'.",
            "Classification reflects the evidence on file; a charge may be valid under a document that has not been uploaded.",
        ],
    }
