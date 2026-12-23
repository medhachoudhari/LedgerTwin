"""Floating-rate Shadow Ledger: ground-truth tests on SYNTHETIC data (no real bank or RBI values).

Expected figures are derived by hand in the comments, not by calling the code under test.
Synthetic tests demonstrate arithmetic correctness only; they say nothing about real-world accuracy.
"""

from datetime import date
from decimal import Decimal as D

import pytest

from app.core.config import DayCountConvention as DC, RoundingMode as RM
from app.core.exceptions import ContractValidationError, UnsupportedConventionError
from app.services.amortization.service import AmortizationService
from app.services.benchmark.domain import BenchmarkHistory, BenchmarkPoint
from app.services.contract.domain import RoundingPolicy
from app.services.floating.daycount import days_30_360, year_fraction
from app.services.floating.domain import FloatingLoanTerms, ResetEffect
from app.services.floating.engine import FloatingRateShadowLedgerEngine

SRC = "SYNTHETIC-TEST"
HALF_UP = RoundingPolicy(RM.ROUND_HALF_UP, 2)


def history(*pts: tuple[date, str], name: str = "TEST") -> BenchmarkHistory:
    return BenchmarkHistory(name, [BenchmarkPoint(name, d, D(r), SRC) for d, r in pts])


def terms(**kw) -> FloatingLoanTerms:
    base = dict(
        contract_ref="SYN-1", principal=D("100000"), disbursement_date=date(2025, 1, 1),
        first_payment_date=date(2025, 2, 1), tenure_months=12, benchmark_name="TEST", spread=D("0.03"),
        day_count=DC.ACT_365, reset_frequency_months=3, first_reset_date=date(2025, 4, 1),
        reference_lag_days=0, reset_effect=ResetEffect.RECALC_EMI, rounding=HALF_UP,
    )
    base.update(kw)
    return FloatingLoanTerms(**base)


# ---------- day count ----------

def test_year_fractions_exact():
    q = D("0.000000000001")
    assert year_fraction(date(2025, 1, 1), date(2025, 2, 1), DC.ACT_365).quantize(q) == D("0.084931506849")  # 31/365
    assert year_fraction(date(2025, 1, 1), date(2025, 2, 1), DC.ACT_360).quantize(q) == D("0.086111111111")  # 31/360
    assert year_fraction(date(2025, 1, 1), date(2025, 2, 1), DC.THIRTY_360).quantize(q) == D("0.083333333333")  # 30/360


def test_30_360_us_bond_basis_month_end():
    assert days_30_360(date(2025, 1, 31), date(2025, 3, 31)) == 60  # d1=30, d2 31->30
    assert days_30_360(date(2025, 1, 30), date(2025, 3, 31)) == 60
    assert days_30_360(date(2025, 1, 15), date(2025, 3, 31)) == 76  # d2 stays 31 when d1 != 30


# ---------- benchmark effective-date handling ----------

def test_rate_change_applies_from_its_own_effective_date():
    h = history((date(2025, 1, 1), "6.50"), (date(2025, 4, 1), "6.25"))
    assert h.rate_in_effect(date(2025, 3, 31)).rate_percent == D("6.50")
    assert h.rate_in_effect(date(2025, 4, 1)).rate_percent == D("6.25")
    assert h.rate_in_effect(date(2030, 1, 1)).rate_percent == D("6.25")


def test_no_rate_assumed_before_earliest_history():
    h = history((date(2025, 1, 1), "6.50"))
    with pytest.raises(ContractValidationError) as e:
        h.rate_in_effect(date(2024, 12, 31))
    assert e.value.error_code == "BENCHMARK_DATA_MISSING"


def test_unsourced_benchmark_point_is_refused():
    with pytest.raises(ContractValidationError) as e:
        BenchmarkPoint("TEST", date(2025, 1, 1), D("6.5"), "  ")
    assert e.value.error_code == "BENCHMARK_SOURCE_REQUIRED"


# ---------- interest arithmetic with hand-derived answers ----------

def test_first_period_interest_per_day_count():
    h = history((date(2025, 1, 1), "6.50"))  # all-in rate 9.50%
    # 100000 * 0.095 * 31/365 = 806.8493 ; /360 = 818.0556 ; 30/360 = 791.6667
    for conv, expected in ((DC.ACT_365, "806.85"), (DC.ACT_360, "818.06"), (DC.THIRTY_360, "791.67")):
        ledger = FloatingRateShadowLedgerEngine().build(terms(day_count=conv, first_reset_date=date(2030, 1, 1)), h)
        assert ledger.rows[0].interest_component == D(expected), conv


