"""Integration tests for contract persistence, API validation, and schedule endpoints."""

from decimal import Decimal
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.database import create_db_engine, init_db
from app.models.loan_contract import LoanContractRecord
from app.services.contract.repository import ContractRepository


def _synthetic_payload() -> dict[str, object]:
    fixture_path = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "synthetic"
        / "synthetic_fixed_rate_loan_001.json"
    )
    raw = json.loads(fixture_path.read_text(encoding="utf-8"))
    return raw["contract"]


def test_create_get_amortize_and_fetch_schedule_round_trip(client: TestClient) -> None:
    """Verify full API workflow and schedule reproducibility for synthetic 500k contract."""
    payload = _synthetic_payload()

    create_resp = client.post("/api/v1/contracts", json=payload)
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["contract_id"] == "SYNTH-FIXED-INR-500K-36M"
    assert created["principal_amount"] == "500000.00"
    assert created["calculation_policy"]["day_count_convention"] == "EQUAL_MONTHLY"
    assert created["calculation_policy"]["policy_version"] == "1.0.0"

    get_resp = client.get("/api/v1/contracts/SYNTH-FIXED-INR-500K-36M")
    assert get_resp.status_code == 200
    assert get_resp.json()["contract_id"] == "SYNTH-FIXED-INR-500K-36M"

    # Schedule does not exist before running amortization
    missing_sched = client.get("/api/v1/contracts/SYNTH-FIXED-INR-500K-36M/schedule")
    assert missing_sched.status_code == 404

    amort_resp_1 = client.post(
        "/api/v1/contracts/SYNTH-FIXED-INR-500K-36M/amortization"
    )
    assert amort_resp_1.status_code == 201
    sched_1 = amort_resp_1.json()
    assert sched_1["emi_amount"] == "16133.59"
    assert sched_1["total_principal"] == "500000.00"
    assert len(sched_1["items"]) == 36
    assert sched_1["items"][-1]["closing_balance"] == "0.00"

    # Reproducibility: fetching GET /schedule and re-running POST /amortization match
    get_sched = client.get("/api/v1/contracts/SYNTH-FIXED-INR-500K-36M/schedule")
    assert get_sched.status_code == 200
    assert get_sched.json()["items"] == sched_1["items"]

    amort_resp_2 = client.post(
        "/api/v1/contracts/SYNTH-FIXED-INR-500K-36M/amortization"
    )
    assert amort_resp_2.status_code == 201
    sched_2 = amort_resp_2.json()
    assert sched_2["items"] == sched_1["items"]
    assert sched_2["emi_amount"] == sched_1["emi_amount"]
    assert sched_2["total_interest"] == sched_1["total_interest"]
    assert sched_2["policy_version"] == sched_1["policy_version"]


def test_api_rejects_missing_contractual_fields_without_defaults(
    client: TestClient,
) -> None:
    """Verify missing contractual policy fields fail with HTTP 422 instead of defaulting."""
    incomplete = {
        "contract_id": "SYNTH-INCOMPLETE",
        "principal_amount": "100000.00",
        "annual_interest_rate": "0.10",
        "tenure_months": 12,
        "disbursement_date": "2026-01-01",
        "first_payment_date": "2026-02-01",
        "payment_frequency": "MONTHLY",
        # Deliberately omit currency, day_count_convention, rounding_policy, etc.
    }
    resp = client.post("/api/v1/contracts", json=incomplete)
    assert resp.status_code == 422


def test_api_rejects_duplicate_contract_and_unsupported_day_count(
    client: TestClient,
) -> None:
    """Verify 409 on duplicate contract_id and 422 when amortising ACT_365 in Phase 1."""
    payload = _synthetic_payload()
    assert client.post("/api/v1/contracts", json=payload).status_code == 201

    dup_resp = client.post("/api/v1/contracts", json=payload)
    assert dup_resp.status_code == 409
    assert dup_resp.json()["error_code"] == "CONTRACT_ALREADY_EXISTS"

    act365_payload = dict(payload)
    act365_payload["contract_id"] = "SYNTH-ACT365-001"
    act365_payload["day_count_convention"] = "ACT_365"
    assert client.post("/api/v1/contracts", json=act365_payload).status_code == 201

    amort_resp = client.post("/api/v1/contracts/SYNTH-ACT365-001/amortization")
    assert amort_resp.status_code == 422
    assert amort_resp.json()["error_code"] == "UNSUPPORTED_CONVENTION"


def test_contract_persistence_preserves_exact_decimals_in_sqlite(
    test_settings: Settings,
) -> None:
    """Verify SQLite persistence round-trips exact Decimal values without float loss."""
    from sqlalchemy.orm import Session

    db_engine = create_db_engine(test_settings)
    try:
        init_db(db_engine)
        with Session(db_engine) as session:
            from datetime import date
            from app.services.contract import ContractValidationService

            validator = ContractValidationService()
            contract = validator.build_validated_contract(
                contract_id="SYNTH-DB-EXACT",
                principal_amount=Decimal("500000.01"),
                annual_interest_rate=Decimal("0.09875000"),
                tenure_months=24,
                disbursement_date=date(2026, 1, 15),
                first_payment_date=date(2026, 2, 15),
                payment_frequency="MONTHLY",
                currency="INR",
                day_count_convention="EQUAL_MONTHLY",
                rounding_mode="ROUND_HALF_UP",
                monetary_precision=2,
                payment_allocation_order="FEES_INTEREST_PRINCIPAL",
            )
            repo = ContractRepository(session)
            repo.create(contract)

        with Session(db_engine) as verify_session:
            repo = ContractRepository(verify_session)
            loaded = repo.get_record_by_contract_id("SYNTH-DB-EXACT")
            assert isinstance(loaded, LoanContractRecord)
            assert isinstance(loaded.principal_amount, Decimal)
            assert loaded.principal_amount == Decimal("500000.01")
            assert loaded.annual_interest_rate == Decimal("0.09875000")
    finally:
        db_engine.dispose()
