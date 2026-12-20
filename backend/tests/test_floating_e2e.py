"""End-to-end scenario for the floating-rate extension against a controlled SYNTHETIC loan, with sign-in enforced.

Lender behaviour injected into the statement (ground truth):
  * the July reset is not passed on (interest for the Jul-Aug period is charged at the previous rate);
  * instalment 3 is paid twice; instalment 5 is paid in part;
  * a 600.00 fee with no contractual basis, and a 300.00 late fee that the contract does authorise.
Also checks that the original fixed-rate workflow still works in the same database.
"""

import io
import json
from datetime import date
from decimal import Decimal as D, ROUND_HALF_UP
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import Settings
from app.main import create_app

CID = "SYN-E2E-24M"
LETTER = b"""SANCTION LETTER (SYNTHETIC SAMPLE)
1.1 Sanctioned amount: Rs. 10,00,000.00 for a tenure of 2 years.
2.1 The rate of interest is linked to the Repo Rate plus a spread of 3.00% per annum.
2.2 The rate shall be reset quarterly. The first reset will be effective on 01/04/2025. On each reset the EMI will be revised.
2.3 Interest shall be calculated on the basis of actual number of days elapsed over a year of 365 days.
"""
BM = ("benchmark_name,effective_date,rate_percent,source_reference\n"
      "SYN-REPO,2025-01-01,6.50,SYNTHETIC-TEST p1\nSYN-REPO,2025-04-01,6.25,SYNTHETIC-TEST p2\n"
      "SYN-REPO,2025-07-01,6.00,SYNTHETIC-TEST p3\nSYN-REPO,2025-10-01,6.00,SYNTHETIC-TEST p4\n")
CONTRACT = {
    "contract_id": CID, "principal_amount": "1000000.00", "annual_interest_rate": "0.095", "tenure_months": 24,
    "disbursement_date": "2025-01-01", "first_payment_date": "2025-02-01", "payment_frequency": "MONTHLY", "currency": "INR",
    "day_count_convention": "ACT_365", "rounding_policy": {"rounding_mode": "ROUND_HALF_UP", "monetary_precision": 2},
    "payment_allocation_order": "FEES_INTEREST_PRINCIPAL",
    "applicable_fees": [{"fee_code": "LATE", "fee_type": "LATE_PAYMENT_FEE", "amount": "300.00", "currency": "INR", "description": "Late fee"}],
}
HEADER = "external_reference,transaction_date,value_date,transaction_type,amount,currency,description\n"
q2 = lambda x: x.quantize(D("0.01"), rounding=ROUND_HALF_UP)  # noqa: E731


@pytest.fixture
def api(tmp_path: Path):
    db = tmp_path / "e2e.db"
    settings = Settings(_env_file=None, app_env="testing", log_level="WARNING", auth_enforced=True, database_url=f"sqlite:///{db.as_posix()}")
    with TestClient(create_app(settings)) as c:
        assert c.post("/api/v1/auth/register", json={"email": "e2e@example.test", "full_name": "E2E", "password": "correct-horse-42"}).status_code == 201
        c.db_path = db  # type: ignore[attr-defined]
        yield c


def ok(r, code=200):
    assert r.status_code == code, f"{r.request.method} {r.request.url}: {r.status_code} {r.text[:400]}"
    return r.json()


