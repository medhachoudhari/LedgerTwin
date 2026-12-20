"""Compare lender-charged interest with the contract-based Shadow Ledger, period by period.

This module only OBSERVES. It states what the statement shows against what the contract and the loaded
benchmark history support. Observations are phrased "possible" because several explanations can produce
the same pattern (delayed reset, different spread, different day count, a different opening balance...);
testing those competing explanations is the job of the later fault-attribution engine.

Assumptions (also returned with every result):
* The implied rate divides the interest charged by the EXPECTED opening balance, not the lender's
  balance (the statement may not carry one). If the lender's balance differs, the implied rate is distorted.
* A posted INTEREST_CHARGE belongs to the first instalment period with  period_start < date <= due_date +
  charge_window_days  (date = value_date, else transaction_date).
"""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from app.services.floating.domain import FloatingLedger

_Q_RATE = Decimal("0.00000001")
_ZERO = Decimal("0")


@dataclass(frozen=True)
class InterestPosting:
    transaction_id: str
    effective_date: date
    amount: Decimal
    source_file: str
    source_row_number: int
    external_reference: str | None


def _f(d: Decimal | None) -> str | None:
    return None if d is None else format(d, "f")


def verify_interest(
    ledger: FloatingLedger,
    postings: list[InterestPosting],
    *,
    as_of_date: date,
    amount_tolerance: Decimal,
    rate_tolerance_bps: Decimal,
    charge_window_days: int,
) -> dict:
    from datetime import timedelta

    periods: list[dict] = []
    assigned: set[str] = set()
    rows = [r for r in ledger.rows if r.due_date <= as_of_date]
    for r in rows:
        frac = sum((s.year_fraction for s in r.segments), _ZERO)
        with localcontext() as ctx:
            ctx.prec = 34
            ctx.rounding = ROUND_HALF_EVEN
            exp_rate = (sum((s.annual_rate * s.year_fraction for s in r.segments), _ZERO) / frac).quantize(_Q_RATE)
        window_end = r.due_date + timedelta(days=charge_window_days)
        mine = [p for p in postings if p.transaction_id not in assigned and r.period_start < p.effective_date <= window_end]
        for p in mine:
            assigned.add(p.transaction_id)
        charged = sum((p.amount for p in mine), _ZERO) if mine else None
        entry: dict = {
            "instalment_number": r.instalment_number,
            "period_start": r.period_start.isoformat(),
            "due_date": r.due_date.isoformat(),
            "expected_opening_balance": _f(r.opening_balance),
            "expected_annual_rate": _f(exp_rate),
            "expected_interest": _f(r.interest_component),
            "charged_interest": _f(charged),
            "evidence_rows": [
                {"transaction_id": p.transaction_id, "date": p.effective_date.isoformat(), "amount": _f(p.amount),
                 "source_file": p.source_file, "source_row_number": p.source_row_number,
                 "external_reference": p.external_reference} for p in mine],
            "benchmark_evidence": [
                {"reset_date": s.reset_date.isoformat() if s.reset_date else None,
                 "benchmark_effective_date": s.benchmark_effective_date.isoformat() if s.benchmark_effective_date else None,
                 "benchmark_rate_percent": _f(s.benchmark_rate_percent),
                 "source_reference": s.benchmark_source_reference} for s in r.segments],
        }
        if charged is None:
            entry.update(status="NO_INTEREST_POSTED", classification="REQUIRES_CLARIFICATION",
                         difference=None, implied_annual_rate=None, rate_difference_bps=None,
                         note="No INTEREST_CHARGE row falls in this period; the statement may not itemise interest.")
        else:
            diff = charged - r.interest_component
            with localcontext() as ctx:
                ctx.prec = 34
                ctx.rounding = ROUND_HALF_EVEN
                implied = (charged / (r.opening_balance * frac)).quantize(_Q_RATE)
            bps = ((implied - exp_rate) * Decimal(10000)).quantize(Decimal("0.01"))
            within = abs(diff) <= amount_tolerance
            entry.update(
                difference=_f(diff), implied_annual_rate=_f(implied), rate_difference_bps=_f(bps),
                status="WITHIN_TOLERANCE" if within else ("CHARGED_ABOVE_EXPECTED" if diff > 0 else "CHARGED_BELOW_EXPECTED"),
                classification="CONTRACTUALLY_EXPLAINED" if within else "REQUIRES_CLARIFICATION",
                note=None)
            entry["_implied"] = implied
        entry["_exp_rate"] = exp_rate
        periods.append(entry)

    observations = _rate_observations(periods, rate_tolerance_bps)
    reset_checks = _reset_checks(ledger, periods, as_of_date, rate_tolerance_bps)
    unexpected = _unexpected_changes(periods, rate_tolerance_bps)
    observed = [p for p in periods if p["charged_interest"] is not None]
    total_expected = sum((Decimal(p["expected_interest"]) for p in observed), _ZERO)
    total_charged = sum((Decimal(p["charged_interest"]) for p in observed), _ZERO)
    unassigned = [p for p in postings if p.transaction_id not in assigned]
    for p in periods:
        p.pop("_implied", None)
        p.pop("_exp_rate", None)
    return {
        "as_of_date": as_of_date.isoformat(),
        "floating_run_fingerprint": ledger.calculation_fingerprint,
        "parameters": {"amount_tolerance": _f(amount_tolerance), "rate_tolerance_bps": _f(rate_tolerance_bps),
                       "charge_window_days": charge_window_days},
        "assumptions": [
            "Implied rate = interest charged / (EXPECTED opening balance x year fraction); the lender's own balance is not known.",
            "Interest postings are assigned to the first period with period_start < date <= due_date + charge_window_days.",
            "Observations are possibilities, not findings of error; several explanations can produce one pattern.",
        ],
        "periods": periods,
        "rate_observations": observations,
        "reset_checks": reset_checks,
        "rate_changes_outside_reset_schedule": unexpected,
        "totals": {
            "periods_checked": len(periods),
            "periods_with_interest_postings": len(observed),
            "periods_without_interest_postings": len(periods) - len(observed),
            "expected_interest_where_posted": _f(total_expected),
            "charged_interest_where_posted": _f(total_charged),
            "verified_statement_difference": _f(total_charged - total_expected),
            "difference_basis": "VERIFIED: statement interest minus contract-based expected interest, only for periods with posted interest",
        },
        "unassigned_interest_postings": [
            {"transaction_id": p.transaction_id, "date": p.effective_date.isoformat(), "amount": _f(p.amount),
             "source_file": p.source_file, "source_row_number": p.source_row_number} for p in unassigned],
    }


