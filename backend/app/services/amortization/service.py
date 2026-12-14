"""Pure, database-independent amortisation calculation engine (Phase 1)."""

import calendar
from datetime import date
from decimal import Decimal, ROUND_HALF_EVEN, localcontext

from app.core.config import DayCountConvention, RoundingMode
from app.core.exceptions import ContractValidationError, UnsupportedConventionError
from app.services.amortization.domain import AmortizationSchedule, ScheduleItem
from app.services.contract.domain import (
    LoanContract,
    PaymentFrequency,
    RoundingPolicy,
    ensure_strict_decimal,
)
from app.utils.decimal_math import quantize_money

_HIGH_PRECISION_DIGITS = 34


def add_months_preserving_anchor(anchor_date: date, months_to_add: int) -> date:
    """Advance anchor_date by months_to_add calendar months, clamping to month-end.

    For example, advancing 2026-01-31 by 1 month yields 2026-02-28, and advancing
    2026-01-31 by 2 months preserves the 31st anchor and yields 2026-03-31.
    """
    if months_to_add < 0:
        raise ValueError("months_to_add must be non-negative")
    zero_based_month = (anchor_date.month - 1) + months_to_add
    target_year = anchor_date.year + (zero_based_month // 12)
    target_month = (zero_based_month % 12) + 1
    max_day = calendar.monthrange(target_year, target_month)[1]
    target_day = min(anchor_date.day, max_day)
    return date(target_year, target_month, target_day)


class AmortizationService:
    """Computes fixed-rate monthly amortisation schedules using Python Decimal arithmetic.

    Supported in Phase 1:
    - Fixed-rate amortising loans
    - Monthly payment frequency (`MONTHLY`)
    - Constant periodic monthly rate (`EQUAL_MONTHLY`, r = annual_rate / 12)

    Day-count conventions requiring daily elapsed-day accrual (`ACT_365`, `ACT_360`,
    `THIRTY_360`) are explicitly rejected here rather than approximated with 1/12.
    """

    @staticmethod
    def _validate_supported_conventions(
        payment_frequency: PaymentFrequency,
        day_count_convention: DayCountConvention,
    ) -> None:
        if payment_frequency != PaymentFrequency.MONTHLY:
            raise UnsupportedConventionError(
                f"Payment frequency '{payment_frequency.value}' is not supported; "
                "Phase 1 supports MONTHLY only.",
                details={"payment_frequency": payment_frequency.value},
            )
        if day_count_convention != DayCountConvention.EQUAL_MONTHLY:
            raise UnsupportedConventionError(
                f"Day-count convention '{day_count_convention.value}' is not implemented "
                "for Phase 1 level-EMI amortisation schedules. Only 'EQUAL_MONTHLY' "
                "(monthly periodic rate = annual_interest_rate / 12) is supported in Phase 1 "
                "without silent 1/12 approximation.",
                details={
                    "day_count_convention": day_count_convention.value,
                    "supported_in_phase_1": [DayCountConvention.EQUAL_MONTHLY.value],
                },
            )

    def calculate_emi(
        self,
        *,
        principal_amount: Decimal,
        annual_interest_rate: Decimal,
        tenure_months: int,
        rounding_policy: RoundingPolicy,
        day_count_convention: DayCountConvention = DayCountConvention.EQUAL_MONTHLY,
        payment_frequency: PaymentFrequency = PaymentFrequency.MONTHLY,
    ) -> Decimal:
        """Compute the periodic EMI using exact Decimal arithmetic.

        For zero interest, returns principal_amount / tenure_months quantized
        according to rounding_policy.
        For positive interest, applies:
            EMI = P * r * (1 + r)^n / ((1 + r)^n - 1)
        where r = annual_interest_rate / 12 under EQUAL_MONTHLY.
        """
        self._validate_supported_conventions(payment_frequency, day_count_convention)
        principal = ensure_strict_decimal(principal_amount, "principal_amount")
        rate = ensure_strict_decimal(annual_interest_rate, "annual_interest_rate")

        if principal <= Decimal("0"):
            raise ContractValidationError("principal_amount must be strictly positive.")
        if rate < Decimal("0") or rate > Decimal("1"):
            raise ContractValidationError(
                "annual_interest_rate must be between 0 and 1 inclusive."
            )
        if isinstance(tenure_months, bool) or not isinstance(tenure_months, int) or tenure_months < 1:
            raise ContractValidationError("tenure_months must be a positive integer.")

        precision = rounding_policy.monetary_precision
        r_mode = rounding_policy.rounding_mode

        if rate == Decimal("0"):
            with localcontext() as ctx:
                ctx.prec = _HIGH_PRECISION_DIGITS
                ctx.rounding = ROUND_HALF_EVEN
                raw_instalment = principal / Decimal(tenure_months)
            return quantize_money(raw_instalment, precision=precision, rounding_mode=r_mode)

        with localcontext() as ctx:
            ctx.prec = _HIGH_PRECISION_DIGITS
            ctx.rounding = ROUND_HALF_EVEN
            monthly_rate = rate / Decimal("12")
            growth = (Decimal("1") + monthly_rate) ** tenure_months
            raw_emi = (principal * monthly_rate * growth) / (growth - Decimal("1"))

        return quantize_money(raw_emi, precision=precision, rounding_mode=r_mode)

    def build_expected_schedule(self, contract: LoanContract) -> AmortizationSchedule:
        """Generate the complete contractual amortisation schedule for a LoanContract."""
        if not isinstance(contract, LoanContract):
            raise ContractValidationError(
                "AmortizationService.build_expected_schedule requires a LoanContract instance."
            )

        self._validate_supported_conventions(
            contract.payment_frequency,
            contract.day_count_convention,
        )

        precision = contract.rounding_policy.monetary_precision
        r_mode: RoundingMode = contract.rounding_policy.rounding_mode
        zero = quantize_money(Decimal("0"), precision=precision, rounding_mode=r_mode)

        principal = quantize_money(
            contract.principal_amount,
            precision=precision,
            rounding_mode=r_mode,
        )
        emi = self.calculate_emi(
            principal_amount=principal,
            annual_interest_rate=contract.annual_interest_rate,
            tenure_months=contract.tenure_months,
            rounding_policy=contract.rounding_policy,
            day_count_convention=contract.day_count_convention,
            payment_frequency=contract.payment_frequency,
        )

        if contract.annual_interest_rate == Decimal("0"):
            items = self._build_zero_interest_items(
                contract=contract,
                principal=principal,
                base_emi=emi,
                precision=precision,
                zero=zero,
            )
        else:
            items = self._build_interest_bearing_items(
                contract=contract,
                principal=principal,
                emi=emi,
                precision=precision,
                rounding_mode=r_mode,
                zero=zero,
            )

        total_interest = quantize_money(
            sum((item.interest_component for item in items), zero),
            precision=precision,
            rounding_mode=r_mode,
        )
        total_principal = quantize_money(
            sum((item.principal_component for item in items), zero),
            precision=precision,
            rounding_mode=r_mode,
        )
        total_payable = quantize_money(
            sum((item.scheduled_payment for item in items), zero),
            precision=precision,
            rounding_mode=r_mode,
        )
        final_adjustment = items[-1].rounding_adjustment if items else zero

        return AmortizationSchedule(
            contract_id=contract.contract_id,
            loan_type="fixed_rate_amortising_loan",
            policy_version=contract.policy_version,
            day_count_convention=contract.day_count_convention,
            rounding_policy=contract.rounding_policy,
            payment_frequency=contract.payment_frequency,
            currency=contract.currency,
            principal_amount=principal,
            annual_interest_rate=contract.annual_interest_rate,
            tenure_months=contract.tenure_months,
            emi_amount=emi,
            total_interest=total_interest,
            total_principal=total_principal,
            total_payable=total_payable,
            final_instalment_adjustment=final_adjustment,
            items=tuple(items),
        )

    @staticmethod
    def _build_zero_interest_items(
        *,
        contract: LoanContract,
        principal: Decimal,
        base_emi: Decimal,
        precision: int,
        zero: Decimal,
    ) -> list[ScheduleItem]:
        items: list[ScheduleItem] = []
        opening = principal
        n = contract.tenure_months

        for idx in range(1, n + 1):
            due_date = add_months_preserving_anchor(contract.first_payment_date, idx - 1)
            if idx < n:
                principal_comp = min(base_emi, opening)
                scheduled_payment = principal_comp
                rounding_adj = zero
            else:
                principal_comp = opening
                scheduled_payment = opening
                rounding_adj = scheduled_payment - base_emi

            closing = opening - principal_comp
            items.append(
                ScheduleItem(
                    instalment_number=idx,
                    due_date=due_date,
                    opening_balance=opening,
                    scheduled_payment=scheduled_payment,
                    principal_component=principal_comp,
                    interest_component=zero,
                    closing_balance=closing,
                    rounding_adjustment=rounding_adj,
                )
            )
            opening = closing

        return items

    @staticmethod
    def _build_interest_bearing_items(
        *,
        contract: LoanContract,
        principal: Decimal,
        emi: Decimal,
        precision: int,
        rounding_mode: RoundingMode,
        zero: Decimal,
    ) -> list[ScheduleItem]:
        items: list[ScheduleItem] = []
        opening = principal
        n = contract.tenure_months

        with localcontext() as ctx:
            ctx.prec = _HIGH_PRECISION_DIGITS
            ctx.rounding = ROUND_HALF_EVEN
            monthly_rate = contract.annual_interest_rate / Decimal("12")

        for idx in range(1, n + 1):
            due_date = add_months_preserving_anchor(contract.first_payment_date, idx - 1)
            with localcontext() as ctx:
                ctx.prec = _HIGH_PRECISION_DIGITS
                ctx.rounding = ROUND_HALF_EVEN
                raw_interest = opening * monthly_rate
            interest = quantize_money(
                raw_interest,
                precision=precision,
                rounding_mode=rounding_mode,
            )

            if idx < n:
                principal_comp = emi - interest
                if principal_comp < zero:
                    raise ContractValidationError(
                        "Computed interest exceeds scheduled EMI under the chosen precision; "
                        "cannot amortise contract.",
                        details={"instalment_number": idx},
                    )
                if principal_comp > opening:
                    principal_comp = opening
                scheduled_payment = principal_comp + interest
                rounding_adj = zero
            else:
                principal_comp = opening
                scheduled_payment = principal_comp + interest
                rounding_adj = scheduled_payment - emi

            closing = opening - principal_comp
            items.append(
                ScheduleItem(
                    instalment_number=idx,
                    due_date=due_date,
                    opening_balance=opening,
                    scheduled_payment=scheduled_payment,
                    principal_component=principal_comp,
                    interest_component=interest,
                    closing_balance=closing,
                    rounding_adjustment=rounding_adj,
                )
            )
            opening = closing

        return items
