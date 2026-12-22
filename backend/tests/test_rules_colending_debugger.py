"""Tests for Catala Rules Workbench, ActuVerify Z3, Quad-Twin Co-Lending, and Causal Fault Debugger."""

from datetime import date
from decimal import Decimal
import io
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect

from app.core.config import Settings
from app.core.exceptions import ConfigurationError
from app.database.schema import schema_drift
from app.database.session import create_db_engine
from app.services.rules import z3_verifier


def test_catala_rule_workbench_lifecycle_and_human_signoff(client: TestClient) -> None:
    # 1. Create rule pack -> DRAFT
    r_pack = client.post(
        "/api/v1/rules/packs",
        json={"name": "Retail Floating Rules", "contract_id": "LN-RULE-1", "version": "1.0.0"},
    )
    assert r_pack.status_code == 201
    pack = r_pack.json()
    pack_id = pack["pack_id"]
    assert pack["status"] == "DRAFT"

    # Cannot approve empty pack or directly from DRAFT.
    assert (
        client.post(
            f"/api/v1/rules/packs/{pack_id}/approve",
            json={"reviewer_id": "reviewer@example.com"},
        ).status_code
        == 422
    )

    # 2. Add an AI-suggested clause -> defaults to REVIEW_REQUIRED & transitions pack.
    r_clause = client.post(
        f"/api/v1/rules/packs/{pack_id}/clauses",
        json={
            "source_file": "sanction_letter.pdf",
            "page": 2,
            "clause_text": "Interest shall accrue at Repo + 2.50% rounded half-up to 2 decimal places.",
            "effective_date": "2026-01-01",
            "end_date": "2026-12-31",
            "priority": 100,
            "rounding_mode": "ROUND_HALF_UP",
            "day_count_convention": "ACT_365",
            "rule_ast": {"rate_pct": "9.00", "penal_base": "OVERDUE_AMOUNT"},
            "is_ai_suggested": True,
        },
    )
    assert r_clause.status_code == 201
    p2 = r_clause.json()
    assert p2["status"] == "REVIEW_REQUIRED"
    assert len(p2["clauses"]) == 1
    assert p2["clauses"][0]["status"] == "REVIEW_REQUIRED"
    assert len(p2["clauses"][0]["clause_sha256"]) == 64

    # 3. Verify with Z3 ActuVerify -> VERIFIED
    r_ver = client.post(f"/api/v1/rules/packs/{pack_id}/verify")
    assert r_ver.status_code == 200
    assert r_ver.json()["status"] == "VERIFIED"
    assert r_ver.json()["logic"] == "QF_LRA"

    # 4. Reject non-human reviewer_id ("system")
    r_bad_rev = client.post(
        f"/api/v1/rules/packs/{pack_id}/approve",
        json={"reviewer_id": "system"},
    )
    assert r_bad_rev.status_code == 422

    # 5. Human reviewer approval -> APPROVED, immutable afterward
    r_app = client.post(
        f"/api/v1/rules/packs/{pack_id}/approve",
        json={"reviewer_id": "medha.auditor@example.com", "notes": "Checked against KFS p.2"},
    )
    assert r_app.status_code == 200
    approved = r_app.json()
    assert approved["status"] == "APPROVED"
    assert approved["approved_by"] == "medha.auditor@example.com"
    assert approved["clauses"][0]["status"] == "APPROVED"

    # Mutating an approved pack is rejected.
    r_mut = client.post(
        f"/api/v1/rules/packs/{pack_id}/clauses",
        json={
            "source_file": "addendum.pdf",
            "page": 1,
            "clause_text": "Extra clause",
            "effective_date": "2026-01-01",
        },
    )
    assert r_mut.status_code == 422


