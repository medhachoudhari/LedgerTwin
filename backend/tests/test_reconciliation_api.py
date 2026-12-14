"""Comprehensive FastAPI API tests for Phase 4 Stage 5 reconciliation and audit routes."""

from decimal import Decimal
import json
from pathlib import Path

from fastapi.testclient import TestClient


def _synthetic_contract_payload(contract_id: str | None = None) -> dict[str, object]:
    fixture_path = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "synthetic"
        / "synthetic_fixed_rate_loan_001.json"
    )
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))["contract"]
    if contract_id is not None:
        payload["contract_id"] = contract_id
    return payload


def _assert_no_json_floats(obj: object) -> None:
    """Assert serialized HTTP JSON never exposes binary Python floats for financial values."""
    assert not isinstance(obj, float), f"Unexpected JSON float detected: {obj!r}"
    if isinstance(obj, dict):
        for val in obj.values():
            _assert_no_json_floats(val)
    elif isinstance(obj, list):
        for item in obj:
            _assert_no_json_floats(item)


def test_reconciliation_api_clean_round_trip_and_decimal_serialization(
    client: TestClient,
) -> None:
    """Verify full clean API workflow: contract -> shadow -> CSV -> reconcile -> GET endpoints."""
    contract_payload = _synthetic_contract_payload("SYNTH-API-CLEAN-01")
    cid = str(contract_payload["contract_id"])
    assert client.post("/api/v1/contracts", json=contract_payload).status_code == 201

    shadow_resp = client.post(f"/api/v1/contracts/{cid}/shadow-ledger/generate")
    assert shadow_resp.status_code == 201
    shadow_data = shadow_resp.json()
    emi_events = [
        ev for ev in shadow_data["events"] if ev["event_type"] == "SCHEDULED_EMI"
    ][:3]

    csv_lines = [
        "external_reference,transaction_date,transaction_type,amount,currency,description"
    ]
    for idx, ev in enumerate(emi_events, start=1):
        csv_lines.append(
            f"UTR-CLEAN-{idx},{ev['event_date']},PAYMENT,{ev['expected_amount']},INR,Clean EMI {idx}"
        )
    import_resp = client.post(
        f"/api/v1/contracts/{cid}/transactions/import",
        files={"file": ("clean_3m.csv", "\n".join(csv_lines).encode("utf-8"), "text/csv")},
    )
    assert import_resp.status_code == 201
    batch_id = import_resp.json()["batch"]["batch_id"]

    # Omit excess_payment_handling -> must default strictly to HOLD_UNALLOCATED
    rec_resp = client.post(
        f"/api/v1/contracts/{cid}/reconcile",
        json={
            "as_of_date": "2026-04-01",
            "ingestion_batch_id": batch_id,
        },
    )
    assert rec_resp.status_code == 201
    rec_data = rec_resp.json()
    _assert_no_json_floats(rec_data)

    run_id = rec_data["run_id"]
    assert rec_data["contract_id"] == cid
    assert rec_data["shadow_ledger_run_id"] == shadow_data["run_id"]
    assert rec_data["ingestion_batch_id"] == batch_id
    assert rec_data["excess_payment_handling"] == "HOLD_UNALLOCATED"
    assert rec_data["status"] == "RECONCILED_CLEAN"
    assert rec_data["exception_count"] == 0
    assert Decimal(rec_data["expected_closing_balance"]) == Decimal("463799.23")
    assert Decimal(rec_data["reconstructed_closing_balance"]) == Decimal("463799.23")
    assert Decimal(rec_data["balance_difference"]) == Decimal("0.00")
    assert isinstance(rec_data["reconstructed_closing_balance"], str)

    # GET latest reconciliation + direct run lookup
    latest_resp = client.get(f"/api/v1/contracts/{cid}/reconciliation")
    assert latest_resp.status_code == 200
    assert latest_resp.json()["run_id"] == run_id

    by_id_resp = client.get(f"/api/v1/reconciliation/runs/{run_id}")
    assert by_id_resp.status_code == 200
    assert by_id_resp.json()["run_id"] == run_id

    # GET matches with query filter
    exact_matches = client.get(
        f"/api/v1/reconciliation/runs/{run_id}/matches",
        params={"match_status": "EXACT", "confidence_level": "EXACT"},
    )
    assert exact_matches.status_code == 200
    assert exact_matches.json()["total_matches"] == 3

    # GET unmatched & exceptions (both empty on clean run)
    unmatched = client.get(f"/api/v1/reconciliation/runs/{run_id}/unmatched")
    assert unmatched.status_code == 200
    assert unmatched.json()["unmatched_expected"] == []
    assert unmatched.json()["unmatched_posted"] == []

    excs = client.get(f"/api/v1/reconciliation/runs/{run_id}/exceptions")
    assert excs.status_code == 200
    assert excs.json()["total_exceptions"] == 0

    # GET balance-timeline
    timeline = client.get(f"/api/v1/reconciliation/runs/{run_id}/balance-timeline")
    assert timeline.status_code == 200
    assert timeline.json()["total_points"] == len(rec_data["balance_points"])
    _assert_no_json_floats(timeline.json())

    # GET audit-report
    report = client.get(f"/api/v1/reconciliation/runs/{run_id}/audit-report")
    assert report.status_code == 200
    rep_json = report.json()
    _assert_no_json_floats(rep_json)
    assert rep_json["status"] == "RECONCILED_CLEAN"
    assert Decimal(rep_json["summary_balances"]["balance_difference"]) == Decimal("0.00")


