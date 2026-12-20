"""Fault-attribution engine (interest discrepancies).

Method: every hypothesis is a DETERMINISTIC re-calculation of the loan under one or two altered
assumptions (for example "the lender applied the previous benchmark value", "ACT/360 instead of ACT/365",
"spread of X"). Each altered ledger predicts interest per instalment; the prediction is compared with the
interest actually posted on the statement. No score is invented: a hypothesis is reported as FITS (every
observed period reproduced within the amount tolerance), PARTIAL, DOES_NOT_FIT, INSUFFICIENT_EVIDENCE or
NOT_APPLICABLE, with the residuals that justify the label.

Safeguards against over-claiming:
* Hypotheses that need a fitted parameter (spread, balance offset) cannot be called FITS from fewer than
  three observed periods, because a free parameter can always be tuned to a short series.
* Combinations are evaluated as ONE joint re-calculation, never by adding separate effects, so overlapping
  effects are not double counted; the difference from the naive sum is reported.
* A combination is listed only if it explains the data better than each of its parts.
* All hypotheses that fit are mutually indistinguishable on the available evidence; the result says so and
  names the document that would separate them.
* Nothing here asserts fault. A fit shows an explanation is arithmetically consistent, not that it happened.

Not tested here (needs payment/fee evidence; handled by the reconciliation engine): incorrect payment posting,
duplicate transactions, unexpected charges, and errors in the lender's opening balance beyond a constant offset.
"""

from dataclasses import dataclass, replace
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from itertools import combinations
from statistics import median
from typing import Callable, Sequence

from app.core.config import DayCountConvention, RoundingMode
from app.core.exceptions import ContractValidationError, UnsupportedConventionError
from app.services.amortization.service import add_months_preserving_anchor
from app.services.benchmark.domain import BenchmarkHistory, BenchmarkPoint
from app.services.contract.domain import RoundingPolicy
from app.services.floating.domain import FloatingLedger, FloatingLoanTerms
from app.services.floating.engine import FloatingRateShadowLedgerEngine
from app.utils.decimal_math import quantize_money

_ZERO = Decimal("0")
MIN_PERIODS_FOR_FITTED_PARAMETER = 3

EVIDENCE_NEEDED = {
    "DELAYED_TRANSMISSION": "Lender's rate-reset notice or interest-rate communication for the affected reset, showing the benchmark value used and the date from which the new rate applied.",
    "MISSED_REDUCTION": "Rate-change communications for each benchmark reduction, and the contract clause on whether reductions pass through automatically.",
    "INCORRECT_RESET_DATE": "Loan agreement / sanction letter clause fixing the reset dates, and the lender's reset notices showing the dates actually applied.",
    "OFF_SCHEDULE_RATE_APPLICATION": "Reset clause (does the rate change on the benchmark's effective date or on the next reset date?) and the lender's rate-change notices.",
    "RETROSPECTIVE_RATE_APPLICATION": "Lender's rate-change notice stating the date from which the new rate was applied, and the statement's interest computation for the period.",
    "RESET_APPLIED_LATE": "The lender's rate-reset notice for that specific reset (benchmark value used and the date the new rate applied) and the contract clause on when a reset takes effect.",
    "INCORRECT_SPREAD": "Loan agreement / sanction letter / KFS clause stating the spread, and any rate-revision letters that changed it.",
    "INCORRECT_DAY_COUNT": "Loan agreement clause on how interest is computed (days basis, 360 or 365), and the lender's interest-calculation statement.",
    "ROUNDING_POLICY_DIFFERENCE": "Lender's interest-calculation method (rounding step and mode), usually in the loan agreement or an interest certificate.",
    "INCORRECT_OPENING_BALANCE": "Lender's outstanding-balance statement for the periods concerned and the principal opening balance at disbursement.",
}


@dataclass(frozen=True)
class Alteration:
    family: str  # RATE_TIMING | DAY_COUNT | ROUNDING | SPREAD | BALANCE
    kind: str
    label: str
    fitted: bool
    ledger_level: bool  # False for BALANCE, which post-processes interest
    param: date | None = None  # e.g. the specific reset date a RESET_APPLIED_LATE hypothesis concerns


