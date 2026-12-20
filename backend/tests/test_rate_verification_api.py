"""Rate terms confirmation, persisted floating ledger and interest/rate verification (SYNTHETIC data).

Charged-interest figures are computed in the tests from stated rates (opening x rate x days / 365),
not copied from the code under test, and show only that the logic detects the patterns built in.
"""

import io
from decimal import Decimal as D, ROUND_HALF_UP

import pytest

CID = "SYN-FLOAT-1"
BM = (
    "benchmark_name,effective_date,rate_percent,source_reference\n"
    "TEST,2025-01-01,6.50,SYNTHETIC-TEST a\nTEST,2025-04-01,6.25,SYNTHETIC-TEST b\nTEST,2025-07-01,6.00,SYNTHETIC-TEST c\n"
)
CONTRACT = {
    "contract_id": CID, "principal_amount": "100000.00", "annual_interest_rate": "0.095", "tenure_months": 12,
    "disbursement_date": "2025-01-01", "first_payment_date": "2025-02-01", "payment_frequency": "MONTHLY",
    "currency": "INR", "day_count_convention": "EQUAL_MONTHLY",
    "rounding_policy": {"rounding_mode": "ROUND_HALF_UP", "monetary_precision": 2},
    "payment_allocation_order": "FEES_INTEREST_PRINCIPAL", "applicable_fees": [],
}
TERMS = {
    "benchmark_name": "TEST", "spread": "0.03", "day_count": "ACT_365", "reset_frequency_months": 3,
    "first_reset_date": "2025-04-01", "reference_lag_days": 0, "reset_effect": "RECALC_EMI",
    "initial_rate_basis": "BENCHMARK_AT_DISBURSEMENT",
    "term_sources": {"spread": {"document": "SYNTHETIC sanction letter", "clause": "4.2"}},
}
HEADER = "external_reference,transaction_date,value_date,transaction_type,amount,currency,description\n"


def q2(x: D) -> D:
    return x.quantize(D("0.01"), rounding=ROUND_HALF_UP)


@pytest.fixture
def setup(client):
    assert client.post("/api/v1/contracts", json=CONTRACT).status_code == 201
    r = client.post("/api/v1/benchmarks/import", files={"file": ("bm.csv", io.BytesIO(BM.encode()), "text/csv")})
    assert r.status_code == 201
    assert client.put(f"/api/v1/contracts/{CID}/rate-terms", json=TERMS).status_code == 201
    assert client.post(f"/api/v1/contracts/{CID}/rate-terms/confirm").status_code == 200
    gen = client.post(f"/api/v1/contracts/{CID}/floating-ledger/generate")
    assert gen.status_code == 201
    return client, gen.json()


def statement(rows) -> bytes:
    return (HEADER + "".join(
        f"INT-{i},{d},{d},INTEREST_CHARGE,{a},INR,SYNTHETIC interest {i}\n" for i, (d, a) in enumerate(rows, 1))).encode()


def verify(client, rows, **extra):
    imp = client.post(f"/api/v1/contracts/{CID}/transactions/import",
                      files={"file": ("stmt.csv", io.BytesIO(statement(rows)), "text/csv")})
    assert imp.status_code == 201, imp.text
    r = client.post(f"/api/v1/contracts/{CID}/rate-verification", json={"as_of_date": "2025-09-01", **extra})
    assert r.status_code == 201, r.text
    return r.json()


def expected_rows(gen):
    return gen["rows"]


def exact_charges(gen, upto=8):
    return [(r["due_date"], r["interest_component"]) for r in gen["rows"][:upto]]


# ---------- confirm-before-calculate ----------

def test_no_calculation_without_confirmed_complete_terms(client):
    client.post("/api/v1/contracts", json=CONTRACT)
    client.post("/api/v1/benchmarks/import", files={"file": ("bm.csv", io.BytesIO(BM.encode()), "text/csv")})
    r = client.post(f"/api/v1/contracts/{CID}/floating-ledger/generate")
    assert r.status_code == 422 and r.json()["error_code"] == "RATE_TERMS_NOT_CONFIRMED"
    partial = {k: v for k, v in TERMS.items() if k not in ("spread", "reset_effect")}
    saved = client.put(f"/api/v1/contracts/{CID}/rate-terms", json=partial).json()
    assert saved["status"] == "DRAFT" and set(saved["missing_terms"]) == {"spread", "reset_effect"}
    c = client.post(f"/api/v1/contracts/{CID}/rate-terms/confirm")
    assert c.status_code == 422 and c.json()["error_code"] == "RATE_TERMS_INCOMPLETE"
    assert set(c.json()["details"]["missing_terms"]) == {"spread", "reset_effect"}