def test_actuverify_z3_detects_gaps_conflicts_and_invariant_violations(client: TestClient) -> None:
    # A. Gap Detection (∅): DPD 0..30 and 61..365 leave DPD 31..60 uncovered.
    gap_pack = client.post("/api/v1/rules/packs", json={"name": "Gap Pack"}).json()["pack_id"]
    for lo, hi in ((0, 30), (61, 365)):
        assert (
            client.post(
                f"/api/v1/rules/packs/{gap_pack}/clauses",
                json={
                    "source_file": "doc.pdf",
                    "page": 1,
                    "clause_text": f"DPD {lo}-{hi}",
                    "effective_date": "2026-01-01",
                    "end_date": "2026-12-31",
                    "exception_condition": {"dpd_min": lo, "dpd_max": hi},
                },
            ).status_code
            == 201
        )
    res_gap = client.post(f"/api/v1/rules/packs/{gap_pack}/verify").json()
    assert res_gap["status"] == "GAP_FOUND"
    assert any(f["code"] == "GAP_FOUND" for f in res_gap["findings"])
    gap_dpd = Decimal(res_gap["findings"][0]["counterexample"]["dpd"])
    assert Decimal("30") < gap_dpd < Decimal("61")
    # Approval blocked while verification failed.
    assert (
        client.post(
            f"/api/v1/rules/packs/{gap_pack}/approve",
            json={"reviewer_id": "auditor@example.com"},
        ).status_code
        == 422
    )

    # B. Conflict Detection (⊛): Same priority, overlapping range, contradictory rate/rounding.
    conf_pack = client.post("/api/v1/rules/packs", json={"name": "Conflict Pack"}).json()["pack_id"]
    assert (
        client.post(
            f"/api/v1/rules/packs/{conf_pack}/clauses",
            json={
                "source_file": "doc.pdf",
                "page": 1,
                "clause_text": "Clause A: 10% ROUND_HALF_UP",
                "effective_date": "2026-01-01",
                "end_date": "2026-12-31",
                "priority": 100,
                "rounding_mode": "ROUND_HALF_UP",
                "rule_ast": {"rate_pct": "10.00"},
            },
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/rules/packs/{conf_pack}/clauses",
            json={
                "source_file": "doc.pdf",
                "page": 2,
                "clause_text": "Clause B: 12% ROUND_DOWN",
                "effective_date": "2026-06-01",
                "end_date": "2026-12-31",
                "priority": 100,
                "rounding_mode": "ROUND_DOWN",
                "rule_ast": {"rate_pct": "12.00"},
            },
        ).status_code
        == 201
    )
    res_conf = client.post(f"/api/v1/rules/packs/{conf_pack}/verify").json()
    assert res_conf["status"] == "CONFLICT_FOUND"
    assert any(f["code"] == "CONFLICT_FOUND" for f in res_conf["findings"])

    # C. Regulatory Invariants: Penal charge on TOTAL_PRINCIPAL & unflagged negative amortization.
    inv_pack = client.post("/api/v1/rules/packs", json={"name": "Invariant Pack"}).json()["pack_id"]
    assert (
        client.post(
            f"/api/v1/rules/packs/{inv_pack}/clauses",
            json={
                "source_file": "doc.pdf",
                "page": 3,
                "clause_text": "Penal charge 2% on entire principal; negative amortization allowed.",
                "effective_date": "2026-01-01",
                "end_date": "2026-12-31",
                "rule_ast": {
                    "penal_base": "TOTAL_PRINCIPAL",
                    "allow_negative_amortization": True,
                    "explicit_negative_amortization_flag": False,
                },
            },
        ).status_code
        == 201
    )
    res_inv = client.post(f"/api/v1/rules/packs/{inv_pack}/verify").json()
    assert res_inv["status"] == "INVARIANT_VIOLATION"
    assert len(res_inv["findings"]) == 2


def test_actuverify_graceful_fallback_when_z3_missing(monkeypatch) -> None:
    def _fail():
        raise ConfigurationError(
            "z3-solver is not installed",
            error_code="Z3_SOLVER_UNAVAILABLE",
        )

    monkeypatch.setattr(z3_verifier, "_import_z3", _fail)
    with pytest.raises(ConfigurationError) as exc:
        z3_verifier._import_z3()
    assert exc.value.error_code == "Z3_SOLVER_UNAVAILABLE"