def test_reconciliation_api_discrepancies_history_and_immutable_reviewer_decisions(
    client: TestClient,
) -> None:
    """Verify historical preservation, exception filtering, audit reports, and reviewer decisions."""
    contract_payload = _synthetic_contract_payload("SYNTH-API-HIST-01")
    cid = str(contract_payload["contract_id"])
    assert client.post("/api/v1/contracts", json=contract_payload).status_code == 201
    shadow_resp = client.post(f"/api/v1/contracts/{cid}/shadow-ledger/generate")
    assert shadow_resp.status_code == 201
    shadow_id = shadow_resp.json()["run_id"]

    csv_path = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "synthetic"
        / "synthetic_statement_500k_36m.csv"
    )
    with csv_path.open("rb") as fh:
        imp_resp = client.post(
            f"/api/v1/contracts/{cid}/transactions/import",
            files={"file": (csv_path.name, fh, "text/csv")},
        )
    assert imp_resp.status_code == 201
    batch_id = imp_resp.json()["batch"]["batch_id"]

    # Run 1: HOLD_UNALLOCATED
    r1_resp = client.post(
        f"/api/v1/contracts/{cid}/reconcile",
        json={
            "as_of_date": "2026-07-01",
            "shadow_ledger_run_id": shadow_id,
            "ingestion_batch_id": batch_id,
            "excess_payment_handling": "HOLD_UNALLOCATED",
        },
    )
    assert r1_resp.status_code == 201
    run_1 = r1_resp.json()
    assert run_1["status"] == "RECONCILED_WITH_EXCEPTIONS"
    assert run_1["exception_count"] > 0

    # Run 2: PRINCIPAL_CURTAILMENT (must preserve Run 1)
    r2_resp = client.post(
        f"/api/v1/contracts/{cid}/reconcile",
        json={
            "as_of_date": "2026-07-01",
            "excess_payment_handling": "PRINCIPAL_CURTAILMENT",
        },
    )
    assert r2_resp.status_code == 201
    run_2 = r2_resp.json()
    assert run_2["run_id"] != run_1["run_id"]
    assert run_2["is_latest"] is True

    # Historical list is newest-first and preserves both policies
    hist_resp = client.get(f"/api/v1/contracts/{cid}/reconciliation/runs")
    assert hist_resp.status_code == 200
    hist = hist_resp.json()
    assert hist["total_runs"] == 2
    assert [r["run_id"] for r in hist["runs"]] == [run_2["run_id"], run_1["run_id"]]
    assert hist["runs"][0]["is_latest"] is True
    assert hist["runs"][1]["is_latest"] is False
    assert hist["runs"][1]["excess_payment_handling"] == "HOLD_UNALLOCATED"

    # Exception filtering by severity and type
    high_excs = client.get(
        f"/api/v1/reconciliation/runs/{run_2['run_id']}/exceptions",
        params={"severity": "HIGH"},
    )
    assert high_excs.status_code == 200
    assert all(e["severity"] == "HIGH" for e in high_excs.json()["exceptions"])

    unmatched_resp = client.get(
        f"/api/v1/reconciliation/runs/{run_2['run_id']}/unmatched"
    )
    assert unmatched_resp.status_code == 200

    # Record 2 immutable reviewer decisions (exception-scoped + run-scoped)
    target_exc_id = run_2["exceptions"][0]["exception_id"]
    dec1_resp = client.post(
        f"/api/v1/reconciliation/runs/{run_2['run_id']}/reviewer-decisions",
        json={
            "reviewer_id": "auditor.asha",
            "decision_status": "LENDER_ADJUSTMENT_REQUESTED",
            "rationale": "Verified unexpected fee charge against sanction terms.",
            "exception_id": target_exc_id,
            "evidence_notes": {"reference": "MEMO-101"},
        },
    )
    assert dec1_resp.status_code == 201
    dec1 = dec1_resp.json()
    assert dec1["exception_id"] == target_exc_id

    dec2_resp = client.post(
        f"/api/v1/reconciliation/runs/{run_2['run_id']}/reviewer-decisions",
        json={
            "reviewer_id": "lead.vikram",
            "decision_status": "ESCALATED_FOR_AUDIT_REVIEW",
            "rationale": "Escalated balance and late-fee discrepancies for confirmation.",
        },
    )
    assert dec2_resp.status_code == 201
    dec2 = dec2_resp.json()

    decs_list = client.get(
        f"/api/v1/reconciliation/runs/{run_2['run_id']}/reviewer-decisions"
    )
    assert decs_list.status_code == 200
    assert decs_list.json()["total_decisions"] == 2
    assert [d["decision_id"] for d in decs_list.json()["decisions"]] == [
        dec1["decision_id"],
        dec2["decision_id"],
    ]

    # Audit report captures full history, policy snapshots, discrepancies, and both decisions
    report_resp = client.get(
        f"/api/v1/reconciliation/runs/{run_2['run_id']}/audit-report",
        params={"record_audit_event": "true"},
    )
    assert report_resp.status_code == 200
    report = report_resp.json()
    _assert_no_json_floats(report)
    assert len(report["calculation_history"]) == 2
    assert len(report["reviewer_decisions"]) == 2
    assert report["reconciliation_policy_snapshot"]["excess_payment_handling"] == (
        "PRINCIPAL_CURTAILMENT"
    )
    assert any(
        entry["stage"] == "REPORT_GENERATION" for entry in report["audit_trail"]
    )
    assert "do not constitute a fraud allegation" in report["methodology_notice"]