def test_stated_initial_rate_requires_the_rate(client):
    client.post("/api/v1/contracts", json=CONTRACT)
    body = {**TERMS, "initial_rate_basis": "STATED_RATE"}
    saved = client.put(f"/api/v1/contracts/{CID}/rate-terms", json=body).json()
    assert saved["missing_terms"] == ["initial_rate"]


def test_versions_preserved_sources_stored_and_new_version_needs_reconfirmation(setup):
    client, _ = setup
    client.put(f"/api/v1/contracts/{CID}/rate-terms", json={**TERMS, "spread": "0.031"})
    latest = client.get(f"/api/v1/contracts/{CID}/rate-terms").json()
    assert latest["version"] == 2 and latest["status"] == "DRAFT"
    assert client.post(f"/api/v1/contracts/{CID}/floating-ledger/generate").json()["error_code"] == "RATE_TERMS_NOT_CONFIRMED"
    versions = client.get(f"/api/v1/contracts/{CID}/rate-terms/versions").json()
    assert [v["version"] for v in versions["versions"]] == [1, 2]
    assert versions["versions"][0]["status"] == "CONFIRMED"
    assert versions["versions"][0]["term_sources"]["spread"]["clause"] == "4.2"


def test_persisted_ledger_matches_stateless_calculation(setup):
    client, gen = setup
    assert gen["run_id"].startswith("FLR-") and gen["rate_terms_version"] == 1
    latest = client.get(f"/api/v1/contracts/{CID}/floating-ledger").json()
    assert latest["calculation_fingerprint"] == gen["calculation_fingerprint"]
    assert gen["rows"][3]["rate_at_period_start"] == "0.0925"  # 6.25 + 3.00 from 2025-04-01


# ---------- verification outcomes ----------

def test_statement_matching_contract_is_explained(setup):
    client, gen = setup
    res = verify(client, exact_charges(gen))
    assert all(p["classification"] == "CONTRACTUALLY_EXPLAINED" for p in res["periods"])
    assert res["rate_observations"] == []
    assert res["totals"]["verified_statement_difference"] == "0.00"


def test_delayed_reduction_detected_with_evidence(setup):
    client, gen = setup
    rows = gen["rows"]
    charges = exact_charges(gen)
    r4 = rows[3]  # period 2025-04-01 -> 2025-05-01, expected 9.25%, 30 days
    wrong = q2(D(r4["opening_balance"]) * D("0.095") * D(30) / D(365))  # lender still at the old 9.50%
    charges[3] = (r4["due_date"], str(wrong))
    res = verify(client, charges)
    p4 = res["periods"][3]
    assert p4["status"] == "CHARGED_ABOVE_EXPECTED" and p4["classification"] == "REQUIRES_CLARIFICATION"
    assert D(p4["difference"]) == wrong - D(r4["interest_component"]) > 0
    obs = [o for o in res["rate_observations"] if o["kind"] == "POSSIBLE_DELAYED_REDUCTION_TRANSMISSION"]
    assert len(obs) == 1
    assert obs[0]["periods_still_at_old_rate"] == 1 and obs[0]["first_period_matching_new_rate"] == 5
    assert obs[0]["expected_old_annual_rate"].startswith("0.095") and obs[0]["expected_new_annual_rate"].startswith("0.0925")
    assert p4["evidence_rows"][0]["source_file"] == "stmt.csv" and p4["evidence_rows"][0]["source_row_number"] == 5
    assert p4["benchmark_evidence"][0]["source_reference"] == "SYNTHETIC-TEST b"
    assert res["totals"]["verified_statement_difference"] == p4["difference"]
    assert "possible" in obs[0]["statement"].lower() or "consistent with" in obs[0]["statement"]


def _spread_charges(gen, extra: str, n: int = 6):
    import datetime as dt

    out = []
    for r in gen["rows"][:n]:
        days = (dt.date.fromisoformat(r["due_date"]) - dt.date.fromisoformat(r["period_start"])).days
        rate = D(r["rate_at_period_start"]) + D(extra)
        out.append((r["due_date"], str(q2(D(r["opening_balance"]) * rate * D(days) / D(365)))))
    return out


