"""Payment / fee / balance comparison against the floating-rate Shadow Ledger (SYNTHETIC data).

Expected figures come from the generated floating ledger rows and from the stated scenario, e.g. a missing
instalment leaves exactly that instalment's scheduled principal unpaid.
"""

import io
from decimal import Decimal as D

import pytest

CID = "SYN-FREC-1"
BM = ("benchmark_name,effective_date,rate_percent,source_reference\n"
      "TEST,2025-01-01,6.50,SYNTHETIC-TEST a\nTEST,2025-04-01,6.25,SYNTHETIC-TEST b\n")
CONTRACT = {
    "contract_id": CID, "principal_amount": "100000.00", "annual_interest_rate": "0.095", "tenure_months": 12,
    "disbursement_date": "2025-01-01", "first_payment_date": "2025-02-01", "payment_frequency": "MONTHLY", "currency": "INR",
    "day_count_convention": "ACT_365",  # accepted at creation; the floating terms carry the real day count
    "rounding_policy": {"rounding_mode": "ROUND_HALF_UP", "monetary_precision": 2},
    "payment_allocation_order": "FEES_INTEREST_PRINCIPAL", "applicable_fees": [
        {"fee_code": "PROC", "fee_type": "PROCESSING_FEE", "amount": "500.00", "currency": "INR", "description": "Processing fee"}],
}
TERMS = {"benchmark_name": "TEST", "spread": "0.03", "day_count": "ACT_365", "reset_frequency_months": 3, "first_reset_date": "2025-04-01",
         "reference_lag_days": 0, "reset_effect": "RECALC_EMI", "initial_rate_basis": "BENCHMARK_AT_DISBURSEMENT"}
HEADER = "external_reference,transaction_date,value_date,transaction_type,amount,currency,description\n"


@pytest.fixture
def ready(client):
    assert client.post("/api/v1/contracts", json=CONTRACT).status_code == 201
    client.post("/api/v1/benchmarks/import", files={"file": ("bm.csv", io.BytesIO(BM.encode()), "text/csv")})
    assert client.put(f"/api/v1/contracts/{CID}/rate-terms", json=TERMS).status_code == 201
    assert client.post(f"/api/v1/contracts/{CID}/rate-terms/confirm").status_code == 200
    gen = client.post(f"/api/v1/contracts/{CID}/floating-ledger/generate").json()
    return client, gen["rows"]


def stmt(client, rows, name="stmt.csv"):
    body = HEADER + "".join(f"{ref},{d},{d},{t},{a},INR,SYNTHETIC {t}\n" for ref, d, t, a in rows)
    r = client.post(f"/api/v1/contracts/{CID}/transactions/import", files={"file": (name, io.BytesIO(body.encode()), "text/csv")})
    assert r.status_code == 201, r.text


