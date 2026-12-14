"""Integration tests for Shadow Ledger persistence, versioning, isolation, and APIs."""

from decimal import Decimal
import json
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database import create_db_engine, init_db
from app.models.loan_contract import LoanContractRecord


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


def test_shadow_ledger_api_generate_get_runs_and_reproducibility(
    client: TestClient,
) -> None:
    """Verify generate, latest GET, run history, and direct run_id lookup endpoints."""
    payload = _synthetic_contract_payload()
    contract_id = str(payload["contract_id"])
    assert client.post("/api/v1/contracts", json=payload).status_code == 201

    # Before generation -> 404
    assert client.get(f"/api/v1/contracts/{contract_id}/shadow-ledger").status_code == 404

    # First generation
    gen_1 = client.post(f"/api/v1/contracts/{contract_id}/shadow-ledger/generate")
    assert gen_1.status_code == 201
    run_1 = gen_1.json()
    assert run_1["contract_id"] == contract_id
    assert run_1["total_events"] == 37
    assert run_1["emi_amount"] == "16133.59"
    assert run_1["total_expected_principal"] == "500000.00"
    assert run_1["generation_status"] == "COMPLETED"
    assert run_1["is_latest"] is True
    assert run_1["events"][-1]["closing_principal_balance"] == "0.00"

    # Latest GET matches run_1
    latest_1 = client.get(f"/api/v1/contracts/{contract_id}/shadow-ledger")
    assert latest_1.status_code == 200
    assert latest_1.json()["run_id"] == run_1["run_id"]

    # Second generation preserves run_1 without overwriting
    gen_2 = client.post(f"/api/v1/contracts/{contract_id}/shadow-ledger/generate")
    assert gen_2.status_code == 201
    run_2 = gen_2.json()
    assert run_2["run_id"] != run_1["run_id"]
    assert run_2["is_latest"] is True
    assert run_2["contract_snapshot_hash"] == run_1["contract_snapshot_hash"]
    assert [
        (e["event_date"], e["expected_amount"], e["closing_principal_balance"])
        for e in run_2["events"]
    ] == [
        (e["event_date"], e["expected_amount"], e["closing_principal_balance"])
        for e in run_1["events"]
    ]

    # Run history lists both runs; run_1 is preserved with is_latest=False
    runs_resp = client.get(f"/api/v1/contracts/{contract_id}/shadow-ledger/runs")
    assert runs_resp.status_code == 200
    runs_data = runs_resp.json()
    assert runs_data["total_runs"] == 2
    assert [r["run_id"] for r in runs_data["runs"]] == [run_2["run_id"], run_1["run_id"]]
    assert runs_data["runs"][0]["is_latest"] is True
    assert runs_data["runs"][1]["is_latest"] is False

    # Direct historical lookup returns run_1 intact with all 37 events
    hist_resp = client.get(f"/api/v1/shadow-ledger/runs/{run_1['run_id']}")
    assert hist_resp.status_code == 200
    hist_data = hist_resp.json()
    assert hist_data["run_id"] == run_1["run_id"]
    assert hist_data["is_latest"] is False
    assert len(hist_data["events"]) == 37


def test_shadow_ledger_is_independent_of_imported_transactions(
    client: TestClient,
) -> None:
    """Verify imported lender statements do NOT alter Shadow Ledger reconstruction."""
    payload = _synthetic_contract_payload("SYNTH-INDEP-001")
    assert client.post("/api/v1/contracts", json=payload).status_code == 201

    # Import synthetic statement with partial payment, reversal, and fee charge
    csv_path = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "synthetic"
        / "synthetic_statement_500k_36m.csv"
    )
    with csv_path.open("rb") as fh:
        imp = client.post(
            "/api/v1/contracts/SYNTH-INDEP-001/transactions/import",
            files={"file": (csv_path.name, fh, "text/csv")},
        )
    assert imp.status_code == 201
    assert imp.json()["batch"]["accepted_rows"] == 5

    # Generate Shadow Ledger — must match pure contractual 500k/10%/36m schedule
    sl_resp = client.post("/api/v1/contracts/SYNTH-INDEP-001/shadow-ledger/generate")
    assert sl_resp.status_code == 201
    sl = sl_resp.json()
    assert sl["total_events"] == 37
    assert sl["emi_amount"] == "16133.59"
    assert sl["total_expected_principal"] == "500000.00"
    assert sl["total_expected_fees"] == "0.00"


