"""Tests for DPDP statement anonymization, Alembic/Postgres readiness, hash-chained audit logs,
normalized event idempotency, and MCA Rule 11(g) Evidence Pack ZIP exports.
"""

import csv
from datetime import date
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import zipfile

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import ReconciliationError
from app.database.schema import schema_drift
from app.database.session import create_db_engine, normalize_database_url
from app.models.audit_edit import AuditEditLogRecord
from app.services.audit.edit_log import AuditEditLogService, GENESIS_HASH
from app.services.audit.evidence_pack import DRAFT_REFUND_STATUS
from app.services.audit.normalized_events import NormalizedEventService
from scripts.anonymize_statement import anonymize_csv_file, hash_pii_value


def test_dpdp_statement_anonymizer_hashes_pii_and_preserves_math(tmp_path: Path) -> None:
    raw_csv = tmp_path / "raw_statement.csv"
    out_csv = tmp_path / "anon_statement.csv"
    summary_json = tmp_path / "anon_summary.json"

    raw_pii = {
        "borrower_name": "Aarav Sharma",
        "pan": "ABCDE1234F",
        "phone": "9876543210",
        "email": "aarav.sharma@example.com",
        "address": "42 MG Road Bengaluru",
        "account_number": "ACC9988776655",
        "customer_id": "CIF778899",
    }

    with raw_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "external_reference",
                "transaction_date",
                "value_date",
                "transaction_type",
                "amount",
                "currency",
                "borrower_name",
                "pan",
                "phone",
                "email",
                "address",
                "account_number",
                "customer_id",
                "description",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "external_reference": "UTR-001",
                "transaction_date": "2026-02-01",
                "value_date": "2026-02-01",
                "transaction_type": "PAYMENT",
                "amount": "16133.59",
                "currency": "INR",
                **raw_pii,
                "description": (
                    "EMI paid by aarav.sharma@example.com phone 9876543210 PAN ABCDE1234F "
                    "A/C ACC9988776655 amount 16133.59 on 2026-02-01"
                ),
            }
        )

    summary = anonymize_csv_file(
        raw_csv,
        salt="dpdp-test-salt",
        output_path=out_csv,
        summary_path=summary_json,
    )

    assert summary["total_rows"] == 1
    assert set(summary["hashed_columns"]) == set(raw_pii.keys())
    assert summary["raw_pii_logged"] is False
    assert summary["description_mask_counts"]["email"] == 1
    assert summary["description_mask_counts"]["pan"] == 1
    assert summary["description_mask_counts"]["phone"] == 1
    assert summary["description_mask_counts"]["account_or_cif"] == 1

    out_text = out_csv.read_text(encoding="utf-8")
    sum_text = summary_json.read_text(encoding="utf-8")

    # Zero raw PII anywhere in output CSV or summary JSON.
    for val in raw_pii.values():
        assert val not in out_text
        assert val not in sum_text

    with out_csv.open("r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    row = rows[0]

    # Numeric amounts, dates, and reference columns remain untouched.
    assert row["amount"] == "16133.59"
    assert row["transaction_date"] == "2026-02-01"
    assert row["transaction_type"] == "PAYMENT"
    assert row["external_reference"] == "UTR-001"
    assert "16133.59" in row["description"]
    assert "2026-02-01" in row["description"]

    # Deterministic salted SHA-256 hashing.
    assert row["pan"] == hash_pii_value("ABCDE1234F", "dpdp-test-salt")
    assert row["pan"] != hash_pii_value("ABCDE1234F", "other-salt")


def test_normalize_database_url_and_alembic_upgrade_head(tmp_path: Path) -> None:
    assert normalize_database_url("postgres://u:p@host:5432/db") == "postgresql+psycopg://u:p@host:5432/db"
    assert normalize_database_url("postgresql://u:p@host:5432/db") == "postgresql+psycopg://u:p@host:5432/db"
    assert normalize_database_url("sqlite:///./ledgertwin.db") == "sqlite:///./ledgertwin.db"

    db_path = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    eng = create_db_engine(Settings(_env_file=None, app_env="testing", database_url=db_url))
    try:
        assert schema_drift(eng) == []
        insp = inspect(eng)
        assert "audit_edit_logs" in insp.get_table_names()
        assert "normalized_events" in insp.get_table_names()
        indexes = {idx["name"]: idx for idx in insp.get_indexes("normalized_events")}
        assert "ix_normalized_events_idempotency" in indexes
        assert indexes["ix_normalized_events_idempotency"]["unique"] in (1, True)
        assert indexes["ix_normalized_events_idempotency"]["column_names"] == [
            "portfolio_id",
            "correlation_id",
            "reference_type",
            "reference_id",
        ]
    finally:
        eng.dispose()


def test_audit_edit_log_hash_chain_and_tamper_detection(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'audit_chain.db').as_posix()}"
    eng = create_db_engine(Settings(_env_file=None, app_env="testing", database_url=db_url))
    from app.database.init_db import init_db

    init_db(eng)
    try:
        with Session(eng) as db:
            svc = AuditEditLogService(db)
            e1 = svc.append_event(
                actor_id="analyst@example.com",
                action="CREATE",
                entity_type="loan_contract",
                entity_id="LN-CHAIN-1",
                after_data={"principal": "500000.00"},
            )
            e2 = svc.append_event(
                actor_id="auditor@example.com",
                action="REVIEWER_DECISION",
                entity_type="reconciliation_run",
                entity_id="LN-CHAIN-1",
                before_data={"status": "OPEN"},
                after_data={"status": "CONFIRMED_DISCREPANCY"},
            )
            assert e1.prev_hash == GENESIS_HASH
            assert e2.prev_hash == e1.entry_hash

            res = svc.verify_chain()
            assert res.valid is True
            assert res.total_entries == 2
            assert res.broken_at_entry_id is None

            # ORM update/delete must be rejected (append-only).
            e1.actor_id = "tamper@example.com"
            with pytest.raises(ReconciliationError) as exc_info:
                db.commit()
            assert exc_info.value.error_code == "AUDIT_LOG_APPEND_ONLY"
            db.rollback()

            # Simulate direct out-of-band SQL tampering.
            db.execute(
                text("UPDATE audit_edit_logs SET after_json = :bad WHERE entry_id = :eid"),
                {"bad": '{"principal": "999999.00"}', "eid": e1.entry_id},
            )
            db.commit()

            tampered = svc.verify_chain()
            assert tampered.valid is False
            assert tampered.broken_at_entry_id == e1.entry_id
    finally:
        eng.dispose()


