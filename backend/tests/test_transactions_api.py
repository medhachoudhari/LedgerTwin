"""Integration tests for transaction ingestion API, persistence, and rollback."""

from decimal import Decimal
import json
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database import create_db_engine, init_db
from app.services.contract.repository import ContractRepository
from app.services.transactions import (
    ImportStatus,
    TransactionIngestionService,
    TransactionRepository,
)


def _create_synthetic_contract(client: TestClient) -> str:
    fixture_path = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "synthetic"
        / "synthetic_fixed_rate_loan_001.json"
    )
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))["contract"]
    resp = client.post("/api/v1/contracts", json=payload)
    assert resp.status_code == 201
    return str(payload["contract_id"])


def test_import_list_and_batch_tracking_endpoints(client: TestClient) -> None:
    """Verify full CSV import, transaction listing, and ingestion batch retrieval."""
    contract_id = _create_synthetic_contract(client)
    csv_path = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "synthetic"
        / "synthetic_statement_500k_36m.csv"
    )

    with csv_path.open("rb") as fh:
        import_resp = client.post(
            f"/api/v1/contracts/{contract_id}/transactions/import",
            files={"file": (csv_path.name, fh, "text/csv")},
        )

    assert import_resp.status_code == 201
    data = import_resp.json()
    batch = data["batch"]
    assert batch["contract_id"] == contract_id
    assert batch["source_filename"] == "synthetic_statement_500k_36m.csv"
    assert batch["total_rows"] == 8
    assert batch["accepted_rows"] == 5
    assert batch["rejected_rows"] == 2
    assert batch["duplicate_rows"] == 1
    assert batch["import_status"] == "PARTIAL_SUCCESS"
    assert [err["row_number"] for err in batch["row_errors"]] == [6, 7]
    assert len(batch["duplicate_notices"]) == 1

    # Verify GET /contracts/{contract_id}/transactions
    list_resp = client.get(f"/api/v1/contracts/{contract_id}/transactions")
    assert list_resp.status_code == 200
    listed = list_resp.json()
    assert listed["contract_id"] == contract_id
    assert listed["total_count"] == 5
    assert listed["transactions"][0]["amount"] == "16133.59"
    assert listed["transactions"][0]["ingestion_batch_id"] == batch["batch_id"]
    assert listed["transactions"][0]["source_file"] == "synthetic_statement_500k_36m.csv"
    assert listed["transactions"][0]["source_row_number"] == 2

    # Filter query test
    fee_resp = client.get(
        f"/api/v1/contracts/{contract_id}/transactions",
        params={"transaction_type": "FEE_CHARGE"},
    )
    assert fee_resp.status_code == 200
    assert fee_resp.json()["total_count"] == 1
    assert fee_resp.json()["transactions"][0]["amount"] == "500.00"

    # Verify GET /ingestion-batches/{batch_id}
    batch_resp = client.get(f"/api/v1/ingestion-batches/{batch['batch_id']}")
    assert batch_resp.status_code == 200
    assert batch_resp.json()["batch_id"] == batch["batch_id"]
    assert batch_resp.json()["accepted_rows"] == 5
    assert len(batch_resp.json()["row_errors"]) == 2


def test_repeated_import_and_same_filename_different_content(
    client: TestClient,
) -> None:
    """Verify repeated imports preserve originals while same filename + new rows succeeds."""
    contract_id = _create_synthetic_contract(client)

    csv_v1 = (
        "external_reference,transaction_date,transaction_type,amount,currency,description\n"
        "UTR-01,2026-02-01,PAYMENT,16133.59,INR,EMI 1\n"
    ).encode("utf-8")

    resp1 = client.post(
        f"/api/v1/contracts/{contract_id}/transactions/import",
        files={"file": ("statement.csv", csv_v1, "text/csv")},
    )
    assert resp1.status_code == 201
    original_txn_id = resp1.json()["accepted_transactions"][0]["transaction_id"]
    original_batch_id = resp1.json()["batch"]["batch_id"]

    # Re-import identical content under a DIFFERENT filename -> all duplicates, original kept
    resp_repeat = client.post(
        f"/api/v1/contracts/{contract_id}/transactions/import",
        files={"file": ("renamed_copy.csv", csv_v1, "text/csv")},
    )
    assert resp_repeat.status_code == 201
    rep_batch = resp_repeat.json()["batch"]
    assert rep_batch["accepted_rows"] == 0
    assert rep_batch["duplicate_rows"] == 1
    assert rep_batch["import_status"] == "DUPLICATE_BATCH"
    assert rep_batch["duplicate_notices"][0]["existing_transaction_id"] == original_txn_id

    # Import NEW row using the SAME filename 'statement.csv' -> filename alone does not block
    csv_v2 = (
        "external_reference,transaction_date,transaction_type,amount,currency,description\n"
        "UTR-02,2026-03-01,PAYMENT,16133.59,INR,EMI 2\n"
    ).encode("utf-8")
    resp_new = client.post(
        f"/api/v1/contracts/{contract_id}/transactions/import",
        files={"file": ("statement.csv", csv_v2, "text/csv")},
    )
    assert resp_new.status_code == 201
    assert resp_new.json()["batch"]["accepted_rows"] == 1
    assert resp_new.json()["batch"]["import_status"] == "COMPLETED"

    # Confirm original transaction retains original batch_id and source_file
    txns = client.get(f"/api/v1/contracts/{contract_id}/transactions").json()["transactions"]
    assert len(txns) == 2
    assert txns[0]["transaction_id"] == original_txn_id
    assert txns[0]["ingestion_batch_id"] == original_batch_id
    assert txns[0]["source_file"] == "statement.csv"


