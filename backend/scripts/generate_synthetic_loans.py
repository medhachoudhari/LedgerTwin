"""Synthetic Loan & Planted-Bug Generator for LedgerTwin.

Generates realistic fixed-rate and benchmark-linked loan contract JSON files,
matching lender statement CSVs with deterministic planted defects from a
7-fault taxonomy, and a ground-truth ``manifest.json`` recording each planted
fault and exact ``Decimal`` rupee variance.

Zero binary ``float`` arithmetic is used anywhere in monetary calculations.

Usage:
    python backend/scripts/generate_synthetic_loans.py --count 100 --output-dir data/synthetic_suite
    python backend/scripts/generate_synthetic_loans.py --count 1000 --output-dir data/synthetic_1k
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from pathlib import Path
from typing import Any

# Allow running directly as ``python backend/scripts/generate_synthetic_loans.py``.
_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.services.amortization.service import AmortizationService, add_months_preserving_anchor
from app.services.contract.domain import ContractFee, FeeType, LoanContract, PaymentFrequency, RoundingPolicy
from app.utils.decimal_math import quantize_money

FAULT_LIBRARY: tuple[str, ...] = (
    "WRONG_START_DATE",
    "FULL_MONTH_FOR_PARTIAL_MONTH",
    "IGNORED_ADVANCE_INSTALMENT",
    "DELAYED_FLOATING_RESET",
    "PENAL_CHARGE_CAPITALISATION",
    "UNEXPECTED_OR_MISAPPLIED_FEE",
    "WRONG_PAYMENT_ALLOCATION_ORDER",
)

FAULT_METADATA: dict[str, dict[str, Any]] = {
    "WRONG_START_DATE": {
        "label": "Wrong start date (sanction vs disbursement)",
        "expected_detection_types": ["INTEREST_CALCULATION_DIFFERENCE"],
    },
    "FULL_MONTH_FOR_PARTIAL_MONTH": {
        "label": "Full-month interest charged for partial month",
        "expected_detection_types": ["INTEREST_CALCULATION_DIFFERENCE"],
    },
    "IGNORED_ADVANCE_INSTALMENT": {
        "label": "Ignored advance instalment / curtailment",
        "expected_detection_types": ["INTEREST_CALCULATION_DIFFERENCE", "OUTSTANDING_BALANCE_MISMATCH"],
    },
    "DELAYED_FLOATING_RESET": {
        "label": "Delayed floating-rate benchmark reset",
        "expected_detection_types": ["DELAYED_TRANSMISSION", "INTEREST_CALCULATION_DIFFERENCE"],
    },
    "PENAL_CHARGE_CAPITALISATION": {
        "label": "Penal charge improperly capitalised into principal",
        "expected_detection_types": ["UNEXPECTED_CHARGE", "INTEREST_CALCULATION_DIFFERENCE"],
    },
    "UNEXPECTED_OR_MISAPPLIED_FEE": {
        "label": "Unexpected or misapplied fee charge",
        "expected_detection_types": ["UNEXPECTED_CHARGE"],
    },
    "WRONG_PAYMENT_ALLOCATION_ORDER": {
        "label": "Wrong payment allocation waterfall order",
        "expected_detection_types": ["INTEREST_CALCULATION_DIFFERENCE", "OUTSTANDING_BALANCE_MISMATCH"],
    },
}

_PRINCIPALS = (
    Decimal("150000.00"),
    Decimal("300000.00"),
    Decimal("500000.00"),
    Decimal("850000.00"),
    Decimal("1500000.00"),
    Decimal("2500000.00"),
)
_RATES = (
    Decimal("0.0850"),
    Decimal("0.0950"),
    Decimal("0.1000"),
    Decimal("0.1125"),
    Decimal("0.1250"),
    Decimal("0.1400"),
)
_TENURES = (12, 24, 36, 48, 60)
_CSV_HEADERS = (
    "external_reference",
    "transaction_date",
    "value_date",
    "transaction_type",
    "amount",
    "currency",
    "description",
)


def _q(val: Decimal) -> Decimal:
    return quantize_money(val, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)


def _daily_interest(principal: Decimal, annual_rate: Decimal, days: int) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 34
        ctx.rounding = ROUND_HALF_EVEN
        raw = principal * annual_rate * Decimal(days) / Decimal("365")
    return _q(raw)


def _monthly_interest(principal: Decimal, annual_rate: Decimal) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 34
        ctx.rounding = ROUND_HALF_EVEN
        raw = principal * (annual_rate / Decimal("12"))
    return _q(raw)


def _contract_to_json_dict(contract: LoanContract, *, metadata: dict[str, Any]) -> dict[str, Any]:
    return {
        "metadata": {
            "dataset_type": "SYNTHETIC_PLANTED_BENCHMARK",
            "is_real_bank_record": False,
            **metadata,
        },
        "contract": {
            "contract_id": contract.contract_id,
            "principal_amount": str(contract.principal_amount),
            "annual_interest_rate": str(contract.annual_interest_rate),
            "tenure_months": contract.tenure_months,
            "disbursement_date": contract.disbursement_date.isoformat(),
            "first_payment_date": contract.first_payment_date.isoformat(),
            "payment_frequency": contract.payment_frequency.value,
            "currency": contract.currency,
            "day_count_convention": contract.day_count_convention.value,
            "rounding_policy": {
                "rounding_mode": contract.rounding_policy.rounding_mode.value,
                "monetary_precision": contract.rounding_policy.monetary_precision,
            },
            "payment_allocation_order": contract.payment_allocation_order.value,
            "applicable_fees": [
                {
                    "fee_code": f.fee_code,
                    "fee_type": f.fee_type.value,
                    "amount": str(f.amount),
                    "currency": f.currency,
                    "description": f.description,
                }
                for f in contract.applicable_fees
            ],
        },
    }


def _build_rows_and_fault(
    *,
    contract: LoanContract,
    fault_type: str | None,
    rng: random.Random,
    amort: AmortizationService,
) -> tuple[list[dict[str, str]], dict[str, Any] | None, list[dict[str, str]] | None]:
    schedule = amort.build_expected_schedule(contract)
    rows: list[dict[str, str]] = []
    benchmark_rows: list[dict[str, str]] | None = None

    # Record contractual fees cleanly up front (if any).
    for idx, fee in enumerate(contract.applicable_fees, start=1):
        rows.append(
            {
                "external_reference": f"{contract.contract_id}-FEE-{idx:02d}",
                "transaction_date": contract.disbursement_date.isoformat(),
                "value_date": contract.disbursement_date.isoformat(),
                "transaction_type": "FEE_CHARGE",
                "amount": str(fee.amount),
                "currency": contract.currency,
                "description": f"SYNTHETIC - Contractual fee {fee.fee_code}",
            }
        )

    # Clean baseline rows: exact EMI payments across all scheduled instalments.
    for item in schedule.items:
        rows.append(
            {
                "external_reference": f"{contract.contract_id}-EMI-{item.instalment_number:03d}",
                "transaction_date": item.due_date.isoformat(),
                "value_date": item.due_date.isoformat(),
                "transaction_type": "PAYMENT",
                "amount": str(item.scheduled_payment),
                "currency": contract.currency,
                "description": f"SYNTHETIC - Scheduled EMI {item.instalment_number}",
            }
        )

    if fault_type is None:
        return rows, None, None

    meta = FAULT_METADATA[fault_type]

    if fault_type == "WRONG_START_DATE":
        # Interest billed from sanction date (e.g. 12-25 days before disbursement).
        pre_disbursement_days = rng.randint(10, 25)
        variance = _daily_interest(contract.principal_amount, contract.annual_interest_rate, pre_disbursement_days)
        rows.insert(
            0,
            {
                "external_reference": f"{contract.contract_id}-ERR-STARTDATE",
                "transaction_date": contract.disbursement_date.isoformat(),
                "value_date": (contract.disbursement_date - timedelta(days=pre_disbursement_days)).isoformat(),
                "transaction_type": "INTEREST_CHARGE",
                "amount": str(variance),
                "currency": contract.currency,
                "description": (
                    f"PLANTED FAULT: Pre-disbursement interest for {pre_disbursement_days} days from sanction date"
                ),
            },
        )
        fault_info = {
            "fault_type": fault_type,
            "fault_label": meta["label"],
            "description": (
                f"Charged {pre_disbursement_days} days of pre-disbursement interest from sanction date "
                f"before funds were disbursed on {contract.disbursement_date.isoformat()}."
            ),
            "affected_instalment": 1,
            "expected_rupee_variance": str(variance),
            "expected_detection_types": meta["expected_detection_types"],
        }
        return rows, fault_info, None

    if fault_type == "FULL_MONTH_FOR_PARTIAL_MONTH":
        # Suppose broken first period was only 14 days, yet lender billed a full month's interest.
        actual_days = rng.randint(10, 18)
        full_month_int = _monthly_interest(contract.principal_amount, contract.annual_interest_rate)
        pro_rata_int = _daily_interest(contract.principal_amount, contract.annual_interest_rate, actual_days)
        variance = _q(full_month_int - pro_rata_int)
        rows.append(
            {
                "external_reference": f"{contract.contract_id}-ERR-FULLMONTH",
                "transaction_date": contract.first_payment_date.isoformat(),
                "value_date": contract.first_payment_date.isoformat(),
                "transaction_type": "INTEREST_CHARGE",
                "amount": str(variance),
                "currency": contract.currency,
                "description": (
                    f"PLANTED FAULT: Billed full-month interest (₹{full_month_int}) instead of {actual_days}-day broken period (₹{pro_rata_int})"
                ),
            }
        )
        fault_info = {
            "fault_type": fault_type,
            "fault_label": meta["label"],
            "description": (
                f"Full month interest (₹{full_month_int}) charged instead of {actual_days}-day pro-rata interest (₹{pro_rata_int})."
            ),
            "affected_instalment": 1,
            "expected_rupee_variance": str(variance),
            "expected_detection_types": meta["expected_detection_types"],
        }
        return rows, fault_info, None

    if fault_type == "IGNORED_ADVANCE_INSTALMENT":
        # Borrower pays an advance principal curtailment at month 2 equal to 1 EMI,
        # yet the lender charges subsequent interest on the unreduced balance for 3 months.
        target_idx = min(3, contract.tenure_months)
        curtailment = schedule.emi_amount
        curtailment_date = add_months_preserving_anchor(contract.first_payment_date, target_idx - 2)
        rows.append(
            {
                "external_reference": f"{contract.contract_id}-ADV-CURTAIL",
                "transaction_date": curtailment_date.isoformat(),
                "value_date": curtailment_date.isoformat(),
                "transaction_type": "PAYMENT",
                "amount": str(curtailment),
                "currency": contract.currency,
                "description": "SYNTHETIC - Advance principal curtailment payment",
            }
        )
        # Overcharged interest for ignoring the curtailment across 3 subsequent months.
        months_affected = min(3, max(1, contract.tenure_months - target_idx + 1))
        monthly_overcharge = _monthly_interest(curtailment, contract.annual_interest_rate)
        variance = _q(monthly_overcharge * Decimal(months_affected))
        charge_date = add_months_preserving_anchor(contract.first_payment_date, target_idx - 1)
        rows.append(
            {
                "external_reference": f"{contract.contract_id}-ERR-ADVIGN",
                "transaction_date": charge_date.isoformat(),
                "value_date": charge_date.isoformat(),
                "transaction_type": "INTEREST_CHARGE",
                "amount": str(variance),
                "currency": contract.currency,
                "description": (
                    f"PLANTED FAULT: Ignored advance curtailment of ₹{curtailment} for {months_affected} months"
                ),
            }
        )
        fault_info = {
            "fault_type": fault_type,
            "fault_label": meta["label"],
            "description": (
                f"Ignored advance payment of ₹{curtailment} made on {curtailment_date.isoformat()}, "
                f"overcharging ₹{variance} interest over {months_affected} months."
            ),
            "affected_instalment": target_idx,
            "expected_rupee_variance": str(variance),
            "expected_detection_types": meta["expected_detection_types"],
        }
        return rows, fault_info, None

    if fault_type == "DELAYED_FLOATING_RESET":
        # Repo rate dropped by 50 bps (0.0050) at month 4, lender delayed reset by 2 months.
        reset_idx = min(4, max(2, contract.tenure_months - 3))
        rate_cut = Decimal("0.0050")
        delay_months = 2
        item = schedule.items[reset_idx - 1]
        variance = _q(_monthly_interest(item.opening_balance, rate_cut) * Decimal(delay_months))
        reset_date = item.due_date
        delayed_date = add_months_preserving_anchor(reset_date, delay_months)
        rows.append(
            {
                "external_reference": f"{contract.contract_id}-ERR-RESETDELAY",
                "transaction_date": delayed_date.isoformat(),
                "value_date": delayed_date.isoformat(),
                "transaction_type": "INTEREST_CHARGE",
                "amount": str(variance),
                "currency": contract.currency,
                "description": (
                    f"PLANTED FAULT: Benchmark -0.50% reset effective {reset_date.isoformat()} delayed by {delay_months} months"
                ),
            }
        )
        benchmark_rows = [
            {
                "benchmark_name": "RBI_REPO",
                "effective_date": contract.disbursement_date.isoformat(),
                "rate": str(_q(contract.annual_interest_rate * Decimal("100"))),
                "source_reference": "SYNTHETIC_RBI_SERIES",
            },
            {
                "benchmark_name": "RBI_REPO",
                "effective_date": reset_date.isoformat(),
                "rate": str(_q((contract.annual_interest_rate - rate_cut) * Decimal("100"))),
                "source_reference": "SYNTHETIC_RBI_SERIES",
            },
        ]
        fault_info = {
            "fault_type": fault_type,
            "fault_label": meta["label"],
            "description": (
                f"50 bps benchmark rate reduction on {reset_date.isoformat()} was passed on {delay_months} months late, "
                f"overcharging ₹{variance} on balance ₹{item.opening_balance}."
            ),
            "affected_instalment": reset_idx,
            "expected_rupee_variance": str(variance),
            "expected_detection_types": meta["expected_detection_types"],
        }
        return rows, fault_info, benchmark_rows

    if fault_type == "PENAL_CHARGE_CAPITALISATION":
        # A bounce/penal fee of ₹590 is capitalised into principal and compounded for 6 months.
        target_idx = min(3, contract.tenure_months)
        penal_fee = Decimal("590.00")
        cap_months = min(6, max(1, contract.tenure_months - target_idx + 1))
        compounded_extra = _q(_monthly_interest(penal_fee, contract.annual_interest_rate) * Decimal(cap_months))
        variance = _q(penal_fee + compounded_extra)
        fee_date = schedule.items[target_idx - 1].due_date
        rows.append(
            {
                "external_reference": f"{contract.contract_id}-ERR-PENALCAP",
                "transaction_date": fee_date.isoformat(),
                "value_date": fee_date.isoformat(),
                "transaction_type": "FEE_CHARGE",
                "amount": str(penal_fee),
                "currency": contract.currency,
                "description": "PLANTED FAULT: Uncontracted penal charge capitalised into principal",
            }
        )
        rows.append(
            {
                "external_reference": f"{contract.contract_id}-ERR-PENALINT",
                "transaction_date": add_months_preserving_anchor(fee_date, cap_months - 1).isoformat(),
                "value_date": add_months_preserving_anchor(fee_date, cap_months - 1).isoformat(),
                "transaction_type": "INTEREST_CHARGE",
                "amount": str(compounded_extra),
                "currency": contract.currency,
                "description": f"PLANTED FAULT: Interest compounded on capitalised penal fee for {cap_months} months",
            }
        )
        fault_info = {
            "fault_type": fault_type,
            "fault_label": meta["label"],
            "description": (
                f"Penal charge of ₹{penal_fee} was capitalised into principal on {fee_date.isoformat()}, "
                f"accruing ₹{compounded_extra} extra interest over {cap_months} months (total ₹{variance})."
            ),
            "affected_instalment": target_idx,
            "expected_rupee_variance": str(variance),
            "expected_detection_types": meta["expected_detection_types"],
        }
        return rows, fault_info, None

    if fault_type == "UNEXPECTED_OR_MISAPPLIED_FEE":
        target_idx = min(4, contract.tenure_months)
        unexpected_fee = Decimal(str(rng.choice((354, 590, 885, 1180)))) + Decimal(".00")
        fee_date = schedule.items[target_idx - 1].due_date
        rows.append(
            {
                "external_reference": f"{contract.contract_id}-ERR-FEE",
                "transaction_date": fee_date.isoformat(),
                "value_date": fee_date.isoformat(),
                "transaction_type": "FEE_CHARGE",
                "amount": str(unexpected_fee),
                "currency": contract.currency,
                "description": "PLANTED FAULT: Unexpected administrative / inspection fee not in contract",
            }
        )
        fault_info = {
            "fault_type": fault_type,
            "fault_label": meta["label"],
            "description": f"Charged uncontracted fee of ₹{unexpected_fee} on {fee_date.isoformat()}.",
            "affected_instalment": target_idx,
            "expected_rupee_variance": str(unexpected_fee),
            "expected_detection_types": meta["expected_detection_types"],
        }
        return rows, fault_info, None

    # WRONG_PAYMENT_ALLOCATION_ORDER
    # Lender clears principal before overdue fee/interest, causing artificial interest shortfall/excess.
    target_idx = min(5, contract.tenure_months)
    item = schedule.items[target_idx - 1]
    misallocated_fee = Decimal("500.00")
    cascading_interest = _q(_monthly_interest(misallocated_fee, contract.annual_interest_rate) * Decimal("3"))
    rows.append(
        {
            "external_reference": f"{contract.contract_id}-ERR-ALLOC",
            "transaction_date": item.due_date.isoformat(),
            "value_date": item.due_date.isoformat(),
            "transaction_type": "INTEREST_CHARGE",
            "amount": str(cascading_interest),
            "currency": contract.currency,
            "description": (
                "PLANTED FAULT: Wrong payment allocation waterfall (applied principal-first instead of contract order)"
            ),
        }
    )
    fault_info = {
        "fault_type": fault_type,
        "fault_label": meta["label"],
        "description": (
            f"Applied payment out of contractual allocation order ({contract.payment_allocation_order.value}), "
            f"creating ₹{cascading_interest} excess interest variance."
        ),
        "affected_instalment": target_idx,
        "expected_rupee_variance": str(cascading_interest),
        "expected_detection_types": meta["expected_detection_types"],
    }
    return rows, fault_info, None


def generate_synthetic_dataset(
    *,
    count: int = 100,
    output_dir: Path,
    seed: int = 2026,
) -> dict[str, Any]:
    """Generate ``count`` synthetic loan contracts, CSV statements, and ``manifest.json``."""
    if count < 1:
        raise ValueError("count must be at least 1.")

    rng = random.Random(seed)
    amort = AmortizationService()

    contracts_dir = output_dir / "contracts"
    statements_dir = output_dir / "statements"
    benchmarks_dir = output_dir / "benchmarks"
    contracts_dir.mkdir(parents=True, exist_ok=True)
    statements_dir.mkdir(parents=True, exist_ok=True)
    benchmarks_dir.mkdir(parents=True, exist_ok=True)

    # Rotate across clean (1 slot) + all 7 fault types (7 slots) for balanced coverage.
    fault_slots: tuple[str | None, ...] = (None, *FAULT_LIBRARY)
    fault_counts: dict[str, int] = {f: 0 for f in FAULT_LIBRARY}
    clean_count = 0
    manifest_loans: list[dict[str, Any]] = []

    for idx in range(1, count + 1):
        loan_id = f"SYNTH-GEN-{idx:04d}"
        principal = rng.choice(_PRINCIPALS)
        rate = rng.choice(_RATES)
        tenure = rng.choice(_TENURES)
        disb_month = rng.randint(1, 6)
        disb_day = rng.choice((1, 5, 10, 15))
        disb_date = date(2025, disb_month, disb_day)
        first_payment = add_months_preserving_anchor(disb_date, 1)

        has_origination_fee = idx % 3 == 0
        fees = (
            ContractFee(
                fee_code="PROC-01",
                fee_type=FeeType.PROCESSING_FEE,
                amount=_q(principal * Decimal("0.01")),
                currency="INR",
                description="1% contractual processing fee",
            ),
        ) if has_origination_fee else ()

        contract = LoanContract(
            contract_id=loan_id,
            principal_amount=principal,
            annual_interest_rate=rate,
            tenure_months=tenure,
            disbursement_date=disb_date,
            first_payment_date=first_payment,
            payment_frequency=PaymentFrequency.MONTHLY,
            currency="INR",
            day_count_convention=DayCountConvention.EQUAL_MONTHLY,
            rounding_policy=RoundingPolicy(
                rounding_mode=RoundingMode.ROUND_HALF_UP,
                monetary_precision=2,
            ),
            payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
            applicable_fees=fees,
        )

        fault_type = fault_slots[(idx - 1) % len(fault_slots)]
        stmt_rows, fault_info, benchmark_rows = _build_rows_and_fault(
            contract=contract,
            fault_type=fault_type,
            rng=rng,
            amort=amort,
        )

        if fault_info is None:
            clean_count += 1
        else:
            fault_counts[fault_info["fault_type"]] += 1

        contract_rel = f"contracts/{loan_id}.json"
        statement_rel = f"statements/{loan_id}.csv"
        benchmark_rel: str | None = None

        contract_payload = _contract_to_json_dict(
            contract,
            metadata={
                "loan_index": idx,
                "is_clean": fault_info is None,
                "planted_fault_type": fault_info["fault_type"] if fault_info else None,
            },
        )
        (output_dir / contract_rel).write_text(json.dumps(contract_payload, indent=2), encoding="utf-8")

        with (output_dir / statement_rel).open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(_CSV_HEADERS))
            writer.writeheader()
            writer.writerows(stmt_rows)

        if benchmark_rows is not None:
            benchmark_rel = f"benchmarks/{loan_id}_benchmarks.csv"
            with (output_dir / benchmark_rel).open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=["benchmark_name", "effective_date", "rate", "source_reference"])
                writer.writeheader()
                writer.writerows(benchmark_rows)

        manifest_loans.append(
            {
                "loan_id": loan_id,
                "loan_index": idx,
                "principal_amount": str(principal),
                "annual_interest_rate": str(rate),
                "tenure_months": tenure,
                "is_clean": fault_info is None,
                "contract_file": contract_rel,
                "statement_file": statement_rel,
                "benchmark_file": benchmark_rel,
                "planted_fault": fault_info,
            }
        )

    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "seed": seed,
        "total_loans": count,
        "clean_count": clean_count,
        "faulty_count": count - clean_count,
        "fault_library": list(FAULT_LIBRARY),
        "fault_counts": fault_counts,
        "loans": manifest_loans,
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic LedgerTwin loans with planted defects.")
    parser.add_argument("--count", type=int, default=100, help="Number of synthetic loans to generate (default: 100).")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/synthetic_generated"),
        help="Destination directory for contracts, statements, and manifest.json.",
    )
    parser.add_argument("--seed", type=int, default=2026, help="PRNG seed for reproducible generation.")
    args = parser.parse_args()

    manifest = generate_synthetic_dataset(count=args.count, output_dir=args.output_dir, seed=args.seed)
    print(
        f"Generated {manifest['total_loans']} synthetic loans "
        f"({manifest['clean_count']} clean, {manifest['faulty_count']} with planted defects) -> {args.output_dir}"
    )


if __name__ == "__main__":
    main()