def test_quad_twin_colending_worked_example_and_compliance_flags(client: TestClient) -> None:
    """Verify exact research worked example:
    Rs 10,00,000, 80:20 (Bank 10.00%, NBFC 16.00%) ->
    11.20% blended rate, Rs 9,333.33 M1 borrower interest vs Bank Rs 6,666.67 (71.43%)
    and NBFC Rs 2,666.67 (28.57%), sum Rs 9,333.34 (+0.01 rounding delta),
    contrasted against naive 80:20 misallocation (7466.66 / 1866.67).
    """
    r = client.post(
        "/api/v1/colending/reconcile",
        json={
            "loan_id": "CLM-WORKED-01",
            "principal_amount": "1000000.00",
            "tenure_months": 12,
            "bank_share_pct": "80",
            "nbfc_share_pct": "20",
            "bank_rate_pct": "10.00",
            "nbfc_rate_pct": "16.00",
            "servicing_fee_pct": "1.00",
            "funding_lag_days": 10,
            "sma_npa_sync_lag_business_days": 1,
        },
    )
    assert r.status_code == 200
    d = r.json()

    b_twin = d["borrower_contractual_twin"]
    n_twin = d["originator_nbfc_twin"]
    k_twin = d["partner_bank_twin"]
    i_twin = d["ind_as_109_summary_twin"]

    assert Decimal(b_twin["blended_annual_rate_pct"]) == Decimal("11.20")
    assert Decimal(b_twin["month_1_interest"]) == Decimal("9333.33")

    assert Decimal(k_twin["month_1_interest"]) == Decimal("6666.67")
    assert Decimal(k_twin["effective_interest_share_pct"]) == Decimal("71.43")
    assert k_twin["funding_window_15d_compliant"] is True
    assert k_twin["next_working_day_sma_npa_compliant"] is True

    assert Decimal(n_twin["month_1_interest"]) == Decimal("2666.67")
    assert Decimal(n_twin["effective_interest_share_pct"]) == Decimal("28.57")
    assert n_twin["retention_minimum_10pct_compliant"] is True

    assert Decimal(i_twin["month_1_borrower_interest"]) == Decimal("9333.33")
    assert Decimal(i_twin["month_1_bank_plus_nbfc_interest"]) == Decimal("9333.34")
    assert Decimal(i_twin["month_1_rounding_delta"]) == Decimal("0.01")

    naive = i_twin["naive_split_comparison"]
    assert Decimal(naive["naive_bank_interest"]) == Decimal("7466.66")
    assert Decimal(naive["naive_nbfc_interest"]) == Decimal("1866.67")
    assert Decimal(naive["nbfc_understatement_if_naive"]) == Decimal("800.00")

    # Enforce >= 10% NBFC retention floor.
    r_bad_ret = client.post(
        "/api/v1/colending/reconcile",
        json={
            "loan_id": "CLM-BAD-RET",
            "principal_amount": "1000000.00",
            "tenure_months": 12,
            "bank_share_pct": "95",
            "nbfc_share_pct": "5",
            "bank_rate_pct": "10.00",
            "nbfc_rate_pct": "16.00",
        },
    )
    assert r_bad_ret.status_code == 422

    # Late funding (>15 days) and late SMA sync (>1 business day) flagged.
    r_lag = client.post(
        "/api/v1/colending/reconcile",
        json={
            "loan_id": "CLM-LAG",
            "principal_amount": "1000000.00",
            "tenure_months": 12,
            "bank_share_pct": "80",
            "nbfc_share_pct": "20",
            "bank_rate_pct": "10.00",
            "nbfc_rate_pct": "16.00",
            "funding_lag_days": 18,
            "sma_npa_sync_lag_business_days": 3,
        },
    )
    assert r_lag.status_code == 200
    assert r_lag.json()["partner_bank_twin"]["funding_window_15d_compliant"] is False
    assert r_lag.json()["partner_bank_twin"]["next_working_day_sma_npa_compliant"] is False