def _rate_observations(periods: list[dict], tol_bps: Decimal) -> list[dict]:
    tol = tol_bps / Decimal(10000)
    out: list[dict] = []
    # 1) expected rate changes: did the charged rate follow?
    for idx in range(1, len(periods)):
        old, new = periods[idx - 1]["_exp_rate"], periods[idx]["_exp_rate"]
        if old == new:
            continue
        delay = 0
        first_new = None
        diff_sum = _ZERO
        for j in range(idx, len(periods)):
            imp = periods[j].get("_implied")
            if imp is None:
                break
            if abs(imp - new) <= tol:
                first_new = periods[j]["instalment_number"]
                break
            if abs(imp - old) <= tol:
                delay += 1
                diff_sum += Decimal(periods[j]["difference"])
            else:
                break
        if delay:
            reduction = new < old
            out.append({
                "kind": "POSSIBLE_DELAYED_REDUCTION_TRANSMISSION" if reduction else "POSSIBLE_DELAYED_INCREASE_TRANSMISSION",
                "expected_change_from_instalment": periods[idx]["instalment_number"],
                "expected_old_annual_rate": _f(old), "expected_new_annual_rate": _f(new),
                "periods_still_at_old_rate": delay,
                "first_period_matching_new_rate": first_new,
                "verified_interest_difference_in_those_periods": _f(diff_sum),
                "statement": (
                    f"From instalment {periods[idx]['instalment_number']} the contract and loaded benchmark history imply "
                    f"{_f(new * 100)}% instead of {_f(old * 100)}%, yet interest charged for {delay} period(s) is consistent "
                    f"with the old rate. This is consistent with a delayed rate change but equally with other explanations "
                    f"(e.g. a different reset date or reference lag in the actual contract)."),
            })
    # 2) runs of periods whose implied rate fits neither the expected rate
    run: list[dict] = []

    def flush() -> None:
        if run:
            above = Decimal(run[0]["rate_difference_bps"]) > 0
            out.append({
                "kind": "POSSIBLE_RATE_ABOVE_EXPECTED" if above else "POSSIBLE_RATE_BELOW_EXPECTED",
                "instalments": [p["instalment_number"] for p in run],
                "average_rate_difference_bps": _f((sum((Decimal(p["rate_difference_bps"]) for p in run), _ZERO) / len(run)).quantize(Decimal("0.01"))),
                "verified_interest_difference_in_those_periods": _f(sum((Decimal(p["difference"]) for p in run), _ZERO)),
                "statement": "Charged interest implies a rate outside tolerance of the contract-based expected rate. "
                             "Possible causes include a different spread, reset timing, day count or opening balance.",
            })
            run.clear()

    for p in periods:
        imp = p.get("_implied")
        if imp is None:
            flush()
            continue
        outside = abs(imp - p["_exp_rate"]) > tol
        followed_delay = any(o.get("kind", "").startswith("POSSIBLE_DELAYED") and p["instalment_number"] >= o["expected_change_from_instalment"]
                             and p["instalment_number"] < o["expected_change_from_instalment"] + o["periods_still_at_old_rate"] for o in out)
        if outside and not followed_delay and (not run or (Decimal(p["rate_difference_bps"]) > 0) == (Decimal(run[0]["rate_difference_bps"]) > 0)):
            run.append(p)
        else:
            flush()
            if outside and not followed_delay:
                run.append(p)
    flush()
    return out