def recon(client, as_of="2025-05-15", **extra):
    r = client.post(f"/api/v1/contracts/{CID}/floating-reconciliation", json={"as_of_date": as_of, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def pays(rows, upto):
    return [(f"PAY-{r['instalment_number']}", r["due_date"], "PAYMENT", r["scheduled_payment"]) for r in rows[:upto]]


def by_status(res, status):
    return [i for i in res["items"] if i["match_status"] == status]


def test_complete_correct_payments_are_all_explained_and_balance_agrees(ready):
    client, rows = ready
    stmt(client, pays(rows, 4))  # instalments due Feb 1 .. May 1
    res = recon(client)
    s = res["summary"]["by_classification"]
    assert s["CONTRACTUALLY_EXPLAINED"] == 4 and s["REQUIRES_CLARIFICATION"] == 0 and s["UNSUPPORTED_BY_EVIDENCE"] == 0
    b = res["balance"]
    assert b["expected_outstanding_principal_at_as_of"] == rows[3]["closing_balance"]
    assert b["principal_implied_by_matched_payments"] == rows[3]["closing_balance"] and D(b["implied_minus_expected"]) == 0
    assert res["items"][0]["statement_row"]["source_file"] == "stmt.csv" and res["items"][0]["statement_row"]["source_row_number"] == 2


def test_missing_payment_leaves_exactly_that_principal_unpaid(ready):
    client, rows = ready
    stmt(client, pays(rows, 3))  # the May 1 instalment (4) is not on the statement
    res = recon(client)
    miss = by_status(res, "UNMATCHED_EXPECTED")
    assert len(miss) == 1 and miss[0]["instalment_number"] == 4 and miss[0]["classification"] == "REQUIRES_CLARIFICATION"
    assert "Please confirm whether the instalment due 2025-05-01 was received" in miss[0]["question_for_lender"]
    assert D(res["balance"]["implied_minus_expected"]) == D(rows[3]["principal_component"])


def test_payments_are_applied_oldest_instalment_first_so_a_gap_is_reported_at_the_latest_due(ready):
    """Money is fungible: with the March payment absent, the engine applies later payments to the oldest unpaid
    instalment, so the instalment reported missing is the last one due. Totals still agree with the statement."""
    client, rows = ready
    stmt(client, [p for p in pays(rows, 3) if p[0] != "PAY-2"])
    res = recon(client, as_of="2025-04-15")
    miss = by_status(res, "UNMATCHED_EXPECTED")
    assert len(miss) == 1 and miss[0]["instalment_number"] == 3
    assert D(res["balance"]["payments_posted_to_date"]) == D(rows[0]["scheduled_payment"]) + D(rows[2]["scheduled_payment"])
    assert D(res["balance"]["scheduled_payments_due_to_date"]) - D(res["balance"]["payments_posted_to_date"]) == D(rows[1]["scheduled_payment"])


def test_partial_payment_allocates_interest_first_then_principal(ready):
    client, rows = ready
    short = D("5000.00")
    r2 = rows[1]
    stmt(client, [("PAY-1", rows[0]["due_date"], "PAYMENT", rows[0]["scheduled_payment"]), ("PAY-2", r2["due_date"], "PAYMENT", str(short))])
    res = recon(client, as_of="2025-03-15")
    part = by_status(res, "PARTIAL")
    assert len(part) == 1 and part[0]["classification"] == "REQUIRES_CLARIFICATION"
    assert D(part[0]["difference_amount"]) == short - D(r2["scheduled_payment"])
    principal_paid = short - D(r2["interest_component"])
    assert D(part[0]["allocated_principal"]) == principal_paid
    assert D(res["balance"]["implied_minus_expected"]) == D(r2["principal_component"]) - principal_paid


def test_duplicate_payment_is_flagged_and_does_not_reduce_principal(ready):
    client, rows = ready
    base = pays(rows, 2)
    stmt(client, base + [("PAY-2-DUP", rows[1]["due_date"], "PAYMENT", rows[1]["scheduled_payment"])])
    res = recon(client, as_of="2025-03-15")
    dup = by_status(res, "DUPLICATE_SUSPECTED")
    assert len(dup) == 1 and dup[0]["classification"] == "REQUIRES_CLARIFICATION" and dup[0]["statement_row"]["external_reference"] == "PAY-2-DUP"
    assert D(res["balance"]["implied_minus_expected"]) == 0
    assert D(res["balance"]["unapplied_credit"]) == D(rows[1]["scheduled_payment"])
    assert res["summary"]["duplicate_suspected"] == 1


def test_unexpected_fee_is_unsupported_unless_a_document_mentions_it(ready):
    client, rows = ready
    stmt(client, pays(rows, 2) + [("FEE-1", "2025-03-05", "FEE_CHARGE", "750.00"), ("LATE-1", "2025-03-06", "LATE_FEE", "300.00")])
    res = recon(client, as_of="2025-03-15")
    fees = [i for i in res["items"] if i["statement_row"] and i["statement_row"]["type"] in ("FEE_CHARGE", "LATE_FEE")]
    assert len(fees) == 2 and all(f["classification"] == "UNSUPPORTED_BY_EVIDENCE" for f in fees)
    assert "does not show the charge is wrong" in fees[0]["reason"]
    assert "Please explain the basis for the 750.00 charge posted on 2025-03-05 (statement row 4)" in fees[0]["question_for_lender"]
    # an uploaded document that mentions a processing fee turns the same row into a clarification, with its citation
    up = client.post(f"/api/v1/contracts/{CID}/documents", data={"doc_type": "SANCTION_LETTER"},
                     files={"file": ("sanction.txt", io.BytesIO(b"3.1 Processing fee of 0.50% of the loan amount."), "text/plain")})
    assert up.status_code == 201
    res2 = recon(client, as_of="2025-03-15")
    fee = next(i for i in res2["items"] if i["statement_row"] and i["statement_row"]["type"] == "FEE_CHARGE")
    late = next(i for i in res2["items"] if i["statement_row"] and i["statement_row"]["type"] == "LATE_FEE")
    assert fee["classification"] == "REQUIRES_CLARIFICATION" and fee["document_references"][0]["document"] == "sanction.txt"
    assert fee["document_references"][0]["clause"] == "3.1" and late["classification"] == "UNSUPPORTED_BY_EVIDENCE"


def test_interest_rows_are_left_to_rate_verification(ready):
    client, rows = ready
    stmt(client, pays(rows, 2) + [("INT-1", rows[0]["due_date"], "INTEREST_CHARGE", rows[0]["interest_component"])])
    res = recon(client, as_of="2025-03-15")
    assert res["interest_rows_excluded"] == 1 and "rate verification" in res["interest_note"]
    assert not any(i["statement_row"] and i["statement_row"]["type"] == "INTEREST_CHARGE" for i in res["items"])


def test_lender_reported_balance_is_compared_not_assumed(ready):
    client, rows = ready
    stmt(client, pays(rows, 4))
    none = recon(client)["balance"]
    assert none["lender_reported_minus_expected"] is None and "no balance column" in none["lender_balance_note"]
    reported = str(D(rows[3]["closing_balance"]) + D("1250.00"))
    b = recon(client, lender_reported_outstanding=reported)["balance"]
    assert D(b["lender_reported_minus_expected"]) == D("1250.00") and D(b["lender_reported_minus_implied"]) == D("1250.00")


def test_rows_after_the_as_of_date_are_ignored_and_future_instalments_are_not_missing(ready):
    client, rows = ready
    stmt(client, pays(rows, 6))
    res = recon(client, as_of="2025-03-15")
    assert res["summary"]["by_classification"]["CONTRACTUALLY_EXPLAINED"] == 2
    assert res["summary"]["informational"]["not_yet_due"] > 0 and not by_status(res, "UNMATCHED_EXPECTED")


def test_persisted_and_guarded(ready):
    client, rows = ready
    assert client.get(f"/api/v1/contracts/{CID}/floating-reconciliation").status_code == 404
    stmt(client, pays(rows, 1))
    res = recon(client, as_of="2025-02-15")
    assert client.get(f"/api/v1/contracts/{CID}/floating-reconciliation").json()["run_id"] == res["run_id"]
    assert client.post(f"/api/v1/contracts/{CID}/floating-reconciliation", json={"as_of_date": "2024-01-01"}).status_code == 422
    assert client.post(f"/api/v1/contracts/{CID}/floating-reconciliation", json={"as_of_date": "2025-02-15", "amount_tolerance": "-1"}).status_code == 422
    assert client.post("/api/v1/contracts/NOPE/floating-reconciliation", json={"as_of_date": "2025-02-15"}).status_code == 404


def test_requires_confirmed_terms(client):
    client.post("/api/v1/contracts", json=CONTRACT)
    r = client.post(f"/api/v1/contracts/{CID}/floating-reconciliation", json={"as_of_date": "2025-02-15"})
    assert r.status_code == 422 and r.json()["error_code"] == "RATE_TERMS_NOT_CONFIRMED"


def test_report_includes_payment_findings_questions_and_missing_balance(ready):
    client, rows = ready
    stmt(client, pays(rows, 3) + [("FEE-1", "2025-03-05", "FEE_CHARGE", "750.00")])
    client.post(f"/api/v1/contracts/{CID}/rate-verification", json={"as_of_date": "2025-05-15"})
    before = {s["number"]: s["content"] for s in client.post(f"/api/v1/contracts/{CID}/floating-audit-report").json()["sections"]}
    assert any("No payment/fee comparison has been run" in m["item"] for m in before[10]["items"])
    assert before[5]["payments_and_fees"]["status"] == "NOT_RUN"
    recon(client)
    sec = {s["number"]: s["content"] for s in client.post(f"/api/v1/contracts/{CID}/floating-audit-report").json()["sections"]}
    assert sec[5]["payments_and_fees"]["summary"]["by_classification"]["UNSUPPORTED_BY_EVIDENCE"] == 1
    kinds = {i["classification"] for i in sec[6]["payment_and_fee_items_needing_attention"]}
    assert kinds == {"REQUIRES_CLARIFICATION", "UNSUPPORTED_BY_EVIDENCE"}
    items = [m["item"] for m in sec[10]["items"]]
    assert any("no recorded contractual fee or document basis" in i for i in items) and any("No lender-reported outstanding balance" in i for i in items)
    assert not any("No payment/fee comparison has been run" in i for i in items)
    qs = [q["question"] for q in sec[12]["questions"]]
    assert any("Please explain the basis for the 750.00 charge" in q for q in qs) and any("outstanding principal balance on your records" in q for q in qs)