def test_rounding_mode_is_explicit():
    # 100000 * 0.095 * 31/360 = 818.05555... both HALF_UP and HALF_EVEN give .06; DOWN gives .05
    h = history((date(2025, 1, 1), "6.50"))
    t = terms(day_count=DC.ACT_360, first_reset_date=date(2030, 1, 1), rounding=RoundingPolicy(RM.ROUND_DOWN, 2))
    assert FloatingRateShadowLedgerEngine().build(t, h).rows[0].interest_component == D("818.05")


def test_exact_half_rounding_differs_by_mode():
    # principal 100000, rate 0.0015 (initial_rate), EQUAL_MONTHLY: 100000*0.0015/12 = 12.5 exactly
    h = history((date(2025, 1, 1), "6.50"))
    up = terms(day_count=DC.EQUAL_MONTHLY, initial_rate=D("0.0015"), first_reset_date=date(2030, 1, 1))
    even = terms(day_count=DC.EQUAL_MONTHLY, initial_rate=D("0.0015"), first_reset_date=date(2030, 1, 1),
                 rounding=RoundingPolicy(RM.ROUND_HALF_EVEN, 0))
    assert FloatingRateShadowLedgerEngine().build(up, h).rows[0].interest_component == D("12.50")
    assert FloatingRateShadowLedgerEngine().build(even, h).rows[0].interest_component == D("12")  # 12.5 -> 12 (even)


# ---------- regression against the existing fixed-rate engine ----------

def test_flat_benchmark_reproduces_fixed_rate_schedule():
    """Flat 8% benchmark + 2% spread, no reset inside the loan == fixed 10% EQUAL_MONTHLY engine."""
    h = history((date(2025, 1, 1), "8.00"))
    t = terms(principal=D("500000"), spread=D("0.02"), tenure_months=36, day_count=DC.EQUAL_MONTHLY,
              disbursement_date=date(2026, 1, 1), first_payment_date=date(2026, 2, 1),
              first_reset_date=date(2040, 1, 1))
    ledger = FloatingRateShadowLedgerEngine().build(t, h)
    # Independent ground truth (Chapter 13 of the docs; EMI by closed form): EMI 16133.59, interest 80809.42
    assert ledger.rows[0].scheduled_payment == D("16133.59")
    assert ledger.total_interest == D("80809.42")
    assert ledger.rows[-1].scheduled_payment == D("16133.77")
    assert ledger.rows[-1].closing_balance == D("0")
    from app.services.contract.domain import LoanContract  # noqa: F401  (existing engine cross-check below)
    emi = AmortizationService().calculate_emi(
        principal_amount=D("500000"), annual_interest_rate=D("0.10"), tenure_months=36, rounding_policy=HALF_UP)
    assert emi == ledger.rows[0].scheduled_payment


# ---------- quarterly reset ----------

def test_quarterly_reset_changes_rate_and_recalculates_emi():
    h = history((date(2025, 1, 1), "6.50"), (date(2025, 4, 1), "6.25"))
    ledger = FloatingRateShadowLedgerEngine().build(terms(), h)
    rows = ledger.rows
    assert rows[0].rate_at_period_start == D("0.0950")  # 6.50 + 3.00
    # Reset on 2025-04-01 = start of instalment 3's period? instalments: Feb1, Mar1, Apr1, May1
    # period 4 starts 2025-04-01 -> new rate 9.25%; EMI recalculated at instalment 4
    assert rows[3].period_start == date(2025, 4, 1)
    assert rows[3].rate_at_period_start == D("0.0925")
    assert rows[3].emi_recalculated and not rows[2].emi_recalculated
    assert ledger.rows[-1].closing_balance == D("0") and ledger.instalments == 12
    # interest of instalment 4 on its opening balance, ACT/365, 30 days: 
    assert rows[3].interest_component == (rows[3].opening_balance * D("0.0925") * D(30) / D(365)).quantize(D("0.01"), rounding="ROUND_HALF_UP")