def test_wrong_spread_every_period_flags_rate_above_expected(setup):
    client, gen = setup
    res = verify(client, _spread_charges(gen, "0.0040"), as_of_date="2025-07-01")  # lender spread 40 bp higher
    obs = [o for o in res["rate_observations"] if o["kind"] == "POSSIBLE_RATE_ABOVE_EXPECTED"]
    assert len(obs) == 1 and obs[0]["instalments"] == [1, 2, 3, 4, 5, 6]
    assert D("39") < D(obs[0]["average_rate_difference_bps"]) < D("41")
    assert D(res["totals"]["verified_statement_difference"]) > 0


def test_overlapping_explanations_are_not_collapsed_into_one_accusation(setup):
    """A spread 25 bp too high charges exactly the OLD rate once the benchmark falls 25 bp, so from the
    statement alone it is indistinguishable from a delayed reduction. The tool must report the pattern it
    can see (possible delay) and not claim a spread error for that period."""
    client, gen = setup
    res = verify(client, _spread_charges(gen, "0.0025", n=5), as_of_date="2025-06-01")
    kinds = [o["kind"] for o in res["rate_observations"]]
    assert "POSSIBLE_DELAYED_REDUCTION_TRANSMISSION" in kinds
    delay = next(o for o in res["rate_observations"] if o["kind"] == "POSSIBLE_DELAYED_REDUCTION_TRANSMISSION")
    assert "equally with other explanations" in delay["statement"]


def test_no_interest_rows_requires_clarification_not_a_finding(setup):
    client, _ = setup
    r = client.post(f"/api/v1/contracts/{CID}/rate-verification", json={"as_of_date": "2025-05-01"})
    res = r.json()
    assert {p["status"] for p in res["periods"]} == {"NO_INTEREST_POSTED"}
    assert res["totals"]["periods_with_interest_postings"] == 0 and res["rate_observations"] == []
    assert res["totals"]["verified_statement_difference"] == "0"


def test_unassigned_postings_listed_and_run_persisted(setup):
    client, gen = setup
    res = verify(client, [("2024-06-01", "10.00")] + exact_charges(gen, 2))
    assert [u["date"] for u in res["unassigned_interest_postings"]] == ["2024-06-01"]
    again = client.get(f"/api/v1/contracts/{CID}/rate-verification").json()
    assert again["run_id"] == res["run_id"]


def test_as_of_before_disbursement_rejected_and_unknown_contract_404(setup):
    client, _ = setup
    assert client.post(f"/api/v1/contracts/{CID}/rate-verification", json={"as_of_date": "2024-01-01"}).status_code == 422
    assert client.get("/api/v1/contracts/NOPE/rate-terms").status_code == 404


# ---------- fault attribution through the API ----------

def test_fault_attribution_api_end_to_end(setup):
    client, gen = setup
    verify(client, _spread_charges(gen, "0.0040", n=7), as_of_date="2025-08-01")
    r = client.post(f"/api/v1/contracts/{CID}/fault-attribution", json={})
    assert r.status_code == 201, r.text
    res = r.json()
    assert res["run_id"].startswith("ATR-") and "not legal advice" in res["disclaimer"]
    fitting = [h for h in res["hypotheses"] if h["status"] == "FITS_ALL_OBSERVED_PERIODS"]
    assert any(h["kinds"] == ["INCORRECT_SPREAD"] for h in fitting)
    spread = next(h for h in fitting if h["kinds"] == ["INCORRECT_SPREAD"])
    assert spread["fitted_parameters"]["spread_change_bps"] == "40.0000"
    assert spread["evidence_needed_to_distinguish"] and res["evidence_rows"]["1"][0]["source_file"] == "stmt.csv"
    assert client.get(f"/api/v1/contracts/{CID}/fault-attribution").json()["run_id"] == res["run_id"]


def test_fault_attribution_requires_a_verification_run(setup):
    client, _ = setup
    r = client.post(f"/api/v1/contracts/{CID}/fault-attribution", json={})
    assert r.status_code == 404


def test_fault_attribution_with_no_interest_rows_is_insufficient_not_a_finding(setup):
    client, _ = setup
    client.post(f"/api/v1/contracts/{CID}/rate-verification", json={"as_of_date": "2025-05-01"})
    res = client.post(f"/api/v1/contracts/{CID}/fault-attribution", json={}).json()
    assert res["conclusion"]["status"] == "INSUFFICIENT_DATA" and res["hypotheses"] == []


# ---------- financial impact and audit report ----------

