"""Counterfactual Causal Fault Debugger for LedgerTwin (7-fault library).

Tests deterministic Decimal rule mutations against observed statement variances
to rank the minimal causal explanation down to ₹0.01 without using binary floats.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import RoundingMode
from app.models.transaction import PostedTransactionRecord
from app.schemas.rules import FaultDebugRequest, FaultDebugResponse, FaultHypothesisResponse
from app.services.amortization.service import AmortizationService
from app.services.contract.repository import ContractRepository
from app.utils.decimal_math import quantize_money


def _q2(val: Decimal) -> Decimal:
    return quantize_money(val, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)


def _daily_interest(principal: Decimal, annual_rate: Decimal, days: int) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 34
        ctx.rounding = ROUND_HALF_EVEN
        raw = principal * annual_rate * Decimal(days) / Decimal("365")
    return _q2(raw)


def _monthly_interest(principal: Decimal, annual_rate: Decimal) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 34
        ctx.rounding = ROUND_HALF_EVEN
        raw = principal * (annual_rate / Decimal("12"))
    return _q2(raw)


class CounterfactualFaultDebuggerService:
    """Ranks minimal causal explanations from the 7-fault library down to ₹0.01."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._amort = AmortizationService()

    def debug_loan(self, loan_id: str, req: FaultDebugRequest) -> FaultDebugResponse:
        repo = ContractRepository(self.db)
        contract_rec = repo.get_record_by_contract_id(loan_id)
        domain_contract = repo.to_domain(contract_rec)
        schedule = self._amort.build_expected_schedule(domain_contract)

        txs = list(
            self.db.scalars(
                select(PostedTransactionRecord)
                .where(PostedTransactionRecord.loan_contract_id == contract_rec.id)
                .order_by(PostedTransactionRecord.transaction_date.asc(), PostedTransactionRecord.id.asc())
            ).all()
        )

        as_of = req.as_of_date or (max((t.transaction_date for t in txs), default=domain_contract.first_payment_date))
        due_items = [item for item in schedule.items if item.due_date <= as_of]
        expected_emi_total = _q2(sum((item.scheduled_payment for item in due_items), Decimal("0.00")))
        expected_fee_total = _q2(sum((f.amount for f in domain_contract.applicable_fees), Decimal("0.00")))
        expected_baseline = _q2(expected_emi_total + expected_fee_total)

        interest_charges = [t for t in txs if t.transaction_type == "INTEREST_CHARGE"]
        fee_charges = [t for t in txs if t.transaction_type in {"FEE_CHARGE", "LATE_FEE"}]
        payments = [t for t in txs if t.transaction_type == "PAYMENT"]
        reversals = [t for t in txs if t.transaction_type == "REVERSAL"]

        posted_interest_extra = _q2(sum((t.amount for t in interest_charges), Decimal("0.00")))
        posted_fee_total = _q2(sum((t.amount for t in fee_charges), Decimal("0.00")))
        uncontracted_fees = max(Decimal("0.00"), _q2(posted_fee_total - expected_fee_total))
        net_payments = _q2(
            sum((t.amount for t in payments), Decimal("0.00"))
            - sum((t.amount for t in reversals), Decimal("0.00"))
        )

        # Distinguish advance curtailment payments paired with extra interest vs pure over-deducted EMIs.
        payment_overage = max(Decimal("0.00"), _q2(net_payments - expected_emi_total))
        observed_variance = _q2(posted_interest_extra + uncontracted_fees)
        if observed_variance == Decimal("0.00") and payment_overage > Decimal("0.00"):
            observed_variance = payment_overage
        observed_statement_total = _q2(expected_baseline + observed_variance)

        tol = req.tolerance
        candidates: list[dict[str, Any]] = []

        def _record(
            *,
            code: str,
            name: str,
            explained: Decimal,
            evidence: str,
            priority_tiebreak: int,
        ) -> None:
            residual = _q2((observed_variance - explained).copy_abs())
            if observed_variance > Decimal("0.00") and residual <= tol:
                fit_status = "EXACT_MATCH"
            elif observed_variance > Decimal("0.00") and Decimal("0.00") < explained < observed_variance + tol:
                fit_status = "PARTIAL_FIT"
            else:
                fit_status = "NO_FIT"
            candidates.append(
                {
                    "fault_code": code,
                    "fault_name": name,
                    "fit_status": fit_status,
                    "explained_variance": _q2(explained),
                    "residual_variance": residual,
                    "plain_language_evidence": evidence,
                    "tiebreak": priority_tiebreak,
                }
            )

        # 1. WRONG_START_DATE (sanction date vs disbursement date)
        wrong_start_exp = Decimal("0.00")
        wrong_start_days = 0
        if req.sanction_date is not None and req.sanction_date < domain_contract.disbursement_date:
            wrong_start_days = (domain_contract.disbursement_date - req.sanction_date).days
            wrong_start_exp = _daily_interest(
                domain_contract.principal_amount, domain_contract.annual_interest_rate, wrong_start_days
            )
        else:
            pre_txs = [
                t for t in interest_charges if t.value_date is not None and t.value_date < domain_contract.disbursement_date
            ]
            if pre_txs:
                wrong_start_days = (domain_contract.disbursement_date - pre_txs[0].value_date).days  # type: ignore[operator]
                wrong_start_exp = _daily_interest(
                    domain_contract.principal_amount, domain_contract.annual_interest_rate, wrong_start_days
                )
            elif posted_interest_extra > Decimal("0.00"):
                best_d, best_val, best_res = 0, Decimal("0.00"), observed_variance
                for d in range(1, 61):
                    cand = _daily_interest(
                        domain_contract.principal_amount, domain_contract.annual_interest_rate, d
                    )
                    res = (observed_variance - cand).copy_abs()
                    if res < best_res:
                        best_d, best_val, best_res = d, cand, res
                if best_res <= tol:
                    wrong_start_days, wrong_start_exp = best_d, best_val
        _record(
            code="WRONG_START_DATE",
            name="Wrong interest start date (sanction vs disbursement)",
            explained=wrong_start_exp,
            evidence=(
                f"Pre-disbursement daily interest for {wrong_start_days} days on ₹{domain_contract.principal_amount} "
                f"explains ₹{wrong_start_exp}."
                if wrong_start_exp > Decimal("0.00")
                else "No pre-disbursement interest period explains the variance."
            ),
            priority_tiebreak=1,
        )

        # 2. FULL_MONTH_FOR_PARTIAL_MONTH
        full_month_int = _monthly_interest(
            domain_contract.principal_amount, domain_contract.annual_interest_rate
        )
        partial_exp = Decimal("0.00")
        partial_days_used = 0
        if req.partial_month_days is not None:
            partial_days_used = req.partial_month_days
            pro_rata = _daily_interest(
                domain_contract.principal_amount, domain_contract.annual_interest_rate, partial_days_used
            )
            partial_exp = max(Decimal("0.00"), _q2(full_month_int - pro_rata))
        elif posted_interest_extra > Decimal("0.00"):
            best_d, best_val, best_res = 0, Decimal("0.00"), observed_variance
            for d in range(1, 30):
                pro_rata = _daily_interest(
                    domain_contract.principal_amount, domain_contract.annual_interest_rate, d
                )
                cand = max(Decimal("0.00"), _q2(full_month_int - pro_rata))
                res = (observed_variance - cand).copy_abs()
                if res < best_res:
                    best_d, best_val, best_res = d, cand, res
            if best_res <= tol:
                partial_days_used, partial_exp = best_d, best_val
        _record(
            code="FULL_MONTH_FOR_PARTIAL_MONTH",
            name="Full-month interest charged for partial broken period",
            explained=partial_exp,
            evidence=(
                f"Charging a full month (₹{full_month_int}) instead of {partial_days_used}-day pro-rata interest "
                f"produces ₹{partial_exp} excess."
                if partial_exp > Decimal("0.00")
                else "No partial-month overcharge matches the observed variance."
            ),
            priority_tiebreak=2,
        )

        # 3. IGNORED_ADVANCE_INSTALMENT
        adv_exp = Decimal("0.00")
        adv_months = 0
        adv_amt = Decimal("0.00")
        if payment_overage > Decimal("0.00") and posted_interest_extra > Decimal("0.00"):
            adv_amt = payment_overage
            monthly_on_adv = _monthly_interest(adv_amt, domain_contract.annual_interest_rate)
            best_m, best_val, best_res = 0, Decimal("0.00"), observed_variance
            for m in range(1, min(13, domain_contract.tenure_months + 1)):
                cand = _q2(monthly_on_adv * Decimal(m))
                res = (observed_variance - cand).copy_abs()
                if res < best_res:
                    best_m, best_val, best_res = m, cand, res
            if best_val > Decimal("0.00"):
                adv_months, adv_exp = best_m, best_val
        _record(
            code="IGNORED_ADVANCE_INSTALMENT",
            name="Ignored advance instalment / principal curtailment",
            explained=adv_exp,
            evidence=(
                f"Ignoring advance payment of ₹{adv_amt} across {adv_months} month(s) generates ₹{adv_exp} excess interest."
                if adv_exp > Decimal("0.00")
                else "No advance curtailment interest mismatch detected in payments."
            ),
            priority_tiebreak=1 if adv_exp > Decimal("0.00") and (observed_variance - adv_exp).copy_abs() <= tol else 3,
        )

        # 4. DELAYED_FLOATING_RESET
        reset_exp = Decimal("0.00")
        reset_bps = Decimal("0")
        reset_delay = 0
        bps_candidates = [req.benchmark_rate_cut_bps] if req.benchmark_rate_cut_bps else [Decimal("25"), Decimal("50"), Decimal("75"), Decimal("100")]
        delay_candidates = [req.reset_delay_months] if req.reset_delay_months else [1, 2, 3, 4, 6]
        if posted_interest_extra > Decimal("0.00"):
            best_res = observed_variance
            for item in schedule.items[: min(12, len(schedule.items))]:
                for bps in bps_candidates:
                    rate_cut = bps / Decimal("10000")
                    for delay in delay_candidates:
                        cand = _q2(_monthly_interest(item.opening_balance, rate_cut) * Decimal(delay))
                        res = (observed_variance - cand).copy_abs()
                        if res < best_res:
                            best_res = res
                            reset_exp, reset_bps, reset_delay = cand, bps, delay
            if best_res > tol:
                reset_exp = Decimal("0.00")
        _record(
            code="DELAYED_FLOATING_RESET",
            name="Delayed floating-rate benchmark reset",
            explained=reset_exp,
            evidence=(
                f"Delaying a {reset_bps} bps benchmark reduction by {reset_delay} month(s) yields ₹{reset_exp} excess interest."
                if reset_exp > Decimal("0.00")
                else "No delayed floating-rate reset mutation matched within tolerance."
            ),
            priority_tiebreak=4,
        )

        # 5. PENAL_CHARGE_CAPITALISATION
        penal_cap_exp = Decimal("0.00")
        penal_cap_months = 0
        if uncontracted_fees > Decimal("0.00") and posted_interest_extra > Decimal("0.00"):
            monthly_on_fee = _monthly_interest(uncontracted_fees, domain_contract.annual_interest_rate)
            best_m, best_val, best_res = 0, Decimal("0.00"), observed_variance
            for m in range(1, min(13, domain_contract.tenure_months + 1)):
                cand = _q2(uncontracted_fees + monthly_on_fee * Decimal(m))
                res = (observed_variance - cand).copy_abs()
                if res < best_res:
                    best_m, best_val, best_res = m, cand, res
            if best_val > Decimal("0.00"):
                penal_cap_months, penal_cap_exp = best_m, best_val
        _record(
            code="PENAL_CHARGE_CAPITALISATION",
            name="Penal charge improperly capitalised into principal",
            explained=penal_cap_exp,
            evidence=(
                f"Capitalising ₹{uncontracted_fees} fee and compounding interest for {penal_cap_months} month(s) "
                f"explains ₹{penal_cap_exp}."
                if penal_cap_exp > Decimal("0.00")
                else "No capitalised penal fee + compounded interest combination observed."
            ),
            priority_tiebreak=2,
        )

        # 6. UNEXPECTED_OR_MISAPPLIED_FEE
        _record(
            code="UNEXPECTED_OR_MISAPPLIED_FEE",
            name="Unexpected or uncontracted fee charge",
            explained=uncontracted_fees,
            evidence=(
                f"Statement contains ₹{uncontracted_fees} in uncontracted fee/late charges."
                if uncontracted_fees > Decimal("0.00")
                else "No uncontracted fee charges posted."
            ),
            priority_tiebreak=1 if posted_interest_extra == Decimal("0.00") else 6,
        )

        # 7. WRONG_PAYMENT_ALLOCATION_ORDER
        alloc_exp = Decimal("0.00")
        if posted_interest_extra > Decimal("0.00") and uncontracted_fees == Decimal("0.00"):
            # Test misallocation of a standard ₹500 fee / principal-first waterfall over 1..6 months.
            for probe_amt in (Decimal("500.00"), Decimal("1000.00"), schedule.emi_amount):
                monthly_probe = _monthly_interest(probe_amt, domain_contract.annual_interest_rate)
                for m in range(1, 7):
                    cand = _q2(monthly_probe * Decimal(m))
                    if (observed_variance - cand).copy_abs() <= tol:
                        alloc_exp = cand
                        break
                if alloc_exp > Decimal("0.00"):
                    break
        _record(
            code="WRONG_PAYMENT_ALLOCATION_ORDER",
            name="Wrong payment allocation waterfall order",
            explained=alloc_exp,
            evidence=(
                f"Applying payments out of contractual order ({domain_contract.payment_allocation_order.value}) "
                f"produces ₹{alloc_exp} cascading interest."
                if alloc_exp > Decimal("0.00")
                else "Alternative payment allocation waterfall did not reproduce observed variance."
            ),
            priority_tiebreak=5,
        )

        fit_order = {"EXACT_MATCH": 0, "PARTIAL_FIT": 1, "NO_FIT": 2}
        candidates.sort(
            key=lambda c: (
                fit_order[c["fit_status"]],
                c["residual_variance"],
                c["tiebreak"],
            )
        )

        ranked = [
            FaultHypothesisResponse(
                rank=idx,
                fault_code=c["fault_code"],
                fault_name=c["fault_name"],
                fit_status=c["fit_status"],
                explained_variance=c["explained_variance"],
                residual_variance=c["residual_variance"],
                plain_language_evidence=c["plain_language_evidence"],
            )
            for idx, c in enumerate(candidates, start=1)
        ]

        return FaultDebugResponse(
            loan_id=contract_rec.contract_id,
            observed_variance=observed_variance,
            expected_baseline_total=expected_baseline,
            observed_statement_total=observed_statement_total,
            top_hypothesis=ranked[0] if ranked else None,
            hypotheses=ranked,
        )