def _reset_checks(ledger: FloatingLedger, periods: list[dict], as_of: date, tol_bps: Decimal) -> list[dict]:
    """For every contractual reset up to the as-of date: what the contract and benchmark history imply, and whether the
    interest actually charged in the first affected period followed it."""
    tol = tol_bps / Decimal(10000)
    by_start = {date.fromisoformat(p["period_start"]): p for p in periods}
    seen: set[date] = set()
    prev_rate: Decimal | None = None
    out: list[dict] = []
    for row in ledger.rows:
        for seg in row.segments:
            if seg.reset_date is not None and seg.reset_date > ledger.terms.disbursement_date and seg.reset_date <= as_of \
                    and seg.reset_date not in seen and seg.rate_basis == "BENCHMARK_PLUS_SPREAD":
                seen.add(seg.reset_date)
                new, old = seg.annual_rate, prev_rate
                # first period that starts on or after the reset (a reset inside a period blends two rates there)
                first = next((p for start, p in sorted(by_start.items()) if start >= seg.reset_date), None)
                implied = Decimal(first["implied_annual_rate"]) if first and first["implied_annual_rate"] is not None else None
                if old is None or new == old:
                    status = "NO_CHANGE_EXPECTED"
                elif implied is None:
                    status = "NO_STATEMENT_DATA"
                elif abs(implied - new) <= tol:
                    status = "FOLLOWED_EXPECTED_RATE"
                elif abs(implied - old) <= tol:
                    status = "STILL_AT_PREVIOUS_RATE"
                else:
                    status = "NEITHER_RATE"
                if status == "NO_CHANGE_EXPECTED" and implied is None:
                    status = "NO_CHANGE_EXPECTED"
                out.append({
                    "reset_date": seg.reset_date.isoformat(),
                    "benchmark_observation_date": seg.benchmark_observation_date.isoformat() if seg.benchmark_observation_date else None,
                    "benchmark_effective_date": seg.benchmark_effective_date.isoformat() if seg.benchmark_effective_date else None,
                    "benchmark_rate_percent": _f(seg.benchmark_rate_percent),
                    "benchmark_source_reference": seg.benchmark_source_reference,
                    "previous_annual_rate": _f(old), "expected_new_annual_rate": _f(new),
                    "expected_change_bps": _f(((new - old) * Decimal(10000)).quantize(Decimal("0.01"))) if old is not None else None,
                    "first_period_checked": first["instalment_number"] if first else None,
                    "implied_annual_rate_in_that_period": _f(implied),
                    "status": status,
                })
            prev_rate = seg.annual_rate
    return out


def _unexpected_changes(periods: list[dict], tol_bps: Decimal) -> list[dict]:
    """Charged rate moved between consecutive periods although the contract implies no change in the expected rate."""
    tol = tol_bps / Decimal(10000)
    out: list[dict] = []
    for a, b in zip(periods, periods[1:]):
        ia, ib = a.get("_implied"), b.get("_implied")
        if ia is None or ib is None:
            continue
        if abs(a["_exp_rate"] - b["_exp_rate"]) <= Decimal("0.00000001") and abs(ib - ia) > tol:
            out.append({
                "from_instalment": a["instalment_number"], "to_instalment": b["instalment_number"],
                "from_implied_annual_rate": _f(ia), "to_implied_annual_rate": _f(ib),
                "change_bps": _f(((ib - ia) * Decimal(10000)).quantize(Decimal("0.01"))),
                "statement": "The rate implied by the interest charged changed although the contract and benchmark history imply no change "
                             "here. Possible causes include an off-schedule rate change, a different balance or day count; ask the lender "
                             "for the rate-change notice.",
            })
    return out