def _prepare_full(client, gen, attribution=True):
    ver = verify(client, _spread_charges(gen, "0.0040", n=7), as_of_date="2025-08-01")
    if attribution:
        assert client.post(f"/api/v1/contracts/{CID}/fault-attribution", json={}).status_code == 201
    return ver


def test_impact_separates_verified_from_estimated(setup):
    client, gen = setup
    ver = _prepare_full(client, gen)
    imp = client.get(f"/api/v1/contracts/{CID}/financial-impact").json()
    v = imp["verified"]
    assert v["basis"].startswith("VERIFIED") and v["periods_compared"] == 7
    assert D(v["net_difference"]) == sum(D(p["difference"]) for p in ver["periods"] if p["difference"] is not None) > 0
    assert D(v["total_charged_above_expected"]) == D(v["net_difference"]) and D(v["total_charged_below_expected"]) == 0
    assert v["month_wise"][-1]["cumulative_difference"] == v["net_difference"]
    assert any("outstanding principal" in x for x in v["not_verifiable_from_statement"])
    assert imp["estimated_scenarios"] and all(s["basis"].startswith("ESTIMATED") for s in imp["estimated_scenarios"])
    spread = next(s for s in imp["estimated_scenarios"] if s["assumptions"][0].startswith("A different spread"))
    assert D(spread["whole_loan_interest_effect"]) > 0 and spread["estimated_outstanding_principal_effect"] is not None
    kinds = [row["kind"] for row in imp["comparison_table"]]
    assert kinds[:2] == ["BASELINE", "VERIFIED"] and "ESTIMATED" in kinds


def test_impact_without_attribution_has_verified_only(setup):
    client, gen = setup
    _prepare_full(client, gen, attribution=False)
    imp = client.get(f"/api/v1/contracts/{CID}/financial-impact").json()
    assert imp["estimated_scenarios"] == [] and "No fault-attribution run" in imp["scenario_note"]
    assert imp["verified"]["periods_compared"] == 7


def test_audit_report_has_twelve_sections_and_is_reproducible(setup):
    client, gen = setup
    _prepare_full(client, gen)
    r = client.post(f"/api/v1/contracts/{CID}/floating-audit-report")
    assert r.status_code == 201
    rep = r.json()
    assert [s["number"] for s in rep["sections"]] == list(range(1, 13))
    titles = [s["title"] for s in rep["sections"]]
    assert titles[2].startswith("Expected Shadow Ledger") and titles[11].startswith("Recommended questions")
    assert len(rep["content_sha256"]) == 64 and "not legal advice" in rep["disclaimer"]
    sec = {s["number"]: s["content"] for s in rep["sections"]}
    assert sec[2]["term_sources"]["spread"]["clause"] == "4.2"
    assert sec[4]["total_rows"] == 7 and sec[4]["transactions"][0]["source_file"] == "stmt.csv"
    assert sec[6]["periods_requiring_clarification"] and sec[7]["hypotheses"]
    assert sec[9]["verified"]["basis"].startswith("VERIFIED")
    refs = {x["source_reference"] for x in sec[11]["references_used_in_calculation"]}
    assert {"SYNTHETIC-TEST a", "SYNTHETIC-TEST b"} <= refs
    assert "does not contain or assert RBI circulars" in sec[11]["statement"]
    assert any("not stored in LedgerTwin" in m["item"] for m in sec[10]["items"])
    qs = [q["question"] for q in sec[12]["questions"]]
    assert any("interest computation for the instalment due" in q for q in qs) and len(qs) == len(set(qs))
    assert not any(w in " ".join(qs).lower() for w in ("fraud", "overcharg", "wrongdo", "illegal"))
    second = client.post(f"/api/v1/contracts/{CID}/floating-audit-report").json()
    assert second["content_sha256"] == rep["content_sha256"] and second["report_id"] != rep["report_id"]


def test_report_download_formats_and_stored_hash(setup):
    client, gen = setup
    _prepare_full(client, gen)
    rep = client.post(f"/api/v1/contracts/{CID}/floating-audit-report").json()
    j = client.get(f"/api/v1/contracts/{CID}/floating-audit-report", params={"report_id": rep["report_id"]})
    assert j.headers["content-disposition"].startswith("attachment") and j.json()["content_sha256"] == rep["content_sha256"]
    h = client.get(f"/api/v1/contracts/{CID}/floating-audit-report", params={"format": "html"})
    assert h.headers["content-type"].startswith("text/html") and "attachment" in h.headers["content-disposition"]
    assert "Recommended questions for the lender" in h.text and rep["content_sha256"] in h.text
    assert client.get(f"/api/v1/contracts/{CID}/floating-audit-report", params={"format": "pdf"}).status_code == 422


