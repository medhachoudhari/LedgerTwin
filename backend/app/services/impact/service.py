"""Financial impact analysis (Module 7).

Two clearly separated kinds of number:
* VERIFIED: statement interest minus contract-based expected interest, for periods with posted interest.
  This depends only on the user-confirmed terms, the loaded benchmark history and the statement rows.
* ESTIMATED: what each tested explanation implies. These hold only IF the explanation is true.
"""

from decimal import Decimal

_ZERO = Decimal("0")


def _f(d: Decimal) -> str:
    return format(d, "f")


def build_impact(verification: dict, attribution: dict | None) -> dict:
    rows, cum = [], _ZERO
    over = under = _ZERO
    for p in verification["periods"]:
        if p["charged_interest"] is None:
            continue
        diff = Decimal(p["difference"])
        cum += diff
        over += diff if diff > 0 else _ZERO
        under += diff if diff < 0 else _ZERO
        rows.append({
            "instalment_number": p["instalment_number"], "due_date": p["due_date"],
            "expected_interest": p["expected_interest"], "charged_interest": p["charged_interest"],
            "difference": p["difference"], "cumulative_difference": _f(cum),
            "within_tolerance": p["classification"] == "CONTRACTUALLY_EXPLAINED",
        })
    verified = {
        "basis": "VERIFIED: statement interest minus contract-based expected interest (periods with posted interest only)",
        "periods_compared": len(rows),
        "periods_without_posted_interest": verification["totals"]["periods_without_interest_postings"],
        "net_difference": _f(cum),
        "total_charged_above_expected": _f(over),
        "total_charged_below_expected": _f(under),
        "month_wise": rows,
        "not_verifiable_from_statement": [
            "Difference in outstanding principal: the statement interest rows do not contain the lender's balance.",
            "Effects in periods with no posted interest.",
        ],
    }
    scenarios: list[dict] = []
    if attribution and attribution.get("hypotheses"):
        shown = [h for h in attribution["hypotheses"] if h["status"] in ("FITS_ALL_OBSERVED_PERIODS", "PARTIAL")][:8]
        for h in shown:
            imp = h["estimated_impact"]
            scenarios.append({
                "hypothesis_id": h["hypothesis_id"], "status": h["status"], "assumptions": h["assumptions"],
                "basis": "ESTIMATED: holds only if this explanation is true",
                "observed_periods_effect_vs_contract": imp["observed_periods_total_effect"],
                "estimated_outstanding_principal_effect": imp.get("estimated_outstanding_principal_effect"),
                "whole_loan_interest_effect": imp["whole_loan_total_interest_effect"],
                "overlap_adjustment": imp.get("overlap_adjustment"),
                "month_wise": [{"instalment_number": m["instalment_number"], "due_date": m["due_date"],
                                "estimated_effect": m["estimated_effect_vs_contract"],
                                "cumulative_estimated_effect": m["cumulative_estimated_effect"]} for m in imp["month_wise"]],
            })
    return {
        "verified": verified,
        "estimated_scenarios": scenarios,
        "scenario_note": ("Scenarios use the same statement and terms; where several fit equally they are alternatives, "
                          "not amounts to be added together." if scenarios else
                          "No fault-attribution run with fitting or partial scenarios was available."),
        "comparison_table": [
            {"scenario": "Contract-based expectation (user-confirmed terms)", "kind": "BASELINE", "observed_periods_effect": "0.00"},
            {"scenario": "Lender statement (as posted)", "kind": "VERIFIED", "observed_periods_effect": verified["net_difference"]},
            *[{"scenario": " + ".join(s["assumptions"]), "kind": "ESTIMATED", "observed_periods_effect": s["observed_periods_effect_vs_contract"]}
              for s in scenarios],
        ],
    }