def _shift_history_to_previous_point(history: BenchmarkHistory) -> BenchmarkHistory:
    pts = list(history.points)
    out = [pts[0]] + [replace(cur, rate_percent=prev.rate_percent) for prev, cur in zip(pts[:-1], pts[1:])]
    return BenchmarkHistory(history.benchmark_name, out)


def _ratchet_history(history: BenchmarkHistory) -> BenchmarkHistory:
    out: list[BenchmarkPoint] = []
    top = None
    for p in history.points:
        top = p.rate_percent if top is None or p.rate_percent > top else top
        out.append(replace(p, rate_percent=top))
    return BenchmarkHistory(history.benchmark_name, out)


def _contract_reset_dates(terms: FloatingLoanTerms) -> list[date]:
    return FloatingRateShadowLedgerEngine._reset_dates(terms)  # noqa: SLF001 (same package family)


def _prev_due(terms: FloatingLoanTerms, on: date) -> date:
    """Instalment due date (or disbursement) on or before ``on``: the start of the period containing it."""
    k, best = 0, terms.disbursement_date
    while True:
        due = add_months_preserving_anchor(terms.first_payment_date, k)
        if due > on:
            return best
        best = due
        k += 1
        if k > 1300:
            return best


def alteration_catalogue(terms: FloatingLoanTerms, suspect_resets: Sequence[date] = ()) -> list[Alteration]:
    cat = [
        Alteration("RATE_TIMING", "DELAYED_TRANSMISSION", "Each reset used the previous benchmark value (delayed transmission)", False, True),
        Alteration("RATE_TIMING", "MISSED_REDUCTION", "Benchmark reductions were not passed on (rate only moves up)", False, True),
        Alteration("RATE_TIMING", "INCORRECT_RESET_DATE", "Reset schedule shifted one month later", False, True),
        Alteration("RATE_TIMING", "INCORRECT_RESET_DATE", "Reset schedule shifted two months later", False, True),
        Alteration("RATE_TIMING", "INCORRECT_RESET_DATE", "Reset schedule shifted one month earlier", False, True),
        Alteration("RATE_TIMING", "OFF_SCHEDULE_RATE_APPLICATION", "New rate applied from each benchmark change date instead of the contractual reset date", False, True),
        Alteration("RATE_TIMING", "RETROSPECTIVE_RATE_APPLICATION", "New rate applied back to the start of the instalment period containing the reset", False, True),
    ]
    # Data-driven candidates: only resets whose first affected period did not follow the expected rate are suspected.
    for d in sorted(set(suspect_resets)):
        cat.append(Alteration("RATE_TIMING", "RESET_APPLIED_LATE", f"The {d.isoformat()} reset was applied at the next instalment date instead", False, True, d))
    for conv in DayCountConvention:
        if conv != terms.day_count:
            cat.append(Alteration("DAY_COUNT", "INCORRECT_DAY_COUNT", f"Interest computed on {conv.value} instead of {terms.day_count.value}", False, True))
    for mode in RoundingMode:
        if mode != terms.rounding.rounding_mode:
            cat.append(Alteration("ROUNDING", "ROUNDING_POLICY_DIFFERENCE", f"Interest rounded with {mode.value} instead of {terms.rounding.rounding_mode.value}", False, True))
    cat.append(Alteration("SPREAD", "INCORRECT_SPREAD", "A different spread over the benchmark (fitted from the statement)", True, True))
    cat.append(Alteration("BALANCE", "INCORRECT_OPENING_BALANCE", "Interest computed on a balance higher or lower by a constant amount (fitted)", True, False))
    return cat