def test_report_requires_runs_and_notes_missing_attribution(setup):
    client, gen = setup
    assert client.post(f"/api/v1/contracts/{CID}/floating-audit-report").status_code == 404  # no verification yet
    _prepare_full(client, gen, attribution=False)
    rep = client.post(f"/api/v1/contracts/{CID}/floating-audit-report").json()
    sec = {s["number"]: s["content"] for s in rep["sections"]}
    assert sec[7]["status"] == "NOT_RUN"
    assert any("has not been run" in m["item"] for m in sec[10]["items"])


def test_html_renderer_escapes_untrusted_text():
    from app.services.audit_report.service import render_html

    evil = "<script>alert(1)</script>"
    report = {"contract_id": evil, "content_sha256": "0" * 64, "disclaimer": evil,
              "sections": [{"number": 1, "title": evil, "content": {"k": [{"a": evil}], "b": evil}}]}
    out = render_html(report, "FAR-X", "now")
    assert "<script>" not in out and out.count("&lt;script&gt;") >= 4


def test_report_reflects_uploaded_documents_in_missing_evidence(setup):
    client, gen = setup
    _prepare_full(client, gen)
    up = client.post(f"/api/v1/contracts/{CID}/documents", data={"doc_type": "SANCTION_LETTER"},
                     files={"file": ("sanction.txt", io.BytesIO(b"1.1 A spread of 3.00% applies."), "text/plain")})
    assert up.status_code == 201
    sec = {s["number"]: s["content"] for s in client.post(f"/api/v1/contracts/{CID}/floating-audit-report").json()["sections"]}
    assert [d["filename"] for d in sec[2]["documents_on_file"]] == ["sanction.txt"] and len(sec[2]["documents_on_file"][0]["sha256"]) == 64
    items = [m["item"] for m in sec[10]["items"]]
    assert not any("No contract documents have been uploaded" in i for i in items)
    assert any("No reset notice" in i for i in items)
    client.post(f"/api/v1/contracts/{CID}/documents", data={"doc_type": "RESET_NOTICE"},
                files={"file": ("notice.txt", io.BytesIO(b"Reset notice."), "text/plain")})
    sec = {s["number"]: s["content"] for s in client.post(f"/api/v1/contracts/{CID}/floating-audit-report").json()["sections"]}
    items = [m["item"] for m in sec[10]["items"]]
    assert any("not read or compared automatically" in i for i in items) and not any("No reset notice" in i for i in items)


# ---------- confirm-time validation, API-level error paths, reset verification ----------

def _contract_and_history(client, history=True):
    assert client.post("/api/v1/contracts", json=CONTRACT).status_code == 201
    if history:
        assert client.post("/api/v1/benchmarks/import", files={"file": ("bm.csv", io.BytesIO(BM.encode()), "text/csv")}).status_code == 201


@pytest.mark.parametrize("patch,code", [
    ({"first_reset_date": "2024-06-01"}, "RATE_TERMS_INVALID"),           # reset before the loan exists
    ({"benchmark_name": "   "}, "RATE_TERMS_INVALID"),
])
def test_structurally_invalid_terms_cannot_be_confirmed(client, patch, code):
    _contract_and_history(client)
    assert client.put(f"/api/v1/contracts/{CID}/rate-terms", json={**TERMS, **patch}).status_code == 201
    r = client.post(f"/api/v1/contracts/{CID}/rate-terms/confirm")
    assert r.status_code == 422 and r.json()["error_code"] == code
    assert client.get(f"/api/v1/contracts/{CID}/rate-terms").json()["status"] == "DRAFT"  # still a draft; nothing can be calculated
    assert client.post(f"/api/v1/contracts/{CID}/floating-ledger/generate").json()["error_code"] == "RATE_TERMS_NOT_CONFIRMED"


def test_out_of_range_spread_is_refused_when_saving(client):
    _contract_and_history(client)
    r = client.put(f"/api/v1/contracts/{CID}/rate-terms", json={**TERMS, "spread": "0.9"})
    assert r.status_code == 422 and r.json()["error_code"] == "RATE_TERMS_INVALID"


