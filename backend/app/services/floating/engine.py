"""Floating-rate Shadow Ledger engine.

Independence guarantee: this module takes only contractual terms and a benchmark history. It has no
parameter, import or code path that reads lender statement data, so the expected balance can never be
derived from what the lender claims.

Calculation policy (stated explicitly because contracts differ):
* Instalment dates: first_payment_date advanced by calendar months, preserving the anchor day.
* The rate in force from a reset date is  benchmark(reset_date - reference_lag_days) + spread, where the
  benchmark is the latest history point effective on or before the observation date. Before the first
  reset, ``initial_rate`` applies if the contract states one, else the benchmark observed at disbursement.
* Interest for an instalment period is  sum over rate segments of  opening_balance x rate x year_fraction
  (balance is constant within a period), rounded once per instalment under the contract rounding policy.
* The first EMI is the standard annuity on the opening rate / 12 over the contract tenure. RECALC_EMI
  re-derives it on the outstanding balance and remaining instalments at the first instalment after a
  reset; EXTEND_TENURE keeps the EMI and runs until the balance clears (bounded by max_instalments).
* The final instalment clears the outstanding balance exactly.
"""

import hashlib
import json
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from app.core.config import DayCountConvention
from app.core.exceptions import ContractValidationError, UnsupportedConventionError
from app.services.amortization.service import add_months_preserving_anchor
from app.services.benchmark.domain import BenchmarkHistory
from app.services.floating.daycount import year_fraction
from app.services.floating.domain import (
    FloatingLedger,
    FloatingLedgerRow,
    FloatingLoanTerms,
    RateSegment,
    ResetEffect,
)
from app.utils.decimal_math import quantize_money

_PREC = 34
_ZERO = Decimal("0")


def _annuity(balance: Decimal, annual_rate: Decimal, instalments: int) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = _PREC
        ctx.rounding = ROUND_HALF_EVEN
        if annual_rate == _ZERO:
            return balance / Decimal(instalments)
        r = annual_rate / Decimal(12)
        growth = (Decimal(1) + r) ** instalments
        return balance * r * growth / (growth - Decimal(1))


