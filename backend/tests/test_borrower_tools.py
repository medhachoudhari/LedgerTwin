"""Unit, API, and synthetic-generator tests for Everyday Borrower Mode & Synthetic Generator."""

import csv
import json
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.schemas.contract import ContractCreateRequest
from scripts.generate_synthetic_loans import FAULT_LIBRARY, generate_synthetic_dataset


def test_emi_breakdown_match_overcharged_and_undercharged(client: TestClient) -> None:
    # 5,00,000 at 10% p.a. for 36 months -> EMI = 16,133.59 (M1 interest = 4166.67, principal = 11966.92)
    base = {
        "principal": "500000.00",
        "annual_rate_pct": "10",
        "tenure_months": 36,
        "months_elapsed": 1,
        "amount_deducted": "16133.59",
    }
    r_match = client.post("/api/v1/borrower/emi-breakdown", json=base)
    assert r_match.status_code == 200
    d = r_match.json()
    assert d["status"] == "MATCH"
    assert Decimal(d["expected_emi"]) == Decimal("16133.59")
    assert Decimal(d["interest_component"]) == Decimal("4166.67")
    assert Decimal(d["principal_component"]) == Decimal("11966.92")
    assert Decimal(d["variance"]) == Decimal("0.00")

    r_over = client.post(
        "/api/v1/borrower/emi-breakdown",
        json={**base, "amount_deducted": "16723.59"},
    )
    assert r_over.status_code == 200
    d_over = r_over.json()
    assert d_over["status"] == "OVERCHARGED"
    assert Decimal(d_over["variance"]) == Decimal("590.00")
    assert Decimal(d_over["unexplained_variance"]) == Decimal("590.00")

    r_under = client.post(
        "/api/v1/borrower/emi-breakdown",
        json={**base, "amount_deducted": "10000.00"},
    )
    assert r_under.status_code == 200
    assert r_under.json()["status"] == "UNDERCHARGED"
    assert Decimal(r_under.json()["variance"]) == Decimal("-6133.59")

    # When expected_charges accounts for the 590.00, status is MATCH while variance still reflects extra over EMI.
    r_explained = client.post(
        "/api/v1/borrower/emi-breakdown",
        json={**base, "amount_deducted": "16723.59", "expected_charges": "590.00"},
    )
    assert r_explained.status_code == 200
    assert r_explained.json()["status"] == "MATCH"
    assert Decimal(r_explained.json()["variance"]) == Decimal("590.00")
    assert Decimal(r_explained.json()["unexplained_variance"]) == Decimal("0.00")


def test_emi_breakdown_rejects_months_elapsed_beyond_tenure(client: TestClient) -> None:
    r = client.post(
        "/api/v1/borrower/emi-breakdown",
        json={
            "principal": "100000.00",
            "annual_rate_pct": "12",
            "tenure_months": 12,
            "months_elapsed": 13,
            "amount_deducted": "8884.88",
        },
    )
    assert r.status_code == 422