def test_equal_monthly_with_an_off_cycle_reset_is_refused_when_confirming_not_later(client):
    _contract_and_history(client)
    off = {**TERMS, "day_count": "EQUAL_MONTHLY", "first_reset_date": "2025-04-15"}  # instalments fall on the 1st
    client.put(f"/api/v1/contracts/{CID}/rate-terms", json=off)
    r = client.post(f"/api/v1/contracts/{CID}/rate-terms/confirm")
    assert r.status_code == 422 and r.json()["error_code"] == "UNSUPPORTED_CONVENTION"
    aligned = {**off, "first_reset_date": "2025-04-01"}
    client.put(f"/api/v1/contracts/{CID}/rate-terms", json=aligned)
    assert client.post(f"/api/v1/contracts/{CID}/rate-terms/confirm").status_code == 200


def test_generating_without_benchmark_history_is_a_clear_error_not_a_guess(client):
    _contract_and_history(client, history=False)
    client.put(f"/api/v1/contracts/{CID}/rate-terms", json=TERMS)
    assert client.post(f"/api/v1/contracts/{CID}/rate-terms/confirm").status_code == 200
    r = client.post(f"/api/v1/contracts/{CID}/floating-ledger/generate")
    assert r.status_code == 422 and r.json()["error_code"] == "BENCHMARK_DATA_MISSING"
    assert client.get(f"/api/v1/contracts/{CID}/floating-ledger").status_code == 404


def test_history_that_starts_after_a_needed_reset_date_is_refused(client):
    _contract_and_history(client, history=False)
    late = ("benchmark_name,effective_date,rate_percent,source_reference\nTEST,2025-02-15,6.50,SYNTHETIC-TEST late\n")
    client.post("/api/v1/benchmarks/import", files={"file": ("bm.csv", io.BytesIO(late.encode()), "text/csv")})
    client.put(f"/api/v1/contracts/{CID}/rate-terms", json=TERMS)
    client.post(f"/api/v1/contracts/{CID}/rate-terms/confirm")
    r = client.post(f"/api/v1/contracts/{CID}/floating-ledger/generate")
    assert r.status_code == 422 and "earliest loaded effective date is 2025-02-15" in r.json()["message"]


def test_reset_checks_report_whether_the_charged_rate_followed_each_reset(setup):
    client, gen = setup
    res = verify(client, exact_charges(gen, 7), as_of_date="2025-08-01")
    checks = res["reset_checks"]
    assert [c["reset_date"] for c in checks] == ["2025-04-01", "2025-07-01"]
    first = checks[0]
    assert first["status"] == "FOLLOWED_EXPECTED_RATE" and first["benchmark_rate_percent"] == "6.25"
    assert first["previous_annual_rate"].startswith("0.095") and first["expected_new_annual_rate"].startswith("0.0925")
    assert first["expected_change_bps"] == "-25.00" and first["benchmark_effective_date"] == "2025-04-01"
    assert first["benchmark_source_reference"] == "SYNTHETIC-TEST b" and first["first_period_checked"] == 4
    assert res["rate_changes_outside_reset_schedule"] == []


def test_reset_check_flags_a_rate_that_stayed_at_the_previous_level(setup):
    client, gen = setup
    charges = exact_charges(gen, 7)
    r4 = gen["rows"][3]
    charges[3] = (r4["due_date"], str(q2(D(r4["opening_balance"]) * D("0.095") * D(30) / D(365))))  # old 9.50% in the April-May period
    res = verify(client, charges, as_of_date="2025-08-01")
    apr = next(c for c in res["reset_checks"] if c["reset_date"] == "2025-04-01")
    assert apr["status"] == "STILL_AT_PREVIOUS_RATE"
    assert next(c for c in res["reset_checks"] if c["reset_date"] == "2025-07-01")["status"] == "FOLLOWED_EXPECTED_RATE"


def test_rate_change_outside_the_reset_schedule_is_reported(setup):
    client, gen = setup
    charges = exact_charges(gen, 4)
    r2 = gen["rows"][1]  # period 2 charged 60 bp higher, then back to expected: no reset is due then
    days = (__import__("datetime").date.fromisoformat(r2["due_date"]) - __import__("datetime").date.fromisoformat(r2["period_start"])).days
    charges[1] = (r2["due_date"], str(q2(D(r2["opening_balance"]) * (D(r2["rate_at_period_start"]) + D("0.006")) * D(days) / D(365))))
    res = verify(client, charges, as_of_date="2025-05-15")
    changes = res["rate_changes_outside_reset_schedule"]
    assert [(c["from_instalment"], c["to_instalment"]) for c in changes] == [(1, 2), (2, 3)]
    assert D(changes[0]["change_bps"]) > 55 and D(changes[1]["change_bps"]) < -55
