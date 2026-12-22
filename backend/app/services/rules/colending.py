"""Quad-Twin Co-Lending State Machine (Jan 1, 2026 Co-Lending Directions).

All monetary and interest allocations use strict Python ``decimal.Decimal``
arithmetic (``ROUND_HALF_UP`` at 2 decimal places) with zero binary ``float``.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_EVEN, localcontext
import json
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.models.rules import CoLendingReconciliationRecord
from app.schemas.rules import (
    CoLendingReconcileRequest,
    CoLendingReconcileResponse,
    CoLendingSchedulePeriod,
)
from app.services.amortization.service import AmortizationService
from app.services.audit.edit_log import AuditEditLogService
from app.services.contract.domain import LoanContract, PaymentFrequency, RoundingPolicy
from app.utils.decimal_math import quantize_money


def _q2(val: Decimal) -> Decimal:
    return quantize_money(val, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)


def _q4(val: Decimal) -> Decimal:
    return quantize_money(val, precision=4, rounding_mode=RoundingMode.ROUND_HALF_UP)


class CoLendingStateMachineService:
    """Computes the 4-ledger Co-Lending split and Ind AS 109 rounding reconciliation."""

    def __init__(self, db: Session | None = None) -> None:
        self.db = db
        self._amort = AmortizationService()

    def reconcile(
        self, req: CoLendingReconcileRequest, *, actor_id: str = "system"
    ) -> CoLendingReconcileResponse:
        principal = _q2(req.principal_amount)
        bank_share_frac = req.bank_share_pct / Decimal("100")
        nbfc_share_frac = req.nbfc_share_pct / Decimal("100")
        bank_rate_frac = req.bank_rate_pct / Decimal("100")
        nbfc_rate_frac = req.nbfc_rate_pct / Decimal("100")

        with localcontext() as ctx:
            ctx.prec = 34
            ctx.rounding = ROUND_HALF_EVEN
            blended_rate_pct_raw = (bank_share_frac * req.bank_rate_pct) + (
                nbfc_share_frac * req.nbfc_rate_pct
            )
            blended_rate_frac = blended_rate_pct_raw / Decimal("100")

        blended_rate_pct = (
            _q2(blended_rate_pct_raw)
            if blended_rate_pct_raw == _q2(blended_rate_pct_raw)
            else _q4(blended_rate_pct_raw)
        )

        contract = LoanContract(
            contract_id=req.loan_id.strip(),
            principal_amount=principal,
            annual_interest_rate=blended_rate_frac,
            tenure_months=req.tenure_months,
            disbursement_date=req.disbursement_date,
            first_payment_date=req.first_payment_date,
            payment_frequency=PaymentFrequency.MONTHLY,
            currency="INR",
            day_count_convention=DayCountConvention.EQUAL_MONTHLY,
            rounding_policy=RoundingPolicy(
                rounding_mode=RoundingMode.ROUND_HALF_UP,
                monetary_precision=2,
            ),
            payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
            applicable_fees=(),
        )
        schedule = self._amort.build_expected_schedule(contract)

        periods: list[CoLendingSchedulePeriod] = []
        total_bank_interest = Decimal("0.00")
        total_nbfc_interest = Decimal("0.00")

        with localcontext() as ctx:
            ctx.prec = 34
            ctx.rounding = ROUND_HALF_EVEN
            bank_monthly_rate = bank_rate_frac / Decimal("12")
            nbfc_monthly_rate = nbfc_rate_frac / Decimal("12")

        for item in schedule.items:
            bank_opening = _q2(item.opening_balance * bank_share_frac)
            nbfc_opening = _q2(item.opening_balance - bank_opening)

            bank_int = _q2(bank_opening * bank_monthly_rate)
            nbfc_int = _q2(nbfc_opening * nbfc_monthly_rate)
            delta = _q2((bank_int + nbfc_int) - item.interest_component)

            total_bank_interest = _q2(total_bank_interest + bank_int)
            total_nbfc_interest = _q2(total_nbfc_interest + nbfc_int)

            periods.append(
                CoLendingSchedulePeriod(
                    instalment_number=item.instalment_number,
                    due_date=item.due_date,
                    borrower_emi=item.scheduled_payment,
                    borrower_interest=item.interest_component,
                    borrower_principal=item.principal_component,
                    bank_interest=bank_int,
                    nbfc_interest=nbfc_int,
                    rounding_delta=delta,
                )
            )

        m1 = periods[0]
        m1_bank_principal = _q2(principal * bank_share_frac)
        m1_nbfc_principal = _q2(principal - m1_bank_principal)
        m1_sum_partner = _q2(m1.bank_interest + m1.nbfc_interest)

        with localcontext() as ctx:
            ctx.prec = 34
            ctx.rounding = ROUND_HALF_EVEN
            bank_int_share_pct = _q2(
                (m1.bank_interest * Decimal("100")) / m1.borrower_interest
            ) if m1.borrower_interest > Decimal("0") else Decimal("0.00")
            nbfc_int_share_pct = _q2(
                (m1.nbfc_interest * Decimal("100")) / m1.borrower_interest
            ) if m1.borrower_interest > Decimal("0") else Decimal("0.00")
            m1_servicing_fee = _q2(
                m1_bank_principal * (req.servicing_fee_pct / Decimal("100")) / Decimal("12")
            )

        naive_bank_m1 = _q2(m1.borrower_interest * bank_share_frac)
        naive_nbfc_m1 = _q2(m1.borrower_interest * nbfc_share_frac)
        total_tenure_delta = _q2((total_bank_interest + total_nbfc_interest) - schedule.total_interest)

        borrower_twin = {
            "principal_amount": format(principal, "f"),
            "blended_annual_rate_pct": format(blended_rate_pct, "f"),
            "emi_amount": format(schedule.emi_amount, "f"),
            "month_1_interest": format(m1.borrower_interest, "f"),
            "month_1_principal": format(m1.borrower_principal, "f"),
            "total_interest": format(schedule.total_interest, "f"),
            "total_payable": format(schedule.total_payable, "f"),
        }
        originator_nbfc_twin = {
            "retained_share_pct": format(req.nbfc_share_pct, "f"),
            "retention_minimum_10pct_compliant": req.nbfc_share_pct >= Decimal("10"),
            "retained_principal": format(m1_nbfc_principal, "f"),
            "nbfc_rate_pct": format(req.nbfc_rate_pct, "f"),
            "month_1_interest": format(m1.nbfc_interest, "f"),
            "effective_interest_share_pct": format(nbfc_int_share_pct, "f"),
            "total_interest_over_tenure": format(total_nbfc_interest, "f"),
            "servicing_fee_pct": format(req.servicing_fee_pct, "f"),
            "month_1_servicing_fee": format(m1_servicing_fee, "f"),
        }
        partner_bank_twin = {
            "funded_share_pct": format(req.bank_share_pct, "f"),
            "funded_principal": format(m1_bank_principal, "f"),
            "bank_rate_pct": format(req.bank_rate_pct, "f"),
            "month_1_interest": format(m1.bank_interest, "f"),
            "effective_interest_share_pct": format(bank_int_share_pct, "f"),
            "total_interest_over_tenure": format(total_bank_interest, "f"),
            "funding_lag_days": req.funding_lag_days,
            "funding_window_15d_compliant": req.funding_lag_days <= 15,
            "sma_npa_sync_lag_business_days": req.sma_npa_sync_lag_business_days,
            "next_working_day_sma_npa_compliant": req.sma_npa_sync_lag_business_days <= 1,
        }
        ind_as_109_twin = {
            "month_1_borrower_interest": format(m1.borrower_interest, "f"),
            "month_1_bank_plus_nbfc_interest": format(m1_sum_partner, "f"),
            "month_1_rounding_delta": format(m1.rounding_delta, "f"),
            "total_tenure_borrower_interest": format(schedule.total_interest, "f"),
            "total_tenure_partner_sum_interest": format(_q2(total_bank_interest + total_nbfc_interest), "f"),
            "total_tenure_rounding_delta": format(total_tenure_delta, "f"),
            "eir_eis_allocation_note": (
                f"Ind AS 109 EIR/EIS split: Bank recognizes {bank_int_share_pct}% (₹{m1.bank_interest}) and "
                f"NBFC recognizes {nbfc_int_share_pct}% (₹{m1.nbfc_interest}) of Month-1 interest based on "
                f"differential funding yields, leaving a ₹{m1.rounding_delta} rounding reconciliation residual "
                "booked to the rounding suspense account."
            ),
            "naive_split_comparison": {
                "naive_bank_interest": format(naive_bank_m1, "f"),
                "naive_nbfc_interest": format(naive_nbfc_m1, "f"),
                "bank_overstatement_if_naive": format(_q2(naive_bank_m1 - m1.bank_interest), "f"),
                "nbfc_understatement_if_naive": format(_q2(m1.nbfc_interest - naive_nbfc_m1), "f"),
                "warning": (
                    "Splitting borrower interest by principal share (80:20) instead of differential yields "
                    f"misallocates ₹{_q2(m1.nbfc_interest - naive_nbfc_m1)} from NBFC to Bank in Month 1."
                ),
            },
        }

        run_id = f"CLM-{uuid4().hex[:12].upper()}"
        if self.db is not None:
            rec = CoLendingReconciliationRecord(
                run_id=run_id,
                loan_id=req.loan_id.strip(),
                principal_amount=principal,
                bank_share_pct=req.bank_share_pct,
                nbfc_share_pct=req.nbfc_share_pct,
                bank_rate_pct=req.bank_rate_pct,
                nbfc_rate_pct=req.nbfc_rate_pct,
                blended_rate_pct=blended_rate_pct,
                month_1_borrower_interest=m1.borrower_interest,
                month_1_bank_interest=m1.bank_interest,
                month_1_nbfc_interest=m1.nbfc_interest,
                month_1_rounding_delta=m1.rounding_delta,
                summary_json=json.dumps(
                    {
                        "borrower_contractual_twin": borrower_twin,
                        "originator_nbfc_twin": originator_nbfc_twin,
                        "partner_bank_twin": partner_bank_twin,
                        "ind_as_109_summary_twin": ind_as_109_twin,
                    },
                    sort_keys=True,
                ),
            )
            self.db.add(rec)
            self.db.flush()
            AuditEditLogService(self.db).append_event(
                actor_id=actor_id,
                action="COLENDING_RECONCILE",
                entity_type="colending_reconciliation",
                entity_id=req.loan_id.strip(),
                before_data=None,
                after_data={
                    "run_id": run_id,
                    "blended_rate_pct": format(blended_rate_pct, "f"),
                    "month_1_rounding_delta": format(m1.rounding_delta, "f"),
                },
                commit=False,
            )
            self.db.commit()

        return CoLendingReconcileResponse(
            run_id=run_id,
            loan_id=req.loan_id.strip(),
            borrower_contractual_twin=borrower_twin,
            originator_nbfc_twin=originator_nbfc_twin,
            partner_bank_twin=partner_bank_twin,
            ind_as_109_summary_twin=ind_as_109_twin,
            schedule_preview=periods[:12],
        )
