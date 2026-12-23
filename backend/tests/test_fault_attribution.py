"""Fault-attribution engine on SYNTHETIC ground truth.

Each scenario injects a KNOWN fault by building the 'lender's' interest with the engine under that fault,
then checks that the search names it, keeps competing explanations visible, and does not over-claim.
Synthetic identification tests do not show accuracy on real lender data.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from app.core.config import DayCountConvention as DC, RoundingMode as RM
from app.services.attribution.engine import _shift_history_to_previous_point, attribute
from app.services.benchmark.domain import BenchmarkHistory, BenchmarkPoint
from app.services.contract.domain import RoundingPolicy
from app.services.floating.domain import FloatingLoanTerms, ResetEffect
from app.services.floating.engine import FloatingRateShadowLedgerEngine as Engine

PTS = [(date(2025, 1, 1), "6.50"), (date(2025, 4, 1), "6.25"), (date(2025, 7, 1), "6.00"),
       (date(2025, 10, 1), "6.00"), (date(2026, 1, 1), "5.75")]
HIST = BenchmarkHistory("TEST", [BenchmarkPoint("TEST", d, D(r), "SYNTHETIC-TEST") for d, r in PTS])
TERMS = FloatingLoanTerms(
    "SYN", D("1000000"), date(2025, 1, 1), date(2025, 2, 1), 24, "TEST", D("0.03"), DC.ACT_365, 3,
    date(2025, 4, 1), 0, ResetEffect.RECALC_EMI, RoundingPolicy(RM.ROUND_HALF_UP, 2))
BASE = Engine().build(TERMS, HIST)
DUE = {r.instalment_number: r.due_date for r in BASE.rows}
TOL = D("1.00")


def lender(terms=TERMS, hist=HIST, n=9) -> dict[int, D]:
    return {r.instalment_number: r.interest_component for r in Engine().build(terms, hist).rows[:n]}


def run(observed, **kw):
    return attribute(TERMS, HIST, observed, DUE, amount_tolerance=kw.pop("tol", TOL), **kw)


def fits(res):
    return [h for h in res["hypotheses"] if h["status"] == "FITS_ALL_OBSERVED_PERIODS"]


def test_clean_statement_has_nothing_to_explain():
    res = run(lender(TERMS, HIST))
    assert res["conclusion"]["status"] == "NO_DISCREPANCY_TO_EXPLAIN" and res["hypotheses"] == []


def test_no_observations_is_insufficient_data():
    assert run({})["conclusion"]["status"] == "INSUFFICIENT_DATA"


def test_delayed_transmission_identified_and_simpler_than_any_combination():
    res = run(lender(TERMS, _shift_history_to_previous_point(HIST)))
    f = fits(res)
    assert [h["kinds"] for h in f] == [["DELAYED_TRANSMISSION"]]
    assert res["conclusion"]["status"] == "ONE_FITTING_EXPLANATION"
    assert res["search_summary"]["combinations_dropped_as_redundant"] > 0
    assert all(len(h["kinds"]) == 1 for h in res["hypotheses"] if h["status"] == "FITS_ALL_OBSERVED_PERIODS")
    h = f[0]
    assert h["periods_explained"] == h["periods_observed"] == 9
    assert D(h["estimated_impact"]["whole_loan_total_interest_effect"]) > 0  # falling benchmark delayed => more interest
    mw = h["estimated_impact"]["month_wise"]
    assert mw[-1]["cumulative_estimated_effect"] == h["estimated_impact"]["observed_periods_total_effect"]
    assert h["estimated_impact"]["basis"].startswith("ESTIMATED_UNDER_THIS_HYPOTHESIS")


def test_wrong_spread_identified_as_fitted_parameter():
    res = run(lender(replace(TERMS, spread=D("0.0325"))))
    h = fits(res)
    assert [x["kinds"] for x in h] == [["INCORRECT_SPREAD"]]
    assert h[0]["fitted_parameters"]["spread"] == "0.0325" and h[0]["fitted_parameters"]["spread_change_bps"] == "25.0000"


def test_day_count_identified_with_hand_computed_first_period():
    res = run(lender(replace(TERMS, day_count=DC.ACT_360)))
    h = fits(res)
    assert [x["kinds"] for x in h] == [["INCORRECT_DAY_COUNT"]] and "ACT_360" in h[0]["assumptions"][0]
    first = h[0]["estimated_impact"]["month_wise"][0]
    # 1,000,000 x 9.50% x 31/360 = 8180.5555..  ; contract (ACT/365) 31/365 = 8068.4931..
    assert first["hypothesis_predicted_interest"] == "8180.56"
    assert first["contract_expected_interest"] == "8068.49"
    assert first["statement_interest"] == "8180.56"


def test_rounding_difference_detected_when_tolerance_is_zero():
    res = run(lender(replace(TERMS, rounding=RoundingPolicy(RM.ROUND_DOWN, 2))), tol=D("0.00"))
    kinds = [h["kinds"] for h in fits(res)]
    assert ["ROUNDING_POLICY_DIFFERENCE"] in kinds


def test_overlapping_faults_need_a_joint_explanation_and_overlap_is_reported():
    both = replace(TERMS, day_count=DC.ACT_360)
    res = run(lender(both, _shift_history_to_previous_point(HIST)))
    f = fits(res)
    assert f and all(len(h["kinds"]) == 2 for h in f)
    assert {"DELAYED_TRANSMISSION", "INCORRECT_DAY_COUNT"} in [set(h["kinds"]) for h in f]
    joint = next(h for h in f if set(h["kinds"]) == {"DELAYED_TRANSMISSION", "INCORRECT_DAY_COUNT"})
    imp = joint["estimated_impact"]
    assert imp["sum_of_component_effects_if_added_naively"] is not None
    assert D(imp["observed_periods_total_effect"]) == D(imp["sum_of_component_effects_if_added_naively"]) + D(imp["overlap_adjustment"])
    singles = [h for h in res["hypotheses"] if len(h["kinds"]) == 1]
    assert all(h["status"] != "FITS_ALL_OBSERVED_PERIODS" for h in singles)


def test_equally_fitting_explanations_are_reported_as_indistinguishable():
    # One benchmark reduction inside the observed window: 'previous value' and 'reductions not passed on'
    # predict the same interest, so the statement alone cannot separate them.
    res = run(lender(TERMS, _shift_history_to_previous_point(HIST), n=6))
    f = fits(res)
    kinds = {k for h in f for k in h["kinds"]}
    assert {"DELAYED_TRANSMISSION", "MISSED_REDUCTION"} <= kinds
    assert res["conclusion"]["status"] == "MULTIPLE_FITTING_EXPLANATIONS"
    for h in f:
        assert h["indistinguishable_from"] and h["evidence_needed_to_distinguish"]
    assert "cannot be told apart" in res["conclusion"]["statement"]


def test_fitted_parameter_not_trusted_on_two_periods():
    res = run(lender(replace(TERMS, spread=D("0.0325")), n=2))
    assert res["conclusion"]["status"] == "INSUFFICIENT_DATA"
    spread = next(h for h in res["hypotheses"] if h["kinds"] == ["INCORRECT_SPREAD"])
    assert spread["status"] == "INSUFFICIENT_EVIDENCE" and "tuning" in spread["why"]


def test_unexplained_difference_is_reported_as_unexplained():
    obs = lender(TERMS, HIST)
    obs = {k: v + D("500.00") * (1 if k % 2 else -1) * (k + 1) for k, v in obs.items()}  # erratic, fits no rule
    res = run(obs)
    assert res["conclusion"]["status"] in ("NO_FITTING_EXPLANATION", "PARTIAL_EXPLANATION_ONLY")
    assert not fits(res)
    assert any("NOT TESTED" in n for n in res["notes"])


def test_every_hypothesis_explains_why_it_fits_or_not():
    res = run(lender(replace(TERMS, day_count=DC.ACT_360)))
    assert all(h["why"] for h in res["hypotheses"])
    assert all("estimated_impact" in h for h in res["hypotheses"])


def test_single_late_reset_is_identified_when_the_reset_check_suspects_it():
    """Lender applies the July reset one instalment late only (ground truth); the data-driven hypothesis names that reset."""
    from app.services.attribution.engine import Alteration, _apply_ledger_alteration

    suspect = date(2025, 7, 1)
    alt = Alteration("RATE_TIMING", "RESET_APPLIED_LATE", "x", False, True, suspect)
    t_late, h_late = _apply_ledger_alteration(alt, TERMS, HIST)
    observed = lender(t_late, h_late, n=9)
    res = attribute(TERMS, HIST, observed, DUE, amount_tolerance=TOL, suspect_resets=[suspect])
    f = fits(res)
    assert [h["kinds"] for h in f] == [["RESET_APPLIED_LATE"]] and "2025-07-01" in f[0]["assumptions"][0]
    assert f[0]["evidence_needed_to_distinguish"]
    # without a suspect reset the search space has no explanation for this pattern, and says so rather than forcing one
    blind = attribute(TERMS, HIST, observed, DUE, amount_tolerance=TOL)
    assert not fits(blind) and blind["conclusion"]["status"] in ("NO_FITTING_EXPLANATION", "PARTIAL_EXPLANATION_ONLY")