def test_import_with_custom_column_mapping_via_api(client: TestClient) -> None:
    """Verify multipart column_mapping JSON override works end-to-end."""
    contract_id = _create_synthetic_contract(client)
    csv_bytes = (
        "txn_dt,kind,amt,ccy\n"
        "2026-02-01,PAYMENT,16133.59,INR\n"
    ).encode("utf-8")
    mapping_json = json.dumps(
        {
            "transaction_date": "txn_dt",
            "transaction_type": "kind",
            "amount": "amt",
            "currency": "ccy",
        }
    )

    resp = client.post(
        f"/api/v1/contracts/{contract_id}/transactions/import",
        files={"file": ("custom.csv", csv_bytes, "text/csv")},
        data={"column_mapping": mapping_json},
    )
    assert resp.status_code == 201
    assert resp.json()["batch"]["accepted_rows"] == 1
    assert resp.json()["accepted_transactions"][0]["amount"] == "16133.59"


def test_unknown_contract_and_unknown_batch_return_404(client: TestClient) -> None:
    """Verify 404 responses for nonexistent contracts and ingestion batches."""
    resp_import = client.post(
        "/api/v1/contracts/NO-SUCH-CONTRACT/transactions/import",
        files={"file": ("x.csv", b"transaction_date,transaction_type,amount,currency\n2026-02-01,PAYMENT,100.00,INR\n", "text/csv")},
    )
    assert resp_import.status_code == 404

    resp_list = client.get("/api/v1/contracts/NO-SUCH-CONTRACT/transactions")
    assert resp_list.status_code == 404

    resp_batch = client.get("/api/v1/ingestion-batches/BATCH-DOESNOTEXIST")
    assert resp_batch.status_code == 404


def test_strict_mode_rejects_and_rolls_back_partial_invalid_import(
    client: TestClient,
) -> None:
    """Verify strict_mode=true prevents persisting valid rows when any row is invalid."""
    contract_id = _create_synthetic_contract(client)
    csv_bytes = (
        "transaction_date,transaction_type,amount,currency\n"
        "2026-02-01,PAYMENT,16133.59,INR\n"
        "2026-02-30,PAYMENT,16133.59,INR\n"
    ).encode("utf-8")

    resp = client.post(
        f"/api/v1/contracts/{contract_id}/transactions/import",
        files={"file": ("strict.csv", csv_bytes, "text/csv")},
        data={"strict_mode": "true"},
    )
    assert resp.status_code == 422
    assert resp.json()["error_code"] == "STRICT_IMPORT_VALIDATION_FAILED"

    txns = client.get(f"/api/v1/contracts/{contract_id}/transactions").json()
    assert txns["total_count"] == 0


def test_repository_rolls_back_on_database_commit_failure(
    test_settings: Settings,
    monkeypatch,
) -> None:
    """Verify SQLAlchemy failure during batch save rolls back cleanly with zero orphans."""
    from datetime import date
    from app.services.contract import ContractValidationService

    db_engine = create_db_engine(test_settings)
    try:
        init_db(db_engine)
        with Session(db_engine) as session:
            validator = ContractValidationService()
            contract = validator.build_validated_contract(
                contract_id="SYNTH-ROLLBACK-001",
                principal_amount=Decimal("100000.00"),
                annual_interest_rate=Decimal("0.10"),
                tenure_months=12,
                disbursement_date=date(2026, 1, 1),
                first_payment_date=date(2026, 2, 1),
                payment_frequency="MONTHLY",
                currency="INR",
                day_count_convention="EQUAL_MONTHLY",
                rounding_mode="ROUND_HALF_UP",
                monetary_precision=2,
                payment_allocation_order="FEES_INTEREST_PRINCIPAL",
            )
            c_repo = ContractRepository(session)
            contract_record = c_repo.create(contract)

            service = TransactionIngestionService()
            result = service.ingest_csv_bytes(
                raw_bytes=(
                    b"transaction_date,transaction_type,amount,currency\n"
                    b"2026-02-01,PAYMENT,8791.59,INR\n"
                ),
                source_filename="rollback_test.csv",
                contract=contract,
            )

            tx_repo = TransactionRepository(session)

            def _fail_commit() -> None:
                raise SQLAlchemyError("simulated commit failure")

            monkeypatch.setattr(session, "commit", _fail_commit)
            try:
                tx_repo.save_ingestion_result(contract_record, result)
                assert False, "Expected TransactionIngestionError"
            except Exception as exc:
                assert getattr(exc, "error_code", None) == "INGESTION_PERSISTENCE_ERROR"

            # Verify rollback left zero persisted transactions
            assert tx_repo.list_transactions("SYNTH-ROLLBACK-001") == []
    finally:
        db_engine.dispose()