def test_historical_snapshot_preserved_when_contract_terms_change(
    test_settings: Settings,
) -> None:
    """Verify updating contract terms creates a distinct new run preserving old snapshot."""
    from app.main import create_app

    app = create_app(test_settings)
    try:
        with TestClient(app) as local_client:
            payload = _synthetic_contract_payload("SYNTH-VERSION-001")
            assert local_client.post("/api/v1/contracts", json=payload).status_code == 201

            r1 = local_client.post(
                "/api/v1/contracts/SYNTH-VERSION-001/shadow-ledger/generate"
            ).json()
            assert r1["emi_amount"] == "16133.59"

            # Simulate contract rate amendment (10% -> 12%) directly in DB
            with Session(app.state.db_engine) as session:
                rec = session.query(LoanContractRecord).filter_by(
                    contract_id="SYNTH-VERSION-001"
                ).one()
                rec.annual_interest_rate = Decimal("0.12")
                session.commit()

            r2 = local_client.post(
                "/api/v1/contracts/SYNTH-VERSION-001/shadow-ledger/generate"
            ).json()
            assert r2["emi_amount"] != r1["emi_amount"]
            assert r2["contract_snapshot_hash"] != r1["contract_snapshot_hash"]
            assert r2["contract_snapshot"]["annual_interest_rate"] == "0.12"

            # Old run r1 still preserves its original 10% snapshot & EMI
            old_r1 = local_client.get(
                f"/api/v1/shadow-ledger/runs/{r1['run_id']}"
            ).json()
            assert old_r1["emi_amount"] == "16133.59"
            assert old_r1["contract_snapshot_hash"] == r1["contract_snapshot_hash"]
            assert old_r1["contract_snapshot"]["annual_interest_rate"] == "0.10"
    finally:
        app.state.db_engine.dispose()


def test_shadow_ledger_contract_isolation_and_error_responses(
    client: TestClient,
) -> None:
    """Verify contract isolation, 404 responses, and 422 on unsupported conventions."""
    c1 = _synthetic_contract_payload("SYNTH-SL-C1")
    c2 = _synthetic_contract_payload("SYNTH-SL-C2")
    assert client.post("/api/v1/contracts", json=c1).status_code == 201
    assert client.post("/api/v1/contracts", json=c2).status_code == 201

    assert (
        client.post("/api/v1/contracts/SYNTH-SL-C1/shadow-ledger/generate").status_code
        == 201
    )

    # C2 has no shadow ledger runs yet
    assert client.get("/api/v1/contracts/SYNTH-SL-C2/shadow-ledger").status_code == 404
    runs_c2 = client.get("/api/v1/contracts/SYNTH-SL-C2/shadow-ledger/runs")
    assert runs_c2.status_code == 200
    assert runs_c2.json()["total_runs"] == 0

    # Unknown contract and unknown run_id -> 404
    assert (
        client.post("/api/v1/contracts/DOES-NOT-EXIST/shadow-ledger/generate").status_code
        == 404
    )
    assert client.get("/api/v1/shadow-ledger/runs/SLR-NONEXISTENT").status_code == 404

    # Unsupported day-count convention -> 422
    c_act365 = _synthetic_contract_payload("SYNTH-SL-ACT365")
    c_act365["day_count_convention"] = "ACT_365"
    assert client.post("/api/v1/contracts", json=c_act365).status_code == 201
    bad_gen = client.post("/api/v1/contracts/SYNTH-SL-ACT365/shadow-ledger/generate")
    assert bad_gen.status_code == 422
    assert bad_gen.json()["error_code"] == "UNSUPPORTED_CONVENTION"


def test_shadow_ledger_cascade_delete_on_contract_removal(
    test_settings: Settings,
) -> None:
    """Verify deleting a contract cascades cleanly to shadow_ledger_runs and events."""
    from app.main import create_app

    app = create_app(test_settings)
    try:
        with TestClient(app) as local_client:
            payload = _synthetic_contract_payload("SYNTH-CASCADE-SL")
            assert local_client.post("/api/v1/contracts", json=payload).status_code == 201
            assert (
                local_client.post(
                    "/api/v1/contracts/SYNTH-CASCADE-SL/shadow-ledger/generate"
                ).status_code
                == 201
            )

            with app.state.db_engine.begin() as conn:
                assert (
                    conn.execute(
                        text("SELECT COUNT(*) FROM shadow_ledger_events")
                    ).scalar()
                    == 37
                )
                conn.execute(
                    text("DELETE FROM loan_contracts WHERE contract_id = 'SYNTH-CASCADE-SL'")
                )
                assert (
                    conn.execute(
                        text("SELECT COUNT(*) FROM shadow_ledger_runs")
                    ).scalar()
                    == 0
                )
                assert (
                    conn.execute(
                        text("SELECT COUNT(*) FROM shadow_ledger_events")
                    ).scalar()
                    == 0
                )
    finally:
        app.state.db_engine.dispose()