class FloatingRateShadowLedgerEngine:
    """Deterministic reconstruction of a benchmark-linked amortising loan."""

    def build(self, terms: FloatingLoanTerms, history: BenchmarkHistory) -> FloatingLedger:
        self._validate(terms, history)
        prec, mode = terms.rounding.monetary_precision, terms.rounding.rounding_mode
        resets = self._reset_dates(terms)
        zero = quantize_money(_ZERO, prec, mode)

        points_used: dict[date, tuple[str, str, str]] = {}

        def rate_at(on: date) -> tuple[Decimal, str, date | None, date | None, "object | None"]:
            reset_on = max([terms.disbursement_date] + [r for r in resets if r <= on])
            if reset_on == terms.disbursement_date and terms.initial_rate is not None and (
                not resets or on < resets[0]
            ):
                return terms.initial_rate, "INITIAL_RATE", None, None, None
            observation = reset_on - timedelta(days=terms.reference_lag_days)
            point = history.rate_in_effect(observation)
            points_used[point.effective_date] = (
                point.effective_date.isoformat(),
                format(point.rate_percent, "f"),
                point.source_reference,
            )
            rate = point.rate_fraction + terms.spread
            return rate, "BENCHMARK_PLUS_SPREAD", reset_on, observation, point

        opening = terms.principal
        prev = terms.disbursement_date
        start_rate = rate_at(prev)[0]
        emi = quantize_money(_annuity(opening, start_rate, terms.tenure_months), prec, mode)
        rows: list[FloatingLedgerRow] = []
        prev_period_start = terms.disbursement_date
        cleared = False

        for k in range(1, terms.max_instalments + 1):
            due = add_months_preserving_anchor(terms.first_payment_date, k - 1)
            recalculated = False
            if (
                k > 1
                and terms.reset_effect == ResetEffect.RECALC_EMI
                and any(prev_period_start < r <= prev for r in resets)
                and k <= terms.tenure_months
            ):
                emi = quantize_money(
                    _annuity(opening, rate_at(prev)[0], terms.tenure_months - (k - 1)), prec, mode
                )
                recalculated = True

            cut_points = sorted({r for r in resets if prev < r < due})
            if cut_points and terms.day_count == DayCountConvention.EQUAL_MONTHLY:
                raise UnsupportedConventionError(
                    "A reset date falls inside an instalment period, which EQUAL_MONTHLY cannot split. "
                    "Use a day-count convention with a day basis, or align resets with instalment dates.",
                    details={"instalment_number": k, "reset_dates": [d.isoformat() for d in cut_points]},
                )
            bounds = [prev, *cut_points, due]
            segments: list[RateSegment] = []
            raw_total = _ZERO
            for seg_start, seg_end in zip(bounds[:-1], bounds[1:]):
                rate, basis, reset_on, observed, point = rate_at(seg_start)
                if terms.day_count == DayCountConvention.EQUAL_MONTHLY:
                    with localcontext() as ctx:
                        ctx.prec = _PREC
                        ctx.rounding = ROUND_HALF_EVEN
                        fraction = Decimal(1) / Decimal(12)
                else:
                    fraction = year_fraction(seg_start, seg_end, terms.day_count)
                with localcontext() as ctx:
                    ctx.prec = _PREC
                    ctx.rounding = ROUND_HALF_EVEN
                    raw = opening * rate * fraction
                raw_total += raw
                segments.append(
                    RateSegment(
                        start=seg_start,
                        end=seg_end,
                        annual_rate=rate,
                        rate_basis=basis,
                        reset_date=reset_on if basis != "INITIAL_RATE" else None,
                        benchmark_observation_date=observed,
                        benchmark_effective_date=point.effective_date if point else None,
                        benchmark_rate_percent=point.rate_percent if point else None,
                        benchmark_source_reference=point.source_reference if point else None,
                        year_fraction=fraction,
                        raw_interest=raw,
                    )
                )
            interest = quantize_money(raw_total, prec, mode)

            is_last_scheduled = terms.reset_effect == ResetEffect.RECALC_EMI and k == terms.tenure_months
            if is_last_scheduled or opening + interest <= emi:
                payment = opening + interest
                principal_comp = opening
                adjustment = payment - emi
                closing = zero
                cleared = True
            else:
                payment = emi
                principal_comp = emi - interest
                adjustment = zero
                closing = opening - principal_comp

            rows.append(
                FloatingLedgerRow(
                    instalment_number=k,
                    period_start=prev,
                    due_date=due,
                    opening_balance=opening,
                    rate_at_period_start=segments[0].annual_rate,
                    segments=tuple(segments),
                    interest_component=interest,
                    scheduled_payment=payment,
                    principal_component=principal_comp,
                    closing_balance=closing,
                    emi_recalculated=recalculated,
                    rounding_adjustment=adjustment,
                    negative_amortisation=principal_comp < _ZERO,
                )
            )
            if cleared:
                break
            prev_period_start, prev, opening = prev, due, closing

        total_interest = sum((r.interest_component for r in rows), _ZERO)
        total_paid = sum((r.scheduled_payment for r in rows), _ZERO)
        used = tuple(points_used[d] for d in sorted(points_used))
        assumptions = [
            f"EMI formula: annuity on (annual rate / 12) over the contract tenure ({terms.reset_effect.value}).",
            f"Interest per instalment = sum of balance x rate x year fraction per rate segment, rounded once "
            f"({terms.rounding.rounding_mode.value}, {terms.rounding.monetary_precision} dp).",
            f"Day count: {terms.day_count.value}" + (
                " (30/360 US bond basis)" if terms.day_count == DayCountConvention.THIRTY_360 else ""
            ) + ".",
            f"Benchmark observed on reset date minus {terms.reference_lag_days} day(s); the latest point "
            "effective on or before that date applies.",
        ]
        if not cleared:
            assumptions.append(
                f"Balance not cleared within {terms.max_instalments} instalments; the ledger is truncated."
            )
        return FloatingLedger(
            terms=terms,
            rows=tuple(rows),
            total_interest=total_interest,
            total_paid=total_paid,
            cleared=cleared,
            instalments=len(rows),
            calculation_fingerprint=self._fingerprint(terms, used),
            benchmark_points_used=used,
            assumptions=tuple(assumptions),
        )

    @staticmethod
    def _reset_dates(terms: FloatingLoanTerms) -> list[date]:
        if terms.reset_dates_override is not None:
            return sorted(set(terms.reset_dates_override))
        out: list[date] = []
        horizon = add_months_preserving_anchor(terms.first_payment_date, terms.max_instalments)
        j = 0
        while True:
            d = add_months_preserving_anchor(terms.first_reset_date, j * terms.reset_frequency_months)
            if d > horizon:
                break
            out.append(d)
            j += 1
        return out

    @staticmethod
    def validate_terms(terms: FloatingLoanTerms) -> None:
        """Structural checks that need no benchmark history (used at confirmation time and before every build)."""

        def bad(msg: str, code: str = "FLOATING_TERMS_INVALID") -> ContractValidationError:
            return ContractValidationError(msg, error_code=code)

        if not terms.benchmark_name.strip():
            raise bad("benchmark_name is required.")
        for name, value in (("principal", terms.principal), ("spread", terms.spread)):
            if isinstance(value, float) or not isinstance(value, Decimal) or not value.is_finite():
                raise bad(f"{name} must be a finite Decimal.")
        if terms.principal <= 0:
            raise bad("principal must be positive.")
        if terms.spread < Decimal("-0.5") or terms.spread > Decimal("0.5"):
            raise bad("spread must be an annual fraction between -0.5 and 0.5.")
        if terms.initial_rate is not None and (
            not isinstance(terms.initial_rate, Decimal) or terms.initial_rate < 0 or terms.initial_rate > 1
        ):
            raise bad("initial_rate must be a Decimal annual fraction between 0 and 1.")
        if not 1 <= terms.tenure_months <= 600:
            raise bad("tenure_months must be 1-600.")
        if not 1 <= terms.max_instalments <= 1200 or terms.max_instalments < terms.tenure_months:
            raise bad("max_instalments must be at least tenure_months and at most 1200.")
        if not 1 <= terms.reset_frequency_months <= 60:
            raise bad("reset_frequency_months must be 1-60.")
        if not 0 <= terms.reference_lag_days <= 365:
            raise bad("reference_lag_days must be 0-365.")
        if terms.first_payment_date <= terms.disbursement_date:
            raise bad("first_payment_date must be after disbursement_date.")
        if (terms.first_payment_date - terms.disbursement_date).days > 366:
            raise bad("first_payment_date must be within 366 days of disbursement_date.")
        if terms.first_reset_date < terms.disbursement_date:
            raise bad("first_reset_date must not precede disbursement_date.")
        if terms.day_count == DayCountConvention.EQUAL_MONTHLY:
            dues = {add_months_preserving_anchor(terms.first_payment_date, k) for k in range(terms.tenure_months)}
            last_due = max(dues)
            off = sorted(r for r in FloatingRateShadowLedgerEngine._reset_dates(terms)
                         if terms.disbursement_date < r < last_due and r not in dues)
            if off:
                raise UnsupportedConventionError(
                    "EQUAL_MONTHLY cannot split an instalment period, but a reset date falls between instalment dates. "
                    "Choose a day-count convention with a day basis, or align resets with instalment dates.",
                    details={"first_off_cycle_reset": off[0].isoformat()},
                )

    @staticmethod
    def _validate(terms: FloatingLoanTerms, history: BenchmarkHistory) -> None:
        FloatingRateShadowLedgerEngine.validate_terms(terms)
        if history.benchmark_name != terms.benchmark_name:
            raise ContractValidationError(
                "Benchmark history does not match the contract benchmark.", error_code="BENCHMARK_MISMATCH")

    @staticmethod
    def _fingerprint(terms: FloatingLoanTerms, used: tuple[tuple[str, str, str], ...]) -> str:
        payload = {
            "terms": {
                "contract_ref": terms.contract_ref,
                "principal": format(terms.principal, "f"),
                "disbursement_date": terms.disbursement_date.isoformat(),
                "first_payment_date": terms.first_payment_date.isoformat(),
                "tenure_months": terms.tenure_months,
                "benchmark_name": terms.benchmark_name,
                "spread": format(terms.spread, "f"),
                "day_count": terms.day_count.value,
                "reset_frequency_months": terms.reset_frequency_months,
                "first_reset_date": terms.first_reset_date.isoformat(),
                "reference_lag_days": terms.reference_lag_days,
                "reset_effect": terms.reset_effect.value,
                "rounding": [terms.rounding.rounding_mode.value, terms.rounding.monetary_precision],
                "initial_rate": None if terms.initial_rate is None else format(terms.initial_rate, "f"),
                "max_instalments": terms.max_instalments,
                **({"reset_dates_override": [d.isoformat() for d in terms.reset_dates_override]}
                   if terms.reset_dates_override is not None else {}),
            },
            "benchmark_points_used": list(used),
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