def test_reset_lag_observes_earlier_benchmark_date():
    h = history((date(2024, 12, 1), "6.50"), (date(2025, 4, 1), "6.25"))
    no_lag = FloatingRateShadowLedgerEngine().build(terms(reference_lag_days=0), h)
    lag = FloatingRateShadowLedgerEngine().build(terms(reference_lag_days=1), h)  # observes 2025-03-31
    assert no_lag.rows[3].rate_at_period_start == D("0.0925")
    assert lag.rows[3].rate_at_period_start == D("0.0950")


def test_reset_inside_period_splits_interest_by_days():
    # Reset on 2025-03-16 falls inside the Mar-1..Apr-1 period (instalment 3). Rate 9.50% to Mar 15, 9.00% after.
    h = history((date(2025, 1, 1), "6.50"), (date(2025, 3, 16), "6.00"))
    t = terms(first_reset_date=date(2025, 3, 16), reset_frequency_months=12, reset_effect=ResetEffect.EXTEND_TENURE)
    row = FloatingRateShadowLedgerEngine().build(t, h).rows[2]
    assert [s.annual_rate for s in row.segments] == [D("0.0950"), D("0.0900")]
    assert [(s.end - s.start).days for s in row.segments] == [15, 16]
    expected = row.opening_balance * (D("0.095") * D(15) + D("0.09") * D(16)) / D(365)
    assert row.interest_component == expected.quantize(D("0.01"), rounding="ROUND_HALF_UP")


def test_equal_monthly_cannot_split_a_period():
    h = history((date(2025, 1, 1), "6.50"))
    with pytest.raises(UnsupportedConventionError):
        FloatingRateShadowLedgerEngine().build(
            terms(day_count=DC.EQUAL_MONTHLY, first_reset_date=date(2025, 3, 16)), h)


def test_extend_tenure_keeps_emi_and_runs_longer_when_rates_rise():
    h = history((date(2025, 1, 1), "6.50"), (date(2025, 4, 1), "9.50"))
    ledger = FloatingRateShadowLedgerEngine().build(terms(reset_effect=ResetEffect.EXTEND_TENURE), h)
    emis = {r.scheduled_payment for r in ledger.rows[:-1]}
    assert len(emis) == 1  # one fixed EMI
    assert ledger.instalments > 12 and ledger.cleared
    assert not any(r.emi_recalculated for r in ledger.rows)


def test_missing_benchmark_history_is_an_error_not_an_assumption():
    h = history((date(2025, 2, 1), "6.50"))  # nothing on/before disbursement 2025-01-01
    with pytest.raises(ContractValidationError) as e:
        FloatingRateShadowLedgerEngine().build(terms(), h)
    assert e.value.error_code == "BENCHMARK_DATA_MISSING"


def test_initial_rate_used_before_first_reset():
    h = history((date(2025, 1, 1), "6.50"), (date(2025, 4, 1), "6.25"))
    ledger = FloatingRateShadowLedgerEngine().build(terms(initial_rate=D("0.10")), h)
    assert ledger.rows[0].segments[0].rate_basis == "INITIAL_RATE"
    assert ledger.rows[0].rate_at_period_start == D("0.10")
    assert ledger.rows[3].segments[0].rate_basis == "BENCHMARK_PLUS_SPREAD"


def test_calculation_is_reproducible_and_fingerprinted():
    h = history((date(2025, 1, 1), "6.50"), (date(2025, 4, 1), "6.25"))
    a = FloatingRateShadowLedgerEngine().build(terms(), h)
    b = FloatingRateShadowLedgerEngine().build(terms(), h)
    c = FloatingRateShadowLedgerEngine().build(terms(spread=D("0.031")), h)
    assert a.calculation_fingerprint == b.calculation_fingerprint != c.calculation_fingerprint
    assert [r.closing_balance for r in a.rows] == [r.closing_balance for r in b.rows]


def test_balance_identity_and_principal_conservation():
    h = history((date(2025, 1, 1), "6.50"), (date(2025, 4, 1), "6.25"), (date(2025, 7, 1), "6.00"))
    ledger = FloatingRateShadowLedgerEngine().build(terms(), h)
    for r in ledger.rows:
        assert r.opening_balance - r.principal_component == r.closing_balance
        assert r.principal_component + r.interest_component == r.scheduled_payment
    assert sum(r.principal_component for r in ledger.rows) == D("100000")