def test_kfs_check_matches_rbi_worked_example(client: TestClient) -> None:
    """Verify against the RBI worked KFS example:
    Rs 20,000 principal, 24 months, 15% p.a., Rs 400 upfront fees ->
    Rs 19,600 net disbursed, Rs 970 rounded EMI, ~17.07% nominal APR.
    """
    r = client.post(
        "/api/v1/borrower/kfs-check",
        json={
            "principal": "20000.00",
            "annual_rate_pct": "15",
            "tenure_months": 24,
            "processing_fee": "400.00",
            "other_upfront_fees": "0.00",
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert Decimal(data["net_disbursed_amount"]) == Decimal("19600.00")
    assert Decimal(data["total_upfront_fees"]) == Decimal("400.00")
    assert Decimal(data["exact_emi"]) == Decimal("969.73")
    assert Decimal(data["rounded_emi"]) == Decimal("970")
    assert Decimal("17.05") <= Decimal(data["nominal_apr_pct"]) <= Decimal("17.10")
    assert Decimal(data["nominal_apr_pct"]) == Decimal("17.07")
    assert data["hidden_fee_warning"] is not None
    assert Decimal(data["total_cost_of_credit"]) == Decimal(data["total_interest"]) + Decimal("400.00")


def test_kfs_check_edge_cases(client: TestClient) -> None:
    # Zero interest + zero fees -> 0.00% APR
    r_zero = client.post(
        "/api/v1/borrower/kfs-check",
        json={
            "principal": "12000.00",
            "annual_rate_pct": "0",
            "tenure_months": 12,
            "processing_fee": "0.00",
            "other_upfront_fees": "0.00",
        },
    )
    assert r_zero.status_code == 200
    assert Decimal(r_zero.json()["nominal_apr_pct"]) == Decimal("0.00")
    assert r_zero.json()["hidden_fee_warning"] is None

    # Fees >= principal -> rejected cleanly with 422
    r_bad = client.post(
        "/api/v1/borrower/kfs-check",
        json={
            "principal": "10000.00",
            "annual_rate_pct": "12",
            "tenure_months": 12,
            "processing_fee": "10000.00",
            "other_upfront_fees": "0.00",
        },
    )
    assert r_bad.status_code == 422


def test_foreclosure_estimate_rbi_zero_fee_vs_fixed(client: TestClient) -> None:
    payload = {
        "outstanding_principal": "365000.00",
        "annual_rate_pct": "10",
        "days_since_last_emi": 10,
        "is_floating_rate_individual": True,
        "stated_foreclosure_fee_pct": "4.00",
    }
    r_float = client.post("/api/v1/borrower/foreclosure-estimate", json=payload)
    assert r_float.status_code == 200
    d_float = r_float.json()
    # 365000 * 10% * 10 / 365 = 1000.00 exact
    assert Decimal(d_float["accrued_interest"]) == Decimal("1000.00")
    assert d_float["foreclosure_fee_waived_rbi"] is True
    assert Decimal(d_float["applicable_foreclosure_fee"]) == Decimal("0.00")
    assert Decimal(d_float["potential_fee_savings"]) == Decimal("14600.00")
    assert Decimal(d_float["total_legal_payoff"]) == Decimal("366000.00")

    r_fixed = client.post(
        "/api/v1/borrower/foreclosure-estimate",
        json={**payload, "is_floating_rate_individual": False},
    )
    assert r_fixed.status_code == 200
    d_fixed = r_fixed.json()
    assert d_fixed["foreclosure_fee_waived_rbi"] is False
    assert Decimal(d_fixed["applicable_foreclosure_fee"]) == Decimal("14600.00")
    assert Decimal(d_fixed["total_legal_payoff"]) == Decimal("380600.00")


def test_borrower_endpoints_require_signin_and_allow_viewer(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        app_env="testing",
        log_level="WARNING",
        auth_enforced=True,
        database_url=f"sqlite:///{(tmp_path / 'borrower_auth.db').as_posix()}",
    )
    with TestClient(create_app(settings)) as secured:
        body = {
            "outstanding_principal": "100000.00",
            "annual_rate_pct": "10",
            "days_since_last_emi": 5,
            "is_floating_rate_individual": True,
            "stated_foreclosure_fee_pct": "2.00",
        }
        assert secured.post("/api/v1/borrower/foreclosure-estimate", json=body).status_code == 401

        # First user is admin; second user can be downgraded or registered (default analyst).
        assert (
            secured.post(
                "/api/v1/auth/register",
                json={"email": "admin@example.com", "full_name": "Admin", "password": "correct-horse-42"},
            ).status_code
            == 201
        )
        r_viewer = secured.post(
            "/api/v1/auth/register",
            json={"email": "viewer@example.com", "full_name": "Viewer", "password": "correct-horse-42"},
        )
        assert r_viewer.status_code == 201

        # Sign in as viewer (after admin updates role to viewer)
        secured.post(
            "/api/v1/auth/login",
            json={"email": "admin@example.com", "password": "correct-horse-42", "remember_me": False},
        )
        secured.patch(f"/api/v1/auth/users/{r_viewer.json()['id']}", json={"role": "viewer"})
        secured.post(
            "/api/v1/auth/login",
            json={"email": "viewer@example.com", "password": "correct-horse-42", "remember_me": False},
        )
        assert secured.post("/api/v1/borrower/foreclosure-estimate", json=body).status_code == 200


def test_synthetic_loan_and_planted_bug_generator(tmp_path: Path) -> None:
    manifest = generate_synthetic_dataset(count=24, output_dir=tmp_path, seed=2026)

    manifest_path = tmp_path / "manifest.json"
    assert manifest_path.exists()
    loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert loaded["total_loans"] == 24
    assert loaded["clean_count"] == 3
    assert loaded["faulty_count"] == 21
    assert len(loaded["loans"]) == 24

    # All 7 fault types must be represented evenly (3 each for 24 loans across 8 slots).
    for fault in FAULT_LIBRARY:
        assert loaded["fault_counts"][fault] == 3

    for entry in loaded["loans"]:
        contract_file = tmp_path / entry["contract_file"]
        statement_file = tmp_path / entry["statement_file"]
        assert contract_file.exists()
        assert statement_file.exists()

        contract_json = json.loads(contract_file.read_text(encoding="utf-8"))
        # Must match LedgerTwin's ContractCreateRequest schema exactly.
        ContractCreateRequest.model_validate(contract_json["contract"])

        with statement_file.open("r", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        assert len(rows) >= entry["tenure_months"]

        if entry["is_clean"]:
            assert entry["planted_fault"] is None
        else:
            fault = entry["planted_fault"]
            assert fault["fault_type"] in FAULT_LIBRARY
            assert Decimal(fault["expected_rupee_variance"]) > Decimal("0")
            if fault["fault_type"] == "DELAYED_FLOATING_RESET":
                assert entry["benchmark_file"] is not None
                assert (tmp_path / entry["benchmark_file"]).exists()