def test_counterfactual_causal_fault_debugger_ranks_planted_faults(client: TestClient) -> None:
    def _setup_loan(loan_id: str, csv_lines: list[str]) -> None:
        assert (
            client.post(
                "/api/v1/contracts",
                json={
                    "contract_id": loan_id,
                    "principal_amount": "365000.00",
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
                },
            ).status_code
            == 201
        )
        csv_body = (
            "external_reference,transaction_date,value_date,transaction_type,amount,currency,description\n"
            + "\n".join(csv_lines)
            + "\n"
        ).encode("utf-8")
        assert (
            client.post(
                f"/api/v1/contracts/{loan_id}/transactions/import",
                files={"file": ("stmt.csv", io.BytesIO(csv_body), "text/csv")},
            ).status_code
            == 201
        )

    # 1. WRONG_START_DATE: 15 days pre-disbursement on 365k @ 10% = 1500.00 exact
    _setup_loan(
        "DBG-START-01",
        [
            "UTR-PRE,2026-01-01,2025-12-17,INTEREST_CHARGE,1500.00,INR,Pre-disbursement interest",
            "UTR-EMI1,2026-02-01,2026-02-01,PAYMENT,32089.30,INR,EMI 1",
        ],
    )
    res1 = client.post("/api/v1/reconcile/DBG-START-01/fault-debug", json={}).json()
    assert Decimal(res1["observed_variance"]) == Decimal("1500.00")
    assert res1["top_hypothesis"]["fault_code"] == "WRONG_START_DATE"
    assert res1["top_hypothesis"]["fit_status"] == "EXACT_MATCH"
    assert Decimal(res1["top_hypothesis"]["residual_variance"]) == Decimal("0.00")

    # 2. UNEXPECTED_OR_MISAPPLIED_FEE: Rs 590.00 uncontracted fee
    _setup_loan(
        "DBG-FEE-01",
        [
            "UTR-EMI1,2026-02-01,2026-02-01,PAYMENT,32089.30,INR,EMI 1",
            "UTR-FEE1,2026-02-05,2026-02-05,FEE_CHARGE,590.00,INR,Inspection fee",
        ],
    )
    res2 = client.post("/api/v1/reconcile/DBG-FEE-01/fault-debug", json={}).json()
    assert res2["top_hypothesis"]["fault_code"] == "UNEXPECTED_OR_MISAPPLIED_FEE"
    assert Decimal(res2["top_hypothesis"]["residual_variance"]) == Decimal("0.00")

    # 3. PENAL_CHARGE_CAPITALISATION: Rs 590.00 fee + 3 months interest on 590 @ 10% (4.92 * 3 = 14.76 -> 604.76)
    _setup_loan(
        "DBG-PENAL-01",
        [
            "UTR-EMI1,2026-02-01,2026-02-01,PAYMENT,32089.30,INR,EMI 1",
            "UTR-FEE1,2026-02-05,2026-02-05,FEE_CHARGE,590.00,INR,Penal charge",
            "UTR-INT1,2026-02-28,2026-02-28,INTEREST_CHARGE,14.76,INR,Compounded penal interest",
        ],
    )
    res3 = client.post("/api/v1/reconcile/DBG-PENAL-01/fault-debug", json={}).json()
    assert res3["top_hypothesis"]["fault_code"] == "PENAL_CHARGE_CAPITALISATION"
    assert res3["top_hypothesis"]["fit_status"] == "EXACT_MATCH"
    assert Decimal(res3["top_hypothesis"]["residual_variance"]) == Decimal("0.00")


def test_alembic_0002_migration_creates_rules_and_colending_tables(tmp_path: Path) -> None:
    db_path = tmp_path / "alembic_0002_verify.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    eng = create_db_engine(Settings(_env_file=None, app_env="testing", database_url=db_url))
    try:
        assert schema_drift(eng) == []
        tables = set(inspect(eng).get_table_names())
        assert {"rule_packs", "rule_clauses", "colending_reconciliations"} <= tables
    finally:
        eng.dispose()