def test_normalized_event_idempotency_prevents_duplicate_retries(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'idempotent.db').as_posix()}"
    eng = create_db_engine(Settings(_env_file=None, app_env="testing", database_url=db_url))
    from app.database.init_db import init_db

    init_db(eng)
    try:
        with Session(eng) as db:
            svc = NormalizedEventService(db)
            rec1, created1 = svc.ingest_idempotent(
                portfolio_id="PORT-A",
                correlation_id="CORR-100",
                reference_type="CSV_ROW",
                reference_id="ROW-1",
                event_type="PAYMENT",
                event_date=date(2026, 2, 1),
                amount=Decimal("16133.59"),
                payload={"utr": "UTR-001"},
            )
            rec2, created2 = svc.ingest_idempotent(
                portfolio_id="PORT-A",
                correlation_id="CORR-100",
                reference_type="CSV_ROW",
                reference_id="ROW-1",
                event_type="PAYMENT",
                event_date=date(2026, 2, 1),
                amount=Decimal("16133.59"),
                payload={"utr": "UTR-001"},
            )
            assert created1 is True
            assert created2 is False
            assert rec2.id == rec1.id
            assert rec2.event_uid == rec1.event_uid
    finally:
        eng.dispose()


def test_evidence_pack_zip_integrity_and_draft_refund_csv(client: TestClient) -> None:
    contract_payload = {
        "contract_id": "MCA-EVD-001",
        "principal_amount": "500000.00",
        "annual_interest_rate": "0.10",
        "tenure_months": 12,
        "disbursement_date": "2026-01-01",
        "first_payment_date": "2026-02-01",
        "payment_frequency": "MONTHLY",
        "currency": "INR",
        "day_count_convention": "EQUAL_MONTHLY",
        "rounding_policy": {"rounding_mode": "ROUND_HALF_UP", "monetary_precision": 2},
        "payment_allocation_order": "FEES_INTEREST_PRINCIPAL",
        "applicable_fees": [],
    }
    assert client.post("/api/v1/contracts", json=contract_payload).status_code == 201
    assert client.post("/api/v1/contracts/MCA-EVD-001/shadow-ledger/generate").status_code == 201

    # Month 1 EMI for 500k @ 10% / 12m = 43957.94; also include an uncontracted ₹590.00 fee overcharge.
    csv_body = (
        "external_reference,transaction_date,value_date,transaction_type,amount,currency,description\n"
        "UTR-E1,2026-02-01,2026-02-01,PAYMENT,43957.94,INR,Instalment 1 EMI\n"
        "FEE-OVER-1,2026-02-05,2026-02-05,FEE_CHARGE,590.00,INR,Uncontracted inspection fee\n"
    ).encode("utf-8")
    imp = client.post(
        "/api/v1/contracts/MCA-EVD-001/transactions/import",
        files={"file": ("stmt.csv", io.BytesIO(csv_body), "text/csv")},
    )
    assert imp.status_code == 201

    recon = client.post(
        "/api/v1/contracts/MCA-EVD-001/reconcile",
        json={"as_of_date": "2026-02-10"},
    )
    assert recon.status_code == 201
    run_id = recon.json()["run_id"]

    dec = client.post(
        f"/api/v1/reconciliation/runs/{run_id}/reviewer-decisions",
        json={
            "reviewer_id": "auditor@example.com",
            "decision_status": "LENDER_ADJUSTMENT_REQUESTED",
            "rationale": "Confirmed unexpected fee charge.",
        },
    )
    assert dec.status_code == 201

    pack_res = client.post("/api/v1/reports/MCA-EVD-001/evidence-pack")
    assert pack_res.status_code == 200
    assert pack_res.headers["content-type"] == "application/zip"

    with zipfile.ZipFile(io.BytesIO(pack_res.content), "r") as zf:
        names = set(zf.namelist())
        assert names == {
            "manifest.json",
            "audit_edit_log.json",
            "reconciliation_report.json",
            "draft_refund_schedule.csv",
        }
        manifest = json.loads(zf.read("manifest.json"))
        audit_bytes = zf.read("audit_edit_log.json")
        report_bytes = zf.read("reconciliation_report.json")
        refund_bytes = zf.read("draft_refund_schedule.csv")

    assert manifest["loan_id"] == "MCA-EVD-001"
    assert manifest["reconciliation_run_id"] == run_id
    assert manifest["audit_edit_log_verified"] is True
    assert manifest["file_hashes"]["audit_edit_log.json"] == hashlib.sha256(audit_bytes).hexdigest()
    assert manifest["file_hashes"]["reconciliation_report.json"] == hashlib.sha256(report_bytes).hexdigest()
    assert manifest["file_hashes"]["draft_refund_schedule.csv"] == hashlib.sha256(refund_bytes).hexdigest()

    audit_doc = json.loads(audit_bytes)
    assert audit_doc["verification"]["valid"] is True
    actions = [e["action"] for e in audit_doc["entries"]]
    assert actions == ["CREATE", "REVIEWER_DECISION", "EVIDENCE_PACK_EXPORT"]

    report_doc = json.loads(report_bytes)
    assert report_doc["fixed_rate_reconciliation"]["reconciliation_run_id"] == run_id
    assert len(report_doc["fixed_rate_reconciliation"]["discrepancies"]) >= 1

    refund_rows = list(csv.DictReader(io.StringIO(refund_bytes.decode("utf-8"))))
    assert len(refund_rows) == 1
    assert refund_rows[0]["exception_type"] == "UNEXPECTED_CHARGE"
    assert Decimal(refund_rows[0]["overcharge_refund_amount"]) == Decimal("590.00")
    assert refund_rows[0]["status"] == DRAFT_REFUND_STATUS
