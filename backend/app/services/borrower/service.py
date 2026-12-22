"""Pure Decimal calculators for Everyday Borrower Mode.

Every calculation uses Python ``decimal.Decimal`` with ``ROUND_HALF_UP`` at 2 decimal
places for INR monetary amounts (and 34-digit intermediate precision for IRR solving).
Binary ``float`` is never used.
"""

from datetime import date
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from typing import Literal

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.core.exceptions import ContractValidationError
from app.schemas.borrower import (
    EMIBreakdownRequest,
    EMIBreakdownResponse,
    ForeclosureEstimateRequest,
    ForeclosureEstimateResponse,
    KFSCheckRequest,
    KFSCheckResponse,
)
from app.services.amortization.service import AmortizationService
from app.services.contract.domain import LoanContract, PaymentFrequency, RoundingPolicy
from app.utils.decimal_math import quantize_money

_IRR_CONTEXT_PRECISION = 34
_IRR_TOLERANCE = Decimal("1e-18")
_IRR_MAX_ITERATIONS = 120
_REF_DISBURSEMENT = date(2026, 1, 1)
_REF_FIRST_PAYMENT = date(2026, 2, 1)


def _build_reference_contract(
    *,
    principal: Decimal,
    annual_rate_pct: Decimal,
    tenure_months: int,
) -> LoanContract:
    """Build an in-memory LoanContract using LedgerTwin's standard EQUAL_MONTHLY policy."""
    quantized_principal = quantize_money(principal, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)
    with localcontext() as ctx:
        ctx.prec = _IRR_CONTEXT_PRECISION
        ctx.rounding = ROUND_HALF_EVEN
        annual_rate_fraction = annual_rate_pct / Decimal("100")

    return LoanContract(
        contract_id="BORROWER-SIM",
        principal_amount=quantized_principal,
        annual_interest_rate=annual_rate_fraction,
        tenure_months=tenure_months,
        disbursement_date=_REF_DISBURSEMENT,
        first_payment_date=_REF_FIRST_PAYMENT,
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


def _solve_monthly_irr(net_disbursed: Decimal, cashflows: tuple[Decimal, ...]) -> Decimal:
    """Solve monthly IRR using bracketed bisection + safeguarded Newton-Raphson in Decimal.

    Finds ``i >= 0`` such that:
        NPV(i) = -net_disbursed + sum_{t=1..n} cashflows[t-1] / (1 + i)^t = 0
    """
    if net_disbursed <= Decimal("0"):
        raise ContractValidationError(
            "Net disbursed amount must be strictly positive to compute APR.",
            details={"net_disbursed_amount": str(net_disbursed)},
        )

    with localcontext() as ctx:
        ctx.prec = _IRR_CONTEXT_PRECISION
        ctx.rounding = ROUND_HALF_EVEN

        total_inflows = sum(cashflows, Decimal("0"))
        if total_inflows <= net_disbursed:
            return Decimal("0")

        def npv_and_deriv(rate: Decimal) -> tuple[Decimal, Decimal]:
            one_plus_r = Decimal("1") + rate
            discount = Decimal("1")
            npv = -net_disbursed
            deriv = Decimal("0")
            for idx, cf in enumerate(cashflows, start=1):
                discount *= one_plus_r
                pv = cf / discount
                npv += pv
                deriv -= Decimal(idx) * pv / one_plus_r
            return npv, deriv

        lo = Decimal("0")
        hi = Decimal("0.1")
        npv_hi, _ = npv_and_deriv(hi)
        while npv_hi > Decimal("0") and hi < Decimal("1000"):
            lo = hi
            hi *= Decimal("2")
            npv_hi, _ = npv_and_deriv(hi)

        if npv_hi > Decimal("0"):
            raise ContractValidationError(
                "Upfront fees are too large relative to the loan amount to compute a bounded APR.",
                details={"net_disbursed_amount": str(net_disbursed)},
            )

        x = (lo + hi) / Decimal("2")
        for _ in range(_IRR_MAX_ITERATIONS):
            f_val, df_val = npv_and_deriv(x)
            if f_val.copy_abs() <= _IRR_TOLERANCE:
                return x

            if f_val > Decimal("0"):
                lo = x
            else:
                hi = x

            if (hi - lo) <= _IRR_TOLERANCE:
                return (lo + hi) / Decimal("2")

            # Safeguarded Newton-Raphson step; fall back to bisection if outside bracket.
            if df_val != Decimal("0"):
                candidate = x - (f_val / df_val)
                if lo < candidate < hi:
                    x = candidate
                    continue
            x = (lo + hi) / Decimal("2")

        return (lo + hi) / Decimal("2")


class BorrowerCalculatorService:
    """Stateless Decimal-safe calculators for everyday loan borrowers."""

    def __init__(self) -> None:
        self._amortization = AmortizationService()

    def calculate_emi_breakdown(self, req: EMIBreakdownRequest) -> EMIBreakdownResponse:
        """Compute expected EMI split and variance against what the bank actually deducted."""
        contract = _build_reference_contract(
            principal=req.principal,
            annual_rate_pct=req.annual_rate_pct,
            tenure_months=req.tenure_months,
        )
        schedule = self._amortization.build_expected_schedule(contract)
        item = schedule.items[req.months_elapsed - 1]

        expected_emi = item.scheduled_payment
        expected_charges = quantize_money(req.expected_charges, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)
        amount_deducted = quantize_money(req.amount_deducted, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)
        total_expected = quantize_money(expected_emi + expected_charges, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)

        variance = quantize_money(amount_deducted - expected_emi, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)
        unexplained_variance = quantize_money(
            amount_deducted - total_expected, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP
        )

        status: Literal["MATCH", "OVERCHARGED", "UNDERCHARGED"]
        if unexplained_variance == Decimal("0.00"):
            status = "MATCH"
            if expected_charges > Decimal("0.00"):
                summary = (
                    f"Exact match: Your bank deducted ₹{amount_deducted} for month {req.months_elapsed}, "
                    f"covering ₹{expected_emi} EMI (₹{item.principal_component} principal + ₹{item.interest_component} interest) "
                    f"plus ₹{expected_charges} in expected charges."
                )
            else:
                summary = (
                    f"Exact match: Your bank deducted ₹{amount_deducted} for month {req.months_elapsed}. "
                    f"Out of this, ₹{item.principal_component} reduced your loan balance and ₹{item.interest_component} went to interest."
                )
        elif unexplained_variance > Decimal("0.00"):
            status = "OVERCHARGED"
            summary = (
                f"Overcharged by ₹{unexplained_variance}: Your bank deducted ₹{amount_deducted}, which is ₹{variance} above "
                f"your expected EMI of ₹{expected_emi} (₹{item.principal_component} principal + ₹{item.interest_component} interest)"
                + (f" and ₹{expected_charges} expected charges." if expected_charges > Decimal("0.00") else ".")
            )
        else:
            shortfall = unexplained_variance.copy_abs()
            status = "UNDERCHARGED"
            summary = (
                f"Under-deducted by ₹{shortfall}: Your bank deducted ₹{amount_deducted}, which is ₹{shortfall} less than "
                f"the expected ₹{total_expected} (EMI ₹{expected_emi}: ₹{item.principal_component} principal + ₹{item.interest_component} interest)."
            )

        return EMIBreakdownResponse(
            principal=contract.principal_amount,
            annual_rate_pct=req.annual_rate_pct,
            tenure_months=req.tenure_months,
            months_elapsed=req.months_elapsed,
            expected_emi=expected_emi,
            principal_component=item.principal_component,
            interest_component=item.interest_component,
            opening_balance=item.opening_balance,
            closing_balance=item.closing_balance,
            expected_charges=expected_charges,
            total_expected_deduction=total_expected,
            amount_deducted=amount_deducted,
            variance=variance,
            unexplained_variance=unexplained_variance,
            status=status,
            plain_language_summary=summary,
        )

    def check_kfs_offer(self, req: KFSCheckRequest) -> KFSCheckResponse:
        """Compute net disbursement, RBI KFS nominal APR (12 * monthly IRR), and total cost of credit."""
        principal = quantize_money(req.principal, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)
        processing_fee = quantize_money(req.processing_fee, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)
        other_fees = quantize_money(req.other_upfront_fees, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)
        total_fees = quantize_money(processing_fee + other_fees, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)
        net_disbursed = quantize_money(principal - total_fees, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)

        if net_disbursed <= Decimal("0.00"):
            raise ContractValidationError(
                "Total upfront fees cannot equal or exceed the loan principal.",
                details={"principal": str(principal), "total_upfront_fees": str(total_fees)},
            )

        contract = _build_reference_contract(
            principal=principal,
            annual_rate_pct=req.annual_rate_pct,
            tenure_months=req.tenure_months,
        )
        schedule = self._amortization.build_expected_schedule(contract)
        cashflows = tuple(item.scheduled_payment for item in schedule.items)
        monthly_irr = _solve_monthly_irr(net_disbursed, cashflows)

        with localcontext() as ctx:
            ctx.prec = _IRR_CONTEXT_PRECISION
            ctx.rounding = ROUND_HALF_EVEN
            monthly_irr_pct_raw = monthly_irr * Decimal("100")
            nominal_apr_raw = monthly_irr * Decimal("1200")

        monthly_irr_pct = quantize_money(monthly_irr_pct_raw, precision=4, rounding_mode=RoundingMode.ROUND_HALF_UP)
        nominal_apr_pct = quantize_money(nominal_apr_raw, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)
        apr_spread = quantize_money(nominal_apr_pct - req.annual_rate_pct, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)
        rounded_emi = quantize_money(schedule.emi_amount, precision=0, rounding_mode=RoundingMode.ROUND_HALF_UP)
        total_cost = quantize_money(schedule.total_interest + total_fees, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)

        hidden_fee_warning: str | None = None
        if total_fees > Decimal("0.00") and apr_spread > Decimal("0.00"):
            fee_pct = quantize_money(
                (total_fees * Decimal("100")) / principal, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP
            )
            hidden_fee_warning = (
                f"Upfront fees of ₹{total_fees} ({fee_pct}% of principal) reduce your actual cash-in-hand to "
                f"₹{net_disbursed} and raise your true all-inclusive cost from {req.annual_rate_pct}% to {nominal_apr_pct}% APR "
                f"(+{apr_spread}% higher)."
            )

        summary = (
            f"On a ₹{principal} loan for {req.tenure_months} months at {req.annual_rate_pct}% p.a., "
            f"you receive ₹{net_disbursed} in hand after ₹{total_fees} upfront fees, pay an EMI of ₹{schedule.emi_amount} "
            f"(₹{rounded_emi} rounded), and incur ₹{total_cost} total cost of credit (True APR: {nominal_apr_pct}%)."
        )

        return KFSCheckResponse(
            principal=principal,
            annual_rate_pct=req.annual_rate_pct,
            tenure_months=req.tenure_months,
            processing_fee=processing_fee,
            other_upfront_fees=other_fees,
            total_upfront_fees=total_fees,
            net_disbursed_amount=net_disbursed,
            exact_emi=schedule.emi_amount,
            rounded_emi=rounded_emi,
            monthly_irr_pct=monthly_irr_pct,
            nominal_apr_pct=nominal_apr_pct,
            apr_spread_over_stated_pct=apr_spread,
            total_interest=schedule.total_interest,
            total_cost_of_credit=total_cost,
            total_repayable_amount=schedule.total_payable,
            hidden_fee_warning=hidden_fee_warning,
            plain_language_summary=summary,
        )

    def estimate_foreclosure(self, req: ForeclosureEstimateRequest) -> ForeclosureEstimateResponse:
        """Compute broken-period interest, RBI zero-fee eligibility, and legal payoff estimate."""
        outstanding = quantize_money(req.outstanding_principal, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)
        basis_days = Decimal("365") if req.day_count_basis == "ACT_365" else Decimal("360")

        with localcontext() as ctx:
            ctx.prec = _IRR_CONTEXT_PRECISION
            ctx.rounding = ROUND_HALF_EVEN
            raw_interest = (
                outstanding
                * (req.annual_rate_pct / Decimal("100"))
                * Decimal(req.days_since_last_emi)
                / basis_days
            )
            raw_stated_fee = outstanding * (req.stated_foreclosure_fee_pct / Decimal("100"))

        accrued_interest = quantize_money(raw_interest, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)
        stated_fee_amount = quantize_money(raw_stated_fee, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)

        if req.is_floating_rate_individual:
            applicable_fee = Decimal("0.00")
            waived_rbi = True
            potential_savings = stated_fee_amount
            rbi_alert = (
                "RBI Zero-Foreclosure-Fee Rule Applies: Banks and NBFCs cannot charge foreclosure or prepayment penalties "
                "on floating-rate term loans sanctioned to individual borrowers (for non-business purposes). "
                + (f"You should save ₹{stated_fee_amount} against the stated {req.stated_foreclosure_fee_pct}% fee." if stated_fee_amount > Decimal("0.00") else "Your legal foreclosure fee is ₹0.00.")
            )
        else:
            applicable_fee = stated_fee_amount
            waived_rbi = False
            potential_savings = Decimal("0.00")
            rbi_alert = (
                f"Contractual Fee Applies: Fixed-rate or non-individual loans are not covered by RBI's zero-penalty mandate; "
                f"a {req.stated_foreclosure_fee_pct}% fee (₹{applicable_fee}) applies if stated in your loan agreement."
            )

        total_payoff = quantize_money(
            outstanding + accrued_interest + applicable_fee,
            precision=2,
            rounding_mode=RoundingMode.ROUND_HALF_UP,
        )
        summary = (
            f"To close your ₹{outstanding} balance after {req.days_since_last_emi} days since your last EMI, "
            f"you owe ₹{accrued_interest} in broken-period interest plus ₹{applicable_fee} foreclosure fee, "
            f"for a total legal payoff estimate of ₹{total_payoff}."
        )

        return ForeclosureEstimateResponse(
            outstanding_principal=outstanding,
            annual_rate_pct=req.annual_rate_pct,
            days_since_last_emi=req.days_since_last_emi,
            day_count_basis=req.day_count_basis,
            is_floating_rate_individual=req.is_floating_rate_individual,
            accrued_interest=accrued_interest,
            stated_foreclosure_fee_pct=req.stated_foreclosure_fee_pct,
            stated_foreclosure_fee_amount=stated_fee_amount,
            applicable_foreclosure_fee=applicable_fee,
            foreclosure_fee_waived_rbi=waived_rbi,
            potential_fee_savings=potential_savings,
            total_legal_payoff=total_payoff,
            rbi_zero_fee_alert=rbi_alert,
            plain_language_summary=summary,
        )