def test_complete_floating_rate_verification_scenario(api):
    c = api
    base = f"/api/v1/contracts/{CID}"
    ok(c.post("/api/v1/contracts", json=CONTRACT), 201)
    ok(c.post("/api/v1/benchmarks/import", files={"file": ("bm.csv", io.BytesIO(BM.encode()), "text/csv")}), 201)

    # contract documents -> reviewed proposals -> draft terms -> user completes the gaps -> confirmation
    doc = ok(c.post(f"{base}/documents", data={"doc_type": "SANCTION_LETTER"}, files={"file": ("sanction.txt", io.BytesIO(LETTER), "text/plain")}), 201)
    by = {p["term"]: p for p in doc["proposals"]}
    assert by["principal"]["matches_contract_record"] is True and by["tenure_months"]["matches_contract_record"] is True
    for term, val in (("spread", None), ("reset_frequency_months", None), ("first_reset_date", None), ("reset_effect", None), ("day_count", None),
                      ("benchmark_name", "SYN-REPO")):
        ok(c.post(f"/api/v1/documents/extractions/{by[term]['extraction_id']}/decision", json={"action": "ACCEPT", "value": val}))
    draft = ok(c.post(f"{base}/rate-terms/from-documents"), 201)
    assert draft["status"] == "DRAFT" and set(draft["missing_terms"]) == {"reference_lag_days", "initial_rate_basis"}
    assert c.post(f"{base}/rate-terms/confirm").json()["error_code"] == "RATE_TERMS_INCOMPLETE"
    terms = {k: draft[k] for k in ("benchmark_name", "day_count", "reset_frequency_months", "first_reset_date", "reset_effect", "spread")}
    terms |= {"reference_lag_days": 0, "initial_rate_basis": "BENCHMARK_AT_DISBURSEMENT", "term_sources": draft["term_sources"]}
    saved = ok(c.put(f"{base}/rate-terms", json=terms), 201)
    assert saved["missing_terms"] == [] and saved["term_sources"]["spread"]["clause"] == "2.1"
    confirmed = ok(c.post(f"{base}/rate-terms/confirm"))
    assert confirmed["status"] == "CONFIRMED" and confirmed["confirmed_by"] == "e2e@example.test"

    ledger = ok(c.post(f"{base}/floating-ledger/generate"), 201)
    rows = ledger["rows"]
    assert ledger["cleared"] and ledger["instalments"] == 24 and rows[-1]["closing_balance"] == "0.00"
    assert [D(r["rate_at_period_start"]) for r in (rows[0], rows[3], rows[6], rows[9])] == [D("0.095"), D("0.0925"), D("0.09"), D("0.09")]
    assert all(D(r["opening_balance"]) - D(r["principal_component"]) == D(r["closing_balance"]) for r in rows)

    # synthetic lender statement
    stmt, interest = [], []
    for r in rows[:8]:
        d = date.fromisoformat(r["due_date"]) - date.fromisoformat(r["period_start"])
        rate = D(r["rate_at_period_start"])
        if r["instalment_number"] == 7:  # Jul-Aug period: July reset (9.00%) not applied, lender charges the previous 9.25%
            rate = D("0.0925")
        interest.append((f"INT-{r['instalment_number']}", r["due_date"], "INTEREST_CHARGE", q2(D(r["opening_balance"]) * rate * D(d.days) / D(365))))
    for r in rows[:6]:
        amt = D("40000.00") if r["instalment_number"] == 5 else D(r["scheduled_payment"])
        stmt.append((f"PAY-{r['instalment_number']}", r["due_date"], "PAYMENT", amt))
    stmt += [("PAY-3-DUP", rows[2]["due_date"], "PAYMENT", D(rows[2]["scheduled_payment"])),
             ("FEE-X", "2025-04-20", "FEE_CHARGE", D("600.00")), ("LATE-1", "2025-06-05", "LATE_FEE", D("300.00"))] + interest
    csv = HEADER + "".join(f"{ref},{d},{d},{t},{a},INR,SYNTHETIC\n" for ref, d, t, a in stmt)
    ok(c.post(f"{base}/transactions/import", files={"file": ("stmt.csv", io.BytesIO(csv.encode()), "text/csv")}), 201)
    stored = {t["transaction_id"]: t for t in ok(c.get(f"{base}/transactions"))["transactions"]}

    # interest verification, reset verification
    ver = ok(c.post(f"{base}/rate-verification", json={"as_of_date": "2025-09-15"}), 201)
    flagged = [p for p in ver["periods"] if p["classification"] == "REQUIRES_CLARIFICATION"]
    assert [p["instalment_number"] for p in flagged] == [7]
    assert D(flagged[0]["difference"]) > 0 and D(flagged[0]["rate_difference_bps"]) > 20
    resets = {x["reset_date"]: x for x in ver["reset_checks"]}
    assert resets["2025-04-01"]["status"] == "FOLLOWED_EXPECTED_RATE" and resets["2025-07-01"]["status"] == "STILL_AT_PREVIOUS_RATE"
    for p in ver["periods"]:  # every cited statement row exists and is quoted exactly as stored
        for ev in p["evidence_rows"]:
            t = stored[ev["transaction_id"]]
            assert (ev["source_file"], ev["source_row_number"], ev["amount"]) == (t["source_file"], t["source_row_number"], t["amount"])

    # payments, fees, balance
    pay = ok(c.post(f"{base}/floating-reconciliation", json={"as_of_date": "2025-09-15", "lender_reported_outstanding": "999999.99"}), 201)
    status = {i["statement_row"]["external_reference"]: i for i in pay["items"] if i["statement_row"]}
    assert status["FEE-X"]["classification"] == "UNSUPPORTED_BY_EVIDENCE"
    assert status["LATE-1"]["classification"] == "CONTRACTUALLY_EXPLAINED" and status["LATE-1"]["match_status"] == "MATCHED_FEE"
    assert status["PAY-3-DUP"]["match_status"] == "DUPLICATE_SUSPECTED" and status["PAY-3-DUP"]["classification"] == "REQUIRES_CLARIFICATION"
    assert status["PAY-5"]["match_status"] == "PARTIAL"
    for i in pay["items"]:  # evidence validity
        if i["statement_row"]:
            t = stored[i["statement_row"]["transaction_id"]]
            assert (i["statement_row"]["source_file"], i["statement_row"]["source_row_number"]) == (t["source_file"], t["source_row_number"])
        else:
            assert i["expected_date"] and i["instalment_number"]
        assert i["reason"]
        if i["classification"] != "CONTRACTUALLY_EXPLAINED":
            assert i["question_for_lender"] or i["match_status"] in ("EXCESS", "AGGREGATE", "AMBIGUOUS_REFUND", "MULTI_INSTALMENT", "LATE")
    b = pay["balance"]
    assert D(b["lender_reported_minus_expected"]) == D("999999.99") - D(b["expected_outstanding_principal_at_as_of"])

    # attribution, impact
    att = ok(c.post(f"{base}/fault-attribution", json={}), 201)
    fits = [h for h in att["hypotheses"] if h["status"] == "FITS_ALL_OBSERVED_PERIODS"]
    assert fits and any(h["kinds"] == ["RESET_APPLIED_LATE"] and "2025-07-01" in h["assumptions"][0] for h in fits)
    assert all(h["why"] and h["evidence_needed_to_distinguish"] for h in fits)
    assert "not legal advice" in att["disclaimer"] and set(att["evidence_rows"]) >= {"7"}
    imp = ok(c.get(f"{base}/financial-impact"))
    assert D(imp["verified"]["net_difference"]) == sum(D(p["difference"]) for p in ver["periods"] if p["difference"] is not None)
    assert imp["estimated_scenarios"] and all(s["basis"].startswith("ESTIMATED") for s in imp["estimated_scenarios"])

    # report: consistent with the runs it summarises, reproducible, evidence-linked
    rep = ok(c.post(f"{base}/floating-audit-report"), 201)
    sec = {s["number"]: s["content"] for s in rep["sections"]}
    assert [s["number"] for s in rep["sections"]] == list(range(1, 13))
    assert sec[9]["verified"]["net_difference"] == imp["verified"]["net_difference"]
    assert sec[2]["term_sources"]["spread"]["quote"] == "spread of 3.00%" and sec[2]["documents_on_file"][0]["filename"] == "sanction.txt"
    assert {r["source_reference"] for r in sec[11]["references_used_in_calculation"]} >= {"SYNTHETIC-TEST p2", "SYNTHETIC-TEST p3"}
    ids_in_report = {t["transaction_id"] for t in sec[4]["transactions"]}
    cited = {i["statement_row"]["transaction_id"] for i in sec[6]["payment_and_fee_items_needing_attention"] if i["statement_row"]}
    assert cited <= ids_in_report and cited
    assert any("FEE-X" in json.dumps(i) or "600.00" in json.dumps(i) for i in sec[6]["payment_and_fee_items_needing_attention"])
    assert ok(c.post(f"{base}/floating-audit-report"), 201)["content_sha256"] == rep["content_sha256"]
    html = c.get(f"{base}/floating-audit-report", params={"report_id": rep["report_id"], "format": "html"})
    assert html.status_code == 200 and "Recommended questions for the lender" in html.text and "fraud" not in html.text.lower()
    assert "fraud" not in json.dumps(rep).lower().replace("not fraud", "")

    # the original fixed-rate workflow still works in the same database
    fixture = json.loads((Path(__file__).resolve().parents[2] / "data/synthetic/synthetic_fixed_rate_loan_001.json").read_text())["contract"]
    ok(c.post("/api/v1/contracts", json=fixture), 201)
    fid = fixture["contract_id"]
    ok(c.post(f"/api/v1/contracts/{fid}/amortization"), 201)
    ok(c.post(f"/api/v1/contracts/{fid}/shadow-ledger/generate"), 201)
    csv_path = Path(__file__).resolve().parents[2] / "data/synthetic/synthetic_statement_500k_36m.csv"
    ok(c.post(f"/api/v1/contracts/{fid}/transactions/import", files={"file": (csv_path.name, csv_path.read_bytes(), "text/csv")}), 201)
    fixed = ok(c.post(f"/api/v1/contracts/{fid}/reconcile", json={"as_of_date": "2026-12-31"}), 201)
    assert fixed["status"] in ("RECONCILED_CLEAN", "RECONCILED_WITH_EXCEPTIONS") and fixed["exception_count"] >= 1

    # referential integrity of everything written
    eng = create_engine(f"sqlite:///{c.db_path.as_posix()}")
    with eng.connect() as conn:
        conn.execute(text("PRAGMA foreign_keys=ON"))
        assert conn.execute(text("PRAGMA foreign_key_check")).all() == []
