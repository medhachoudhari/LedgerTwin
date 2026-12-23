"""ActuVerify: Compile-time Z3 (QF_LRA) verifier for Catala-style rule packs.

IMPORTANT ARCHITECTURAL RULE:
Z3 runs strictly offline at compile/verification time over linear symbolic rule
constraints (QF_LRA). Z3 is NEVER used for runtime rupee calculations, which use
strict Python ``decimal.Decimal`` arithmetic exclusively.
"""

from __future__ import annotations

from datetime import date
import json
from typing import Any

from app.core.exceptions import ConfigurationError, ContractValidationError
from app.models.rules import RuleClauseRecord, RulePackRecord
from app.schemas.rules import RuleVerificationFinding, RuleVerifyResponse


def _import_z3():
    try:
        import z3  # type: ignore[import-untyped]
        return z3
    except ImportError as exc:
        raise ConfigurationError(
            "z3-solver is not installed in this environment; compile-time rule verification cannot run.",
            error_code="Z3_SOLVER_UNAVAILABLE",
        ) from exc


def _parse_json_obj(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def _to_epoch_day(d: date) -> int:
    return (d - date(1970, 1, 1)).days


def _from_epoch_day(days: int) -> str:
    return date.fromordinal(date(1970, 1, 1).toordinal() + days).isoformat()


def _z3_num_str(val: Any) -> str:
    if hasattr(val, "as_decimal"):
        return str(val.as_decimal(4)).rstrip("?")
    return str(val)


class ActuVerifyService:
    """Offline compile-time Z3 QF_LRA checker for gap, conflict, and invariant verification."""

    def verify_pack(self, pack: RulePackRecord) -> RuleVerifyResponse:
        clauses = list(pack.clauses)
        if not clauses:
            raise ContractValidationError(
                "Cannot verify an empty rule pack with zero clauses.",
                error_code="RULE_PACK_EMPTY",
            )

        z3 = _import_z3()
        findings: list[RuleVerificationFinding] = []

        parsed_clauses = []
        for c in clauses:
            cond = _parse_json_obj(c.exception_condition)
            ast = _parse_json_obj(c.rule_ast_json)
            cap = _parse_json_obj(c.cap_or_floor)
            merged = {**cond, **ast}
            start_day = _to_epoch_day(c.effective_date)
            end_day = _to_epoch_day(c.end_date) if c.end_date is not None else start_day + 3650
            dpd_min = int(merged.get("dpd_min", 0))
            dpd_max = int(merged.get("dpd_max", 3650))
            amt_min = str(merged.get("amount_min", "0"))
            amt_max = str(merged.get("amount_max", "100000000"))
            parsed_clauses.append(
                {
                    "record": c,
                    "merged": merged,
                    "cap": cap,
                    "start_day": start_day,
                    "end_day": end_day,
                    "dpd_min": dpd_min,
                    "dpd_max": dpd_max,
                    "amt_min": amt_min,
                    "amt_max": amt_max,
                }
            )

        # Shared symbolic QF_LRA domain variables.
        day_var = z3.Real("day")
        dpd_var = z3.Real("dpd")
        amt_var = z3.Real("amount")

        pack_start = min(item["start_day"] for item in parsed_clauses)
        pack_end = max(item["end_day"] for item in parsed_clauses)
        pack_dpd_min = min(item["dpd_min"] for item in parsed_clauses)
        pack_dpd_max = max(item["dpd_max"] for item in parsed_clauses)
        pack_amt_min = min(float_free := [item["amt_min"] for item in parsed_clauses], key=lambda x: z3.RealVal(x).as_fraction())
        pack_amt_max = max(float_free, key=lambda x: z3.RealVal(x).as_fraction())

        domain_bounds = z3.And(
            day_var >= z3.RealVal(pack_start),
            day_var <= z3.RealVal(pack_end),
            dpd_var >= z3.RealVal(pack_dpd_min),
            dpd_var <= z3.RealVal(pack_dpd_max),
            amt_var >= z3.RealVal(pack_amt_min),
            amt_var <= z3.RealVal(pack_amt_max),
        )

        def clause_pred(item: dict[str, Any]):
            return z3.And(
                day_var >= z3.RealVal(item["start_day"]),
                day_var <= z3.RealVal(item["end_day"]),
                dpd_var >= z3.RealVal(item["dpd_min"]),
                dpd_var <= z3.RealVal(item["dpd_max"]),
                amt_var >= z3.RealVal(item["amt_min"]),
                amt_var <= z3.RealVal(item["amt_max"]),
            )

        # 1. Gap Detection (∅): Is any point in the pack's domain uncovered?
        gap_solver = z3.SolverFor("QF_LRA")
        gap_solver.add(domain_bounds)
        gap_solver.add(z3.Not(z3.Or([clause_pred(item) for item in parsed_clauses])))
        if gap_solver.check() == z3.sat:
            model = gap_solver.model()
            day_num = int(model[day_var].as_fraction())
            findings.append(
                RuleVerificationFinding(
                    property="GAP_DETECTION",
                    code="GAP_FOUND",
                    message=(
                        "Uncovered region detected in rule pack domain (∅): "
                        f"date={_from_epoch_day(day_num)}, dpd={_z3_num_str(model[dpd_var])}, "
                        f"amount={_z3_num_str(model[amt_var])}."
                    ),
                    clause_ids=[item["record"].clause_uid for item in parsed_clauses],
                    counterexample={
                        "uncovered_date": _from_epoch_day(day_num),
                        "dpd": _z3_num_str(model[dpd_var]),
                        "amount": _z3_num_str(model[amt_var]),
                    },
                )
            )

        # 2. Conflict Detection (⊛): Two clauses at same priority overlapping with contradictory outputs.
        for idx, left in enumerate(parsed_clauses):
            for right in parsed_clauses[idx + 1 :]:
                lc: RuleClauseRecord = left["record"]
                rc: RuleClauseRecord = right["record"]
                if lc.priority != rc.priority:
                    continue

                contradictory = (
                    lc.rounding_mode != rc.rounding_mode
                    or lc.day_count_convention != rc.day_count_convention
                    or str(left["merged"].get("rate_pct", "")) != str(right["merged"].get("rate_pct", ""))
                    or str(left["merged"].get("penal_rate_pct", "")) != str(right["merged"].get("penal_rate_pct", ""))
                )
                if not contradictory:
                    continue

                conf_solver = z3.SolverFor("QF_LRA")
                conf_solver.add(domain_bounds, clause_pred(left), clause_pred(right))
                if conf_solver.check() == z3.sat:
                    model = conf_solver.model()
                    day_num = int(model[day_var].as_fraction())
                    findings.append(
                        RuleVerificationFinding(
                            property="CONFLICT_DETECTION",
                            code="CONFLICT_FOUND",
                            message=(
                                f"Conflict (⊛) at priority {lc.priority} between clauses {lc.clause_uid} and {rc.clause_uid}: "
                                "overlapping domain produces contradictory rule outputs."
                            ),
                            clause_ids=[lc.clause_uid, rc.clause_uid],
                            counterexample={
                                "overlap_date": _from_epoch_day(day_num),
                                "dpd": _z3_num_str(model[dpd_var]),
                                "amount": _z3_num_str(model[amt_var]),
                                "left_output": {
                                    "rounding_mode": lc.rounding_mode,
                                    "day_count": lc.day_count_convention,
                                    "rate_pct": left["merged"].get("rate_pct"),
                                },
                                "right_output": {
                                    "rounding_mode": rc.rounding_mode,
                                    "day_count": rc.day_count_convention,
                                    "rate_pct": right["merged"].get("rate_pct"),
                                },
                            },
                        )
                    )

        # 3. Regulatory Invariants (QF_LRA):
        #    (a) Penal charge base <= overdue amount
        #    (b) No negative amortization unless explicitly flagged
        overdue_var = z3.Real("overdue_amount")
        total_prin_var = z3.Real("total_principal")
        penal_base_var = z3.Real("penal_base")
        accrued_int_var = z3.Real("accrued_interest")
        payment_var = z3.Real("monthly_payment")

        for item in parsed_clauses:
            c: RuleClauseRecord = item["record"]
            m = item["merged"]

            # 3a. Penal base check
            penal_base_type = str(m.get("penal_base", "OVERDUE_AMOUNT")).upper()
            penal_ratio = str(m.get("penal_base_ratio", "1"))
            inv_penal = z3.SolverFor("QF_LRA")
            inv_penal.add(overdue_var > z3.RealVal("0"), total_prin_var > overdue_var)
            if penal_base_type == "TOTAL_PRINCIPAL":
                inv_penal.add(penal_base_var == total_prin_var)
            else:
                inv_penal.add(penal_base_var == overdue_var * z3.RealVal(penal_ratio))
            # Check if invariant `penal_base <= overdue_amount` can be violated.
            inv_penal.add(penal_base_var > overdue_var)
            if inv_penal.check() == z3.sat:
                model = inv_penal.model()
                findings.append(
                    RuleVerificationFinding(
                        property="REGULATORY_INVARIANTS",
                        code="INVARIANT_VIOLATION",
                        message=(
                            f"Clause {c.clause_uid} violates penal charge invariant (penal_base <= overdue_amount): "
                            f"penal_base={penal_base_type} (ratio={penal_ratio})."
                        ),
                        clause_ids=[c.clause_uid],
                        counterexample={
                            "overdue_amount": _z3_num_str(model[overdue_var]),
                            "penal_base": _z3_num_str(model[penal_base_var]),
                            "penal_base_type": penal_base_type,
                        },
                    )
                )

            # 3b. Negative amortization check (unless explicitly flagged)
            neg_am_explicit = bool(m.get("explicit_negative_amortization_flag", False))
            allow_neg_am = bool(m.get("allow_negative_amortization", False))
            min_payment_cov = str(m.get("min_payment_interest_coverage_ratio", "1"))
            if not neg_am_explicit:
                inv_neg = z3.SolverFor("QF_LRA")
                inv_neg.add(accrued_int_var > z3.RealVal("0"), payment_var >= z3.RealVal("0"))
                if allow_neg_am:
                    inv_neg.add(payment_var < accrued_int_var)
                else:
                    inv_neg.add(payment_var == accrued_int_var * z3.RealVal(min_payment_cov))
                inv_neg.add(payment_var < accrued_int_var)
                if inv_neg.check() == z3.sat:
                    model = inv_neg.model()
                    findings.append(
                        RuleVerificationFinding(
                            property="REGULATORY_INVARIANTS",
                            code="INVARIANT_VIOLATION",
                            message=(
                                f"Clause {c.clause_uid} allows negative amortization (monthly_payment < accrued_interest) "
                                "without explicit_negative_amortization_flag=true."
                            ),
                            clause_ids=[c.clause_uid],
                            counterexample={
                                "accrued_interest": _z3_num_str(model[accrued_int_var]),
                                "monthly_payment": _z3_num_str(model[payment_var]),
                            },
                        )
                    )

        if not findings:
            status = "VERIFIED"
        else:
            codes = {f.code for f in findings}
            if "INVARIANT_VIOLATION" in codes:
                status = "INVARIANT_VIOLATION"
            elif "CONFLICT_FOUND" in codes:
                status = "CONFLICT_FOUND"
            else:
                status = "GAP_FOUND"

        return RuleVerifyResponse(
            pack_id=pack.pack_id,
            status=status,
            logic="QF_LRA",
            properties_checked=["GAP_DETECTION", "CONFLICT_DETECTION", "REGULATORY_INVARIANTS"],
            findings=findings,
            pack_status=pack.status,
        )
