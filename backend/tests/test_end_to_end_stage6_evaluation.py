"""End-to-end Stage 6 API evaluation across realistic synthetic loan reconciliation scenarios."""

from decimal import Decimal
import json
from pathlib import Path

from fastapi.testclient import TestClient


def _base_contract_payload(
    contract_id: str,
    *,
    tenure_months: int = 36,
    fees: list[dict[str, object]] | None = None,
    grace_period_days: int = 0,
    amount_tolerance: str = "0.01",
    date_tolerance_days: int = 0,
) -> dict[str, object]:
    fixture_path = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "synthetic"
        / "synthetic_fixed_rate_loan_001.json"
    )
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))["contract"]
    payload["contract_id"] = contract_id
    payload["tenure_months"] = tenure_months
    payload["applicable_fees"] = fees or []
    payload["calculation_policy_overrides"] = {
        "grace_period_days": grace_period_days,
        "amount_tolerance": amount_tolerance,
        "date_tolerance_days": date_tolerance_days,
    }
    return payload


def _import_csv(client: TestClient, contract_id: str, filename: str, csv_text: str) -> dict:
    resp = client.post(
        f"/api/v1/contracts/{contract_id}/transactions/import",
        files={"file": (filename, csv_text.encode("utf-8"), "text/csv")},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["batch"]


def _assert_no_floats(obj: object) -> None:
    assert not isinstance(obj, float), f"Unexpected JSON float detected: {obj!r}"
    if isinstance(obj, dict):
        for val in obj.values():
            _assert_no_floats(val)
    elif isinstance(obj, list):
        for item in obj:
            _assert_no_floats(item)


def test_e2e_stage6_full_36_month_clean_loan_payoff_through_all_apis(
    client: TestClient,
) -> None:
    """E2E Benchmark 1: Full 36-month exact schedule extinguishes to 0.00 with zero exceptions."""
    cid = "E2E-CLEAN-36M"
    assert client.post("/api/v1/contracts", json=_base_contract_payload(cid)).status_code == 201

    shadow = client.post(f"/api/v1/contracts/{cid}/shadow-ledger/generate").json()
    emi_events = [ev for ev in shadow["events"] if ev["event_type"] == "SCHEDULED_EMI"]
    assert len(emi_events) == 36

    lines = ["external_reference,transaction_date,transaction_type,amount,currency,description"]
    for idx, ev in enumerate(emi_events, start=1):
        lines.append(
            f"UTR-36M-{idx:02d},{ev['event_date']},PAYMENT,{ev['expected_amount']},INR,EMI {idx}"
        )
    batch = _import_csv(client, cid, "clean_36m.csv", "\n".join(lines))
    assert batch["accepted_rows"] == 36

    rec = client.post(
        f"/api/v1/contracts/{cid}/reconcile",
        json={"as_of_date": "2029-01-01", "ingestion_batch_id": batch["batch_id"]},
    ).json()
    _assert_no_floats(rec)
    assert rec["status"] == "RECONCILED_CLEAN"
    assert rec["matched_count"] == 36
    assert rec["exception_count"] == 0
    assert Decimal(rec["expected_closing_balance"]) == Decimal("0.00")
    assert Decimal(rec["reconstructed_closing_balance"]) == Decimal("0.00")
    assert Decimal(rec["balance_difference"]) == Decimal("0.00")

    report = client.get(
        f"/api/v1/reconciliation/runs/{rec['run_id']}/audit-report"
    ).json()
    _assert_no_floats(report)
    assert report["counts"]["matched_count"] == 36
    assert report["discrepancies"] == []


def test_e2e_stage6_synthetic_statement_500k_36m_ground_truth_and_audit_trail(
    client: TestClient,
) -> None:
    """E2E Benchmark 2: Official synthetic CSV verifies partial+reversal+fee+missing+history+decisions."""
    root = Path(__file__).resolve().parents[2]
    contract_json = json.loads(
        (root / "data" / "synthetic" / "synthetic_fixed_rate_loan_001.json").read_text(
            encoding="utf-8"
        )
    )["contract"]
    cid = str(contract_json["contract_id"])
    assert client.post("/api/v1/contracts", json=contract_json).status_code == 201
    shadow = client.post(f"/api/v1/contracts/{cid}/shadow-ledger/generate").json()

    csv_path = root / "data" / "synthetic" / "synthetic_statement_500k_36m.csv"
    with csv_path.open("rb") as fh:
        imp = client.post(
            f"/api/v1/contracts/{cid}/transactions/import",
            files={"file": (csv_path.name, fh, "text/csv")},
        )
    assert imp.status_code == 201
    batch = imp.json()["batch"]
    assert batch["accepted_rows"] == 5
    assert batch["rejected_rows"] == 2
    assert batch["duplicate_rows"] == 1

    rec = client.post(
        f"/api/v1/contracts/{cid}/reconcile",
        json={"as_of_date": "2026-07-01", "ingestion_batch_id": batch["batch_id"]},
    ).json()
    _assert_no_floats(rec)
    run_id = rec["run_id"]

    # Partial payment of 10,000 on Apr 1 was reversed on May 2 -> net principal returns to Inst 2 close (475966.43)
    assert rec["status"] == "RECONCILED_WITH_EXCEPTIONS"
    assert Decimal(rec["reconstructed_closing_balance"]) == Decimal("475966.43")
    assert any(m["match_status"] == "REVERSED" for m in rec["matches"])

    exc_types = {e["exception_type"] for e in rec["exceptions"]}
    assert {
        "MISSING_PAYMENT",
        "UNEXPECTED_CHARGE",
        "INTEREST_CALCULATION_DIFFERENCE",
        "OUTSTANDING_BALANCE_MISMATCH",
    }.issubset(exc_types)

    # Confirm reviewer decision workflow preserves audit log and history
    fee_exc = next(
        e for e in rec["exceptions"] if e["exception_type"] == "UNEXPECTED_CHARGE"
    )
    dec = client.post(
        f"/api/v1/reconciliation/runs/{run_id}/reviewer-decisions",
        json={
            "reviewer_id": "e2e.auditor",
            "decision_status": "LENDER_ADJUSTMENT_REQUESTED",
            "rationale": "Confirmed INR 500.00 administrative fee lacks contractual basis.",
            "exception_id": fee_exc["exception_id"],
        },
    )
    assert dec.status_code == 201

    report = client.get(
        f"/api/v1/reconciliation/runs/{run_id}/audit-report",
        params={"record_audit_event": "true"},
    ).json()
    _assert_no_floats(report)
    assert report["shadow_ledger_summary"]["shadow_ledger_run_id"] == shadow["run_id"]
    assert len(report["reviewer_decisions"]) == 1
    assert any(log["stage"] == "REVIEWER_DECISION" for log in report["audit_trail"])


def test_e2e_stage6_late_payment_authorized_vs_unexpected_late_fee(
    client: TestClient,
) -> None:
    """E2E Benchmark 3: Late crossing due date triggers +99.73 interest delta and authorizes contractual LATE_FEE."""
    fees = [
        {
            "fee_code": "LATE-FEE-500",
            "fee_type": "LATE_PAYMENT_FEE",
            "amount": "500.00",
            "currency": "INR",
            "description": "Contractual late fee",
        }
    ]
    # Contract A: Late crossing Mar 1 + contractual LATE_FEE -> LATE_FEE authorized (MATCHED_FEE)
    cid_late = "E2E-LATE-01"
    assert (
        client.post(
            "/api/v1/contracts", json=_base_contract_payload(cid_late, fees=fees)
        ).status_code
        == 201
    )
    assert (
        client.post(f"/api/v1/contracts/{cid_late}/shadow-ledger/generate").status_code
        == 201
    )
    csv_late = (
        "external_reference,transaction_date,transaction_type,amount,currency,description\n"
        "UTR-LATE-PAY,2026-03-05,PAYMENT,16133.59,INR,Late EMI 1 after Mar 1\n"
        "UTR-LATE-FEE,2026-03-06,LATE_FEE,500.00,INR,Authorized late fee\n"
    )
    _import_csv(client, cid_late, "late_scenario.csv", csv_late)
    rec_late = client.post(
        f"/api/v1/contracts/{cid_late}/reconcile",
        json={"as_of_date": "2026-03-10"},
    ).json()
    assert any(m["match_status"] == "MATCHED_FEE" for m in rec_late["matches"])
    assert not any(
        e["exception_type"] == "UNEXPECTED_CHARGE" for e in rec_late["exceptions"]
    )
    assert any(e["exception_type"] == "LATE_PAYMENT" for e in rec_late["exceptions"])
    assert any(
        e["exception_type"] == "INTEREST_CALCULATION_DIFFERENCE"
        and Decimal(e["difference_amount"]) == Decimal("99.73")
        for e in rec_late["exceptions"]
    )
    assert Decimal(rec_late["reconstructed_closing_balance"]) == Decimal("492199.75")

    # Contract B: On-time payments + spurious LATE_FEE -> UNEXPECTED_CHARGE
    cid_spurious = "E2E-SPURIOUS-LFEE"
    assert (
        client.post(
            "/api/v1/contracts", json=_base_contract_payload(cid_spurious, fees=fees)
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/contracts/{cid_spurious}/shadow-ledger/generate"
        ).status_code
        == 201
    )
    csv_spurious = (
        "external_reference,transaction_date,transaction_type,amount,currency,description\n"
        "UTR-ONTIME,2026-02-01,PAYMENT,16133.59,INR,On-time EMI 1\n"
        "UTR-BAD-LF,2026-02-02,LATE_FEE,500.00,INR,Erroneous late fee without delay\n"
    )
    _import_csv(client, cid_spurious, "spurious_fee.csv", csv_spurious)
    rec_sp = client.post(
        f"/api/v1/contracts/{cid_spurious}/reconcile",
        json={"as_of_date": "2026-02-05"},
    ).json()
    assert any(
        e["exception_type"] == "UNEXPECTED_CHARGE" for e in rec_sp["exceptions"]
    )


def test_e2e_stage6_duplicate_payments_and_refund_settlement_modes(
    client: TestClient,
) -> None:
    """E2E Benchmark 4: Distinct-UTR duplicate payment held unapplied, matched refund clears pool, over-refund flags UNMATCHED_REFUND."""
    cid = "E2E-DUP-REFUND"
    assert client.post("/api/v1/contracts", json=_base_contract_payload(cid)).status_code == 201
    assert client.post(f"/api/v1/contracts/{cid}/shadow-ledger/generate").status_code == 201

    # Batch 1: Two distinct UTR payments for same Feb 1 EMI
    csv_dup = (
        "external_reference,transaction_date,transaction_type,amount,currency,description\n"
        "UTR-DUP-1,2026-02-01,PAYMENT,16133.59,INR,Primary EMI 1\n"
        "UTR-DUP-2,2026-02-01,PAYMENT,16133.59,INR,Double debit EMI 1\n"
    )
    b1 = _import_csv(client, cid, "dup_only.csv", csv_dup)
    assert b1["accepted_rows"] == 2  # Distinct external_reference -> distinct fingerprints

    rec_dup = client.post(
        f"/api/v1/contracts/{cid}/reconcile",
        json={"as_of_date": "2026-02-05", "ingestion_batch_id": b1["batch_id"]},
    ).json()
    assert Decimal(rec_dup["reconstructed_closing_balance"]) == Decimal("488033.08")
    assert Decimal(rec_dup["balance_points"][-1]["unapplied_credit"]) == Decimal("16133.59")
    assert any(e["exception_type"] == "DUPLICATE_PAYMENT" for e in rec_dup["exceptions"])

    # Batch 2: Matching refund of 16133.59 + stray unmatched refund of 500.00
    csv_ref = (
        "external_reference,transaction_date,transaction_type,amount,currency,description\n"
        "UTR-DUP-2,2026-02-03,REFUND,16133.59,INR,Refund of duplicate payment\n"
        "UTR-STR-REF,2026-02-04,REFUND,500.00,INR,Unexplained extra refund\n"
    )
    _import_csv(client, cid, "refunds.csv", csv_ref)
    rec_after = client.post(
        f"/api/v1/contracts/{cid}/reconcile",
        json={"as_of_date": "2026-02-05"},
    ).json()
    assert Decimal(rec_after["reconstructed_closing_balance"]) == Decimal("488033.08")
    assert Decimal(rec_after["balance_points"][-1]["unapplied_credit"]) == Decimal("0.00")
    assert Decimal(rec_after["balance_points"][-1]["unreconciled_refund_debit"]) == Decimal("500.00")
    assert any(e["exception_type"] == "UNMATCHED_REFUND" for e in rec_after["exceptions"])

    # Historical run 1 remains untouched
    runs = client.get(f"/api/v1/contracts/{cid}/reconciliation/runs").json()
    assert runs["total_runs"] == 2
    assert runs["runs"][1]["run_id"] == rec_dup["run_id"]
    assert runs["runs"][1]["is_latest"] is False


def test_e2e_stage6_excess_payment_three_modes_and_tolerance_isolation(
    client: TestClient,
) -> None:
    """E2E Benchmark 5 & 6: 3 excess handling modes preserved historically + 0.01 rounding boundary & cross-contract isolation."""
    cid = "E2E-EXCESS-MODES"
    assert client.post("/api/v1/contracts", json=_base_contract_payload(cid)).status_code == 201
    assert client.post(f"/api/v1/contracts/{cid}/shadow-ledger/generate").status_code == 201

    _import_csv(
        client,
        cid,
        "excess_35k.csv",
        (
            "external_reference,transaction_date,transaction_type,amount,currency,description\n"
            "UTR-EXC-35K,2026-02-01,PAYMENT,35000.00,INR,Lump payment 35k\n"
        ),
    )

    # Mode 1: HOLD_UNALLOCATED (default) as of Mar 1 -> 488033.08 prin + 18866.41 unapplied
    r_hold = client.post(
        f"/api/v1/contracts/{cid}/reconcile",
        json={"as_of_date": "2026-03-01"},
    ).json()
    assert r_hold["excess_payment_handling"] == "HOLD_UNALLOCATED"
    assert Decimal(r_hold["reconstructed_closing_balance"]) == Decimal("488033.08")
    assert Decimal(r_hold["balance_points"][-1]["unapplied_credit"]) == Decimal("18866.41")

    # Mode 2: PRINCIPAL_CURTAILMENT as of Mar 1 -> Feb 1 curtailed to 469166.67, Mar 1 int = 3909.72 (-157.22)
    r_curt = client.post(
        f"/api/v1/contracts/{cid}/reconcile",
        json={
            "as_of_date": "2026-03-01",
            "excess_payment_handling": "PRINCIPAL_CURTAILMENT",
        },
    ).json()
    assert Decimal(r_curt["reconstructed_closing_balance"]) == Decimal("469166.67")
    assert any(
        e["exception_type"] == "INTEREST_CALCULATION_DIFFERENCE"
        and e["severity"] == "INFO"
        and Decimal(e["difference_amount"]) == Decimal("-157.22")
        for e in r_curt["exceptions"]
    )

    # Mode 3: ADVANCE_INSTALMENT_RESERVE as of Apr 1 -> Mar 1 covered (475966.43), Apr 1 draws 2732.82 leaving 1233.57 int due
    r_adv = client.post(
        f"/api/v1/contracts/{cid}/reconcile",
        json={
            "as_of_date": "2026-04-01",
            "excess_payment_handling": "ADVANCE_INSTALMENT_RESERVE",
        },
    ).json()
    assert Decimal(r_adv["reconstructed_closing_balance"]) == Decimal("475966.43")
    assert Decimal(r_adv["balance_points"][-1]["advance_instalment_reserve"]) == Decimal("0.00")
    assert Decimal(r_adv["balance_points"][-1]["interest_due"]) == Decimal("1233.57")

    # Tolerance boundary contract (separate isolated contract): 0.01 passes vs 0.02 flags
    cid_tol = "E2E-TOL-01"
    assert client.post("/api/v1/contracts", json=_base_contract_payload(cid_tol)).status_code == 201
    assert client.post(f"/api/v1/contracts/{cid_tol}/shadow-ledger/generate").status_code == 201
    _import_csv(
        client,
        cid_tol,
        "tol_boundary.csv",
        (
            "external_reference,transaction_date,transaction_type,amount,currency,description\n"
            "UTR-TOL-OK,2026-02-01,PAYMENT,16133.58,INR,Within 0.01 rounding tolerance\n"
            "UTR-TOL-BAD,2026-03-01,PAYMENT,16133.57,INR,Exceeds 0.01 tolerance by 0.02\n"
        ),
    )
    r_tol = client.post(
        f"/api/v1/contracts/{cid_tol}/reconcile",
        json={"as_of_date": "2026-03-01"},
    ).json()
    assert r_tol["status"] == "RECONCILED_WITH_EXCEPTIONS"
    tol_by_type = {e["exception_type"]: e for e in r_tol["exceptions"]}
    assert set(tol_by_type.keys()) == {
        "PARTIAL_PAYMENT",
        "OUTSTANDING_BALANCE_MISMATCH",
    }
    assert Decimal(tol_by_type["PARTIAL_PAYMENT"]["difference_amount"]) == Decimal(
        "-0.02"
    )
    assert Decimal(
        tol_by_type["OUTSTANDING_BALANCE_MISMATCH"]["difference_amount"]
    ) == Decimal("0.03")

    # Cross-contract isolation: E2E-EXCESS-MODES retains only its 3 runs
    runs_excess = client.get(f"/api/v1/contracts/{cid}/reconciliation/runs").json()
    assert runs_excess["total_runs"] == 3
    assert all(r["contract_id"] == cid for r in runs_excess["runs"])