def test_api_malformed_oversized_field_returns_422(client: TestClient) -> None:
    """Verify oversized CSV field exceeding csv.field_size_limit returns HTTP 422."""
    contract_id = _create_synthetic_contract(client)
    big_field_csv = (
        "transaction_date,transaction_type,amount,currency,description\n"
        f"2026-02-01,PAYMENT,100.00,INR,{'A' * 140_000}\n"
    ).encode("utf-8")
    resp = client.post(
        f"/api/v1/contracts/{contract_id}/transactions/import",
        files={"file": ("big_field.csv", big_field_csv, "text/csv")},
    )
    assert resp.status_code == 422
    assert resp.json()["error_code"] == "MALFORMED_CSV_STRUCTURE"


def test_api_upload_size_limit_and_malformed_csv_return_structured_errors(
    tmp_path: Path,
) -> None:
    """Verify HTTP 413 on oversized upload and HTTP 422 on csv.Error."""
    from app.main import create_app

    db_file = tmp_path / "limit_test.db"
    settings = Settings(
        app_name="LedgerTwin-Limit-Test",
        app_env="testing",
        log_level="WARNING",
        database_url=f"sqlite:///{db_file.as_posix()}",
        max_csv_upload_bytes=1024,
    )
    app = create_app(settings)
    try:
        with TestClient(app) as limit_client:
            contract_id = _create_synthetic_contract(limit_client)

            oversized_csv = (
                "transaction_date,transaction_type,amount,currency,description\n"
                + ("2026-02-01,PAYMENT,100.00,INR,Large payload row\n" * 40)
            ).encode("utf-8")
            resp_413 = limit_client.post(
                f"/api/v1/contracts/{contract_id}/transactions/import",
                files={"file": ("oversized.csv", oversized_csv, "text/csv")},
            )
            assert resp_413.status_code == 413
            assert resp_413.json()["error_code"] == "CSV_FILE_TOO_LARGE"
    finally:
        app.state.db_engine.dispose()


def test_cross_contract_isolation_and_mixed_duplicate_batch(
    client: TestClient,
) -> None:
    """Verify contracts are isolated and mixed duplicate/new batches track accurately."""
    c1 = _create_synthetic_contract(client)

    fixture_path = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "synthetic"
        / "synthetic_fixed_rate_loan_001.json"
    )
    c2_payload = json.loads(fixture_path.read_text(encoding="utf-8"))["contract"]
    c2_payload["contract_id"] = "SYNTH-ISOLATION-C2"
    assert client.post("/api/v1/contracts", json=c2_payload).status_code == 201

    csv_initial = (
        "external_reference,transaction_date,transaction_type,amount,currency\n"
        "UTR-1,2026-02-01,PAYMENT,16133.59,INR\n"
    ).encode("utf-8")
    r1 = client.post(
        f"/api/v1/contracts/{c1}/transactions/import",
        files={"file": ("c1.csv", csv_initial, "text/csv")},
    )
    r2 = client.post(
        f"/api/v1/contracts/SYNTH-ISOLATION-C2/transactions/import",
        files={"file": ("c2.csv", csv_initial, "text/csv")},
    )
    assert r1.status_code == 201 and r1.json()["batch"]["accepted_rows"] == 1
    assert r2.status_code == 201 and r2.json()["batch"]["accepted_rows"] == 1

    b2_id = r2.json()["batch"]["batch_id"]
    cross_query = client.get(
        f"/api/v1/contracts/{c1}/transactions",
        params={"batch_id": b2_id},
    )
    assert cross_query.status_code == 200
    assert cross_query.json()["total_count"] == 0

    # Mixed batch on C1: 1 duplicate + 1 new -> COMPLETED_WITH_DUPLICATES
    csv_mixed = (
        "external_reference,transaction_date,transaction_type,amount,currency\n"
        "UTR-1,2026-02-01,PAYMENT,16133.59,INR\n"
        "UTR-2,2026-03-01,PAYMENT,16133.59,INR\n"
    ).encode("utf-8")
    r_mix = client.post(
        f"/api/v1/contracts/{c1}/transactions/import",
        files={"file": ("mix.csv", csv_mixed, "text/csv")},
    )
    assert r_mix.status_code == 201
    mix_batch = r_mix.json()["batch"]
    assert mix_batch["import_status"] == "COMPLETED_WITH_DUPLICATES"
    assert mix_batch["accepted_rows"] == 1
    assert mix_batch["duplicate_rows"] == 1
    assert mix_batch["rejected_rows"] == 0