def _apply_ledger_alteration(alt: Alteration, terms: FloatingLoanTerms, history: BenchmarkHistory):
    if alt.kind == "DELAYED_TRANSMISSION":
        return terms, _shift_history_to_previous_point(history)
    if alt.kind == "MISSED_REDUCTION":
        return terms, _ratchet_history(history)
    if alt.kind == "INCORRECT_RESET_DATE":
        months = 1 if "one month later" in alt.label else 2 if "two months later" in alt.label else -1
        base = terms.first_reset_date
        y, m = divmod(base.year * 12 + (base.month - 1) + months, 12)
        import calendar

        day = min(base.day, calendar.monthrange(y, m + 1)[1])
        return replace(terms, first_reset_date=date(y, m + 1, day)), history
    if alt.kind == "OFF_SCHEDULE_RATE_APPLICATION":
        dates = tuple(p.effective_date for p in history.points if p.effective_date > terms.disbursement_date)
        return replace(terms, reset_dates_override=dates, first_reset_date=dates[0] if dates else terms.first_reset_date), history
    if alt.kind == "RETROSPECTIVE_RATE_APPLICATION":
        dates = tuple(_prev_due(terms, d) for d in _contract_reset_dates(terms))
        return replace(terms, reset_dates_override=dates), history
    if alt.kind == "RESET_APPLIED_LATE":
        k, nxt = 0, None
        while nxt is None and k < 1300:
            due = add_months_preserving_anchor(terms.first_payment_date, k)
            if due > alt.param:
                nxt = due
            k += 1
        dates = tuple(nxt if d == alt.param else d for d in _contract_reset_dates(terms))
        return replace(terms, reset_dates_override=dates), history
    if alt.kind == "INCORRECT_DAY_COUNT":
        conv = next(c for c in DayCountConvention if c.value in alt.label.split(" instead")[0])
        return replace(terms, day_count=conv), history
    if alt.kind == "ROUNDING_POLICY_DIFFERENCE":
        mode = next(m for m in RoundingMode if m.value in alt.label.split(" instead")[0])
        return replace(terms, rounding=RoundingPolicy(mode, terms.rounding.monetary_precision)), history
    raise ValueError(alt.kind)


def _fraction(row) -> Decimal:
    return sum((s.year_fraction for s in row.segments), _ZERO)


def _eff_rate(row) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 34
        ctx.rounding = ROUND_HALF_EVEN
        return sum((s.annual_rate * s.year_fraction for s in row.segments), _ZERO) / _fraction(row)


def _fit_spread(ledger: FloatingLedger, observed: dict[int, Decimal]) -> Decimal:
    deltas = []
    for r in ledger.rows:
        if r.instalment_number in observed and r.opening_balance > 0:
            implied = observed[r.instalment_number] / (r.opening_balance * _fraction(r))
            deltas.append(implied - _eff_rate(r))
    if not deltas:
        return _ZERO
    m = Decimal(str(median(deltas)))
    return (m / Decimal("0.0001")).quantize(Decimal("1"), rounding="ROUND_HALF_EVEN") * Decimal("0.0001")


def _fit_balance_offset(ledger: FloatingLedger, observed: dict[int, Decimal]) -> Decimal:
    offs = []
    for r in ledger.rows:
        if r.instalment_number in observed:
            rate_x_frac = _eff_rate(r) * _fraction(r)
            if rate_x_frac > 0:
                offs.append(observed[r.instalment_number] / rate_x_frac - r.opening_balance)
    if not offs:
        return _ZERO
    return Decimal(str(median(offs))).quantize(Decimal("1"), rounding="ROUND_HALF_EVEN")


@dataclass
class _Evaluation:
    predicted: dict[int, Decimal]
    ledger: FloatingLedger | None
    fitted: dict[str, str]


def _evaluate(alts: tuple[Alteration, ...], terms: FloatingLoanTerms, history: BenchmarkHistory,
              observed: dict[int, Decimal]) -> _Evaluation:
    engine = FloatingRateShadowLedgerEngine()
    t, h = terms, history
    for a in alts:
        if a.family in ("RATE_TIMING", "DAY_COUNT", "ROUNDING"):
            t, h = _apply_ledger_alteration(a, t, h)
    fitted: dict[str, str] = {}
    if any(a.family == "SPREAD" for a in alts):
        interim = engine.build(t, h)
        delta = _fit_spread(interim, observed)
        t = replace(t, spread=t.spread + delta)
        fitted["spread"] = format(t.spread, "f")
        fitted["spread_change_bps"] = format(delta * Decimal(10000), "f")
    ledger = engine.build(t, h)
    prec, mode = t.rounding.monetary_precision, t.rounding.rounding_mode
    if any(a.family == "BALANCE" for a in alts):
        off = _fit_balance_offset(ledger, observed)
        fitted["balance_offset"] = format(off, "f")
        predicted = {r.instalment_number: quantize_money((r.opening_balance + off) * _eff_rate(r) * _fraction(r), prec, mode)
                     for r in ledger.rows}
    else:
        predicted = {r.instalment_number: r.interest_component for r in ledger.rows}
    return _Evaluation(predicted, ledger, fitted)