def test_reconciliation_api_validation_and_missing_resource_errors(
    client: TestClient,
) -> None:
    """Verify structured 404 and 422 responses for invalid inputs and missing resources."""
    # Missing contract -> 404
    assert (
        client.post(
            "/api/v1/contracts/NO-SUCH-CONTRACT/reconcile",
            json={"as_of_date": "2026-03-01"},
        ).status_code
        == 404
    )
    assert (
        client.get("/api/v1/contracts/NO-SUCH-CONTRACT/reconciliation").status_code
        == 404
    )
    assert (
        client.get("/api/v1/contracts/NO-SUCH-CONTRACT/reconciliation/runs").status_code
        == 404
    )

    # Missing run -> 404 across run sub-routes
    for path in (
        "/api/v1/reconciliation/runs/REC-MISSING",
        "/api/v1/reconciliation/runs/REC-MISSING/matches",
        "/api/v1/reconciliation/runs/REC-MISSING/unmatched",
        "/api/v1/reconciliation/runs/REC-MISSING/exceptions",
        "/api/v1/reconciliation/runs/REC-MISSING/balance-timeline",
        "/api/v1/reconciliation/runs/REC-MISSING/audit-report",
        "/api/v1/reconciliation/runs/REC-MISSING/reviewer-decisions",
    ):
        assert client.get(path).status_code == 404

    # Create contract WITHOUT Shadow Ledger -> 404
    contract_payload = _synthetic_contract_payload("SYNTH-API-VAL-01")
    cid = str(contract_payload["contract_id"])
    assert client.post("/api/v1/contracts", json=contract_payload).status_code == 201
    no_shadow = client.post(
        f"/api/v1/contracts/{cid}/reconcile", json={"as_of_date": "2026-03-01"}
    )
    assert no_shadow.status_code == 404

    # Generate Shadow Ledger, then test invalid inputs
    assert (
        client.post(f"/api/v1/contracts/{cid}/shadow-ledger/generate").status_code
        == 201
    )

    # as_of_date < disbursement_date -> structured 422 ReconciliationError
    early_resp = client.post(
        f"/api/v1/contracts/{cid}/reconcile",
        json={"as_of_date": "2025-12-31"},
    )
    assert early_resp.status_code == 422
    assert early_resp.json()["error_code"] == "INVALID_AS_OF_DATE"

    # Binary float tolerance -> rejected at schema layer (422)
    float_resp = client.post(
        f"/api/v1/contracts/{cid}/reconcile",
        json={"as_of_date": "2026-03-01", "amount_tolerance": 0.01},
    )
    assert float_resp.status_code == 422

    # Unknown extra field -> rejected (422)
    extra_resp = client.post(
        f"/api/v1/contracts/{cid}/reconcile",
        json={"as_of_date": "2026-03-01", "auto_writeoff": True},
    )
    assert extra_resp.status_code == 422

    # Negative grace period -> 422
    neg_grace = client.post(
        f"/api/v1/contracts/{cid}/reconcile",
        json={"as_of_date": "2026-03-01", "grace_period_days": -1},
    )
    assert neg_grace.status_code == 422

    # Blank reviewer_id on decision -> 422
    valid_rec = client.post(
        f"/api/v1/contracts/{cid}/reconcile",
        json={"as_of_date": "2026-02-10"},
    )
    assert valid_rec.status_code == 201
    run_id = valid_rec.json()["run_id"]
    bad_dec = client.post(
        f"/api/v1/reconciliation/runs/{run_id}/reviewer-decisions",
        json={
            "reviewer_id": "   ",
            "decision_status": "ACKNOWLEDGED",
            "rationale": "Check",
        },
    )
    assert bad_dec.status_code == 422