def _metrics(pred: dict[int, Decimal], observed: dict[int, Decimal], tol: Decimal) -> dict:
    res = {k: observed[k] - pred.get(k, _ZERO) for k in observed}
    return {
        "explained": sum(1 for v in res.values() if abs(v) <= tol),
        "observed": len(observed),
        "sum_abs": sum((abs(v) for v in res.values()), _ZERO),
        "max_abs": max((abs(v) for v in res.values()), default=_ZERO),
        "residuals": res,
    }


def _f(d: Decimal | None) -> str | None:
    return None if d is None else format(d, "f")


def attribute(
    terms: FloatingLoanTerms,
    history: BenchmarkHistory,
    observed: dict[int, Decimal],
    due_dates: dict[int, date],
    *,
    amount_tolerance: Decimal,
    max_combination_size: int = 2,
    suspect_resets: Sequence[date] = (),
) -> dict:
    """Test competing explanations for ``observed`` (instalment number -> interest actually charged)."""
    base_eval = _evaluate((), terms, history, observed)
    base = _metrics(base_eval.predicted, observed, amount_tolerance)
    notes = [
        "Predictions re-build the whole loan under each hypothesis, so balances evolve consistently with it.",
        "The lender's own balance and payment history are not used; payments are assumed to follow the contract.",
        "NOT TESTED: incorrect payment posting, duplicate transactions, unexpected charges, and balance errors other "
        "than a constant offset (see the reconciliation results for those).",
    ]
    out: dict = {
        "amount_tolerance": _f(amount_tolerance),
        "observed_periods": len(observed),
        "baseline_contract_expectation": {
            "periods_explained": base["explained"], "sum_absolute_residual": _f(base["sum_abs"]),
        },
        "notes": notes,
    }
    if not observed:
        out.update(conclusion={"status": "INSUFFICIENT_DATA", "statement": "No posted interest charges to explain."}, hypotheses=[])
        return out
    if base["explained"] == base["observed"]:
        out.update(conclusion={"status": "NO_DISCREPANCY_TO_EXPLAIN",
                               "statement": "Every observed interest charge is within tolerance of the contract-based expectation."},
                   hypotheses=[])
        return out

    catalogue = alteration_catalogue(terms, suspect_resets)
    candidates: list[tuple[Alteration, ...]] = [(a,) for a in catalogue]
    for size in range(2, max(2, min(max_combination_size, 3)) + 1):
        for combo in combinations(catalogue, size):
            if len({a.family for a in combo}) == size:
                candidates.append(combo)

    results: list[dict] = []
    singles: dict[tuple[Alteration, ...], dict] = {}
    not_applicable: list[dict] = []
    dropped_identical = 0
    for alts in candidates:
        try:
            ev = _evaluate(alts, terms, history, observed)
        except (ContractValidationError, UnsupportedConventionError) as exc:
            if len(alts) == 1:
                not_applicable.append({"hypothesis": alts[0].label, "kind": alts[0].kind, "reason": exc.message})
            continue
        m = _metrics(ev.predicted, observed, amount_tolerance)
        if all(ev.predicted.get(k) == base_eval.predicted.get(k) for k in observed):
            dropped_identical += 1  # indistinguishable from the contract on this loan: not a hypothesis
            continue
        entry = {"alts": alts, "eval": ev, "m": m}
        if len(alts) == 1:
            singles[alts] = entry
        results.append(entry)

    def best_component(entry) -> tuple[int, Decimal]:
        comps = [singles[(a,)]["m"] for a in entry["alts"] if (a,) in singles]
        if not comps:
            return (-1, Decimal("Infinity"))
        top = max(c["explained"] for c in comps)
        return top, min(c["sum_abs"] for c in comps if c["explained"] == top)

    kept: list[dict] = []
    redundant = 0
    for e in results:
        if len(e["alts"]) > 1:
            top, resid = best_component(e)
            all_fit_part = any(singles.get((a,)) and singles[(a,)]["m"]["explained"] == len(observed) for a in e["alts"])
            if all_fit_part or not (e["m"]["explained"] > top or (e["m"]["explained"] == top and e["m"]["sum_abs"] < resid / 2)):
                redundant += 1
                continue
        kept.append(e)

    def status(e) -> str:
        fitted = any(a.fitted for a in e["alts"])
        if fitted and len(observed) < MIN_PERIODS_FOR_FITTED_PARAMETER:
            return "INSUFFICIENT_EVIDENCE"
        if e["m"]["explained"] == len(observed):
            return "FITS_ALL_OBSERVED_PERIODS"
        if e["m"]["explained"] > base["explained"] and 2 * e["m"]["explained"] >= len(observed):
            return "PARTIAL"
        return "DOES_NOT_FIT"

    rank = {"FITS_ALL_OBSERVED_PERIODS": 0, "PARTIAL": 1, "INSUFFICIENT_EVIDENCE": 2, "DOES_NOT_FIT": 3}
    for e in kept:
        e["status"] = status(e)
    kept.sort(key=lambda e: (rank[e["status"]], len(e["alts"]), -e["m"]["explained"], e["m"]["sum_abs"]))
    kept = [e for e in kept if len(e["alts"]) == 1 or e["status"] in ("FITS_ALL_OBSERVED_PERIODS", "PARTIAL")][:40]

    fits = [e for e in kept if e["status"] == "FITS_ALL_OBSERVED_PERIODS"]
    hyps: list[dict] = []
    for i, e in enumerate(kept, 1):
        hid = f"H-{i:03d}"
        e["id"] = hid
    for e in kept:
        ev, m = e["eval"], e["m"]
        month_wise, cum = [], _ZERO
        for k in sorted(observed):
            eff = ev.predicted.get(k, _ZERO) - base_eval.predicted.get(k, _ZERO)
            cum += eff
            month_wise.append({"instalment_number": k, "due_date": due_dates[k].isoformat(),
                               "contract_expected_interest": _f(base_eval.predicted.get(k)),
                               "hypothesis_predicted_interest": _f(ev.predicted.get(k)),
                               "statement_interest": _f(observed[k]),
                               "residual_statement_minus_prediction": _f(m["residuals"][k]),
                               "estimated_effect_vs_contract": _f(eff), "cumulative_estimated_effect": _f(cum)})
        parts = [singles[(a,)]["eval"] for a in e["alts"] if (a,) in singles]
        naive = sum((sum((p.predicted.get(k, _ZERO) - base_eval.predicted.get(k, _ZERO) for k in observed), _ZERO) for p in parts), _ZERO)
        joint = sum((ev.predicted.get(k, _ZERO) - base_eval.predicted.get(k, _ZERO) for k in observed), _ZERO)
        whole = None
        if ev.ledger is not None and e["eval"].ledger is not None and not any(a.family == "BALANCE" for a in e["alts"]):
            whole = ev.ledger.total_interest - base_eval.ledger.total_interest
        last = max(observed)
        principal_effect = None
        if ev.ledger is not None and base_eval.ledger is not None:
            cl_h = {r.instalment_number: r.closing_balance for r in ev.ledger.rows}
            cl_b = {r.instalment_number: r.closing_balance for r in base_eval.ledger.rows}
            principal_effect = cl_h.get(last, _ZERO) - cl_b.get(last, _ZERO)
            if "balance_offset" in ev.fitted:
                principal_effect += Decimal(ev.fitted["balance_offset"])
        worst = max(observed, key=lambda k: abs(m["residuals"][k]))
        if e["status"] == "FITS_ALL_OBSERVED_PERIODS":
            why = (f"Reproduces the interest posted in all {m['observed']} observed periods within {_f(amount_tolerance)} "
                   f"(largest residual {_f(m['max_abs'])}).")
        elif e["status"] == "INSUFFICIENT_EVIDENCE":
            why = (f"Uses a parameter fitted to the statement and only {m['observed']} period(s) are observed "
                   f"(at least {MIN_PERIODS_FOR_FITTED_PARAMETER} needed); a fit cannot be distinguished from tuning.")
        elif e["status"] == "PARTIAL":
            why = (f"Reproduces {m['explained']} of {m['observed']} periods (contract expectation: {base['explained']}); "
                   f"instalment {worst} is left with a residual of {_f(m['residuals'][worst])}.")
        else:
            why = (f"Does not improve on the contract expectation ({m['explained']} of {m['observed']} periods); "
                   f"instalment {worst}: predicted {_f(ev.predicted.get(worst))}, statement {_f(observed[worst])}.")
        hyps.append({
            "hypothesis_id": e["id"], "status": e["status"],
            "kinds": [a.kind for a in e["alts"]], "assumptions": [a.label for a in e["alts"]],
            "fitted_parameters": ev.fitted, "number_of_assumptions": len(e["alts"]),
            "periods_explained": m["explained"], "periods_observed": m["observed"],
            "sum_absolute_residual": _f(m["sum_abs"]), "max_absolute_residual": _f(m["max_abs"]),
            "why": why,
            "indistinguishable_from": [x["id"] for x in fits if x["id"] != e["id"]] if e["status"] == "FITS_ALL_OBSERVED_PERIODS" else [],
            "evidence_needed_to_distinguish": sorted({EVIDENCE_NEEDED[a.kind] for a in e["alts"]}),
            "estimated_impact": {
                "basis": "ESTIMATED_UNDER_THIS_HYPOTHESIS (not a verified lender error)",
                "observed_periods_total_effect": _f(joint),
                "whole_loan_total_interest_effect": _f(whole),
                "estimated_outstanding_principal_effect": _f(principal_effect),
                "principal_effect_as_of_instalment": last,
                "principal_effect_note": "Closing principal at that instalment under this hypothesis minus the contract expectation, "
                                         "if each instalment followed the hypothesised rate path. An estimate, not a lender balance.",
                "sum_of_component_effects_if_added_naively": _f(naive) if len(e["alts"]) > 1 else None,
                "overlap_adjustment": _f(joint - naive) if len(e["alts"]) > 1 else None,
                "month_wise": month_wise,
            },
        })

    if fits:
        simplest = min(len(e["alts"]) for e in fits)
        ids = [e["id"] for e in fits]
        statement = (f"{len(fits)} candidate explanation(s) reproduce every observed interest charge ({', '.join(ids)}). "
                     + ("They cannot be told apart from the statement alone; see the evidence listed for each."
                        if len(fits) > 1 else "Only one tested explanation fits; this does not show it is what happened.")
                     + f" Fewest assumptions among them: {simplest}.")
        status_c = "MULTIPLE_FITTING_EXPLANATIONS" if len(fits) > 1 else "ONE_FITTING_EXPLANATION"
    elif any(e["status"] == "PARTIAL" for e in kept):
        status_c, statement = "PARTIAL_EXPLANATION_ONLY", "No tested explanation reproduces every period; partial fits are listed with their residuals."
    elif any(e["status"] == "INSUFFICIENT_EVIDENCE" for e in kept):
        status_c, statement = "INSUFFICIENT_DATA", "Too few observed periods to test fitted-parameter explanations; add more statement months."
    else:
        status_c, statement = "NO_FITTING_EXPLANATION", "None of the tested explanations reproduces the posted interest; the difference is unexplained by this search space and more evidence is needed."
    out.update(
        conclusion={"status": status_c, "statement": statement},
        search_summary={"single_hypotheses_generated": len(catalogue),
                        "candidates_evaluated": len(candidates),
                        "omitted_identical_to_contract_on_this_loan": dropped_identical,
                        "combinations_dropped_as_redundant": redundant,
                        "not_applicable": not_applicable, "max_combination_size": max_combination_size},
        hypotheses=hyps,
    )
    return out