def test_reconciliation_api_enforces_strict_cross_contract_isolation(
    client: TestClient,
) -> None:
    """Verify Contract A cannot attach Contract B's shadow run, batch, or exception IDs."""
    c_a = _synthetic_contract_payload("SYNTH-ISO-A")
    c_b = _synthetic_contract_payload("SYNTH-ISO-B")
    assert client.post("/api/v1/contracts", json=c_a).status_code == 201
    assert client.post("/api/v1/contracts", json=c_b).status_code == 201

    sl_a = client.post("/api/v1/contracts/SYNTH-ISO-A/shadow-ledger/generate").json()[
        "run_id"
    ]
    sl_b = client.post("/api/v1/contracts/SYNTH-ISO-B/shadow-ledger/generate").json()[
        "run_id"
    ]

    csv_b = (
        "external_reference,transaction_date,transaction_type,amount,currency,description\n"
        "UTR-B1,2026-02-01,PAYMENT,16133.59,INR,B EMI\n"
    ).encode("utf-8")
    batch_b = client.post(
        "/api/v1/contracts/SYNTH-ISO-B/transactions/import",
        files={"file": ("b.csv", csv_b, "text/csv")},
    ).json()["batch"]["batch_id"]

    # Contract A using Contract B's shadow_ledger_run_id -> 422 CROSS_CONTRACT_MISMATCH
    bad_shadow = client.post(
        "/api/v1/contracts/SYNTH-ISO-A/reconcile",
        json={"as_of_date": "2026-02-10", "shadow_ledger_run_id": sl_b},
    )
    assert bad_shadow.status_code == 422
    assert bad_shadow.json()["error_code"] == "CROSS_CONTRACT_MISMATCH"

    # Contract A using Contract B's ingestion_batch_id -> 422 CROSS_CONTRACT_MISMATCH
    bad_batch = client.post(
        "/api/v1/contracts/SYNTH-ISO-A/reconcile",
        json={
            "as_of_date": "2026-02-10",
            "shadow_ledger_run_id": sl_a,
            "ingestion_batch_id": batch_b,
        },
    )
    assert bad_batch.status_code == 422
    assert bad_batch.json()["error_code"] == "CROSS_CONTRACT_MISMATCH"

    # Run Contract A and Contract B separately
    run_a = client.post(
        "/api/v1/contracts/SYNTH-ISO-A/reconcile",
        json={"as_of_date": "2026-02-10"},
    ).json()
    run_b = client.post(
        "/api/v1/contracts/SYNTH-ISO-B/reconcile",
        json={"as_of_date": "2026-03-10"},
    ).json()

    # Cross-contract reviewer decision attaching Run B's exception ID onto Run A -> 404
    exc_b = run_b["exceptions"][0]["exception_id"]
    cross_dec = client.post(
        f"/api/v1/reconciliation/runs/{run_a['run_id']}/reviewer-decisions",
        json={
            "reviewer_id": "auditor.cross",
            "decision_status": "ACKNOWLEDGED",
            "rationale": "Cross-run check",
            "exception_id": exc_b,
        },
    )
    assert cross_dec.status_code == 404

    # Historical run listing for A contains ONLY A
    runs_a = client.get("/api/v1/contracts/SYNTH-ISO-A/reconciliation/runs").json()
    assert runs_a["total_runs"] == 1
    assert runs_a["runs"][0]["run_id"] == run_a["run_id"]
