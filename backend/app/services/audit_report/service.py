"""Builds the 12-section explainable audit report for a floating-rate loan.

The report is a pure function of stored runs and database rows (no new calculation except the impact
summary, which is itself a pure function of those runs), so regenerating from the same data gives the same
content. Nothing is invented: RBI references are only the source references the user supplied with the
benchmark data; missing evidence and lender questions are derived mechanically from the results.
"""

import hashlib
import html
import json
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.benchmark import BenchmarkRateRecord
from app.models.documents import ContractDocumentRecord
from app.models.rate_terms import (
    AttributionRunRecord, ContractRateTermsRecord, FloatingLedgerRunRecord, PaymentReconciliationRunRecord,
    RateVerificationRunRecord)
from app.models.transaction import IngestionBatchRecord, PostedTransactionRecord
from app.services.impact.service import build_impact
from app.services.rate_terms.service import RateTermsService, missing_terms

DISCLAIMER = ("This report compares a lender statement with a calculation built from the contract terms confirmed by the "
              "user and the benchmark history the user supplied. It identifies differences and tests possible explanations; "
              "it does not conclude that the lender made an error, and it is not legal advice. Estimated amounts hold only "
              "if the stated explanation is true.")
MAX_TX_ROWS = 2000


def _latest(db: Session, model, contract_pk: int, order=None):
    return db.scalar(select(model).where(model.loan_contract_id == contract_pk).order_by((order or model.id).desc()))


def _questions(ver: dict, att: dict | None, missing: list[dict], pay: dict | None = None) -> list[dict]:
    qs: list[dict] = []

    def add(q: str, reason: str) -> None:
        if all(q != x["question"] for x in qs):
            qs.append({"question": q, "why_asked": reason})

    add("Please confirm, from your records for this loan, the benchmark, the spread, the reset frequency, the reset dates, "
        "the date on which the benchmark value is read, and the interest day-count basis.",
        "These are the inputs of the independent calculation; confirming them removes whole classes of explanation.")
    for p in ver["periods"]:
        if p["classification"] == "REQUIRES_CLARIFICATION" and p["charged_interest"] is not None:
            add(f"Please provide the interest computation for the instalment due {p['due_date']}: opening balance, annual rate, "
                f"number of days and amount. Interest of {p['charged_interest']} was charged; the confirmed contract terms "
                f"give {p['expected_interest']}.", "Period not within tolerance of the contract-based expectation.")
    for o in ver["rate_observations"]:
        if o["kind"].startswith("POSSIBLE_DELAYED"):
            add(f"Please provide the rate-reset notice(s) for the reset due around instalment {o['expected_change_from_instalment']}, "
                "stating the benchmark value used and the date from which the new rate applied.",
                "Charged interest for that period is consistent with the previous rate.")
        else:
            add(f"Please explain how the rate applied in instalments {o['instalments']} was derived (benchmark, spread, effective date).",
                "Charged interest implies a rate outside tolerance of the expected rate.")
    if att:
        for h in [h for h in att["hypotheses"] if h["status"] == "FITS_ALL_OBSERVED_PERIODS"][:5]:
            for need in h["evidence_needed_to_distinguish"]:
                add("Please provide: " + need[0].lower() + need[1:], f"Needed to distinguish explanation {h['hypothesis_id']}.")
    for it in (pay or {}).get("items", []):
        if it["classification"] != "CONTRACTUALLY_EXPLAINED" and it.get("question_for_lender"):
            add(it["question_for_lender"], f"Payment/fee comparison: {it['classification'].replace('_', ' ').lower()}.")
    for m in missing:
        if m.get("request"):
            add(m["request"], m["item"])
    return qs


def _missing_evidence(db, contract_pk, terms_rec, ver, att, ledger_json, last_benchmark_date, as_of, pay=None) -> list[dict]:
    out: list[dict] = []
    sources = json.loads(terms_rec.term_sources_json) if terms_rec else {}
    required = ("benchmark_name", "spread", "day_count", "reset_frequency_months", "first_reset_date", "reference_lag_days",
                "reset_effect", "initial_rate_basis")
    unsourced = [t for t in required if t not in sources]
    if unsourced:
        out.append({"item": f"No source document or clause is recorded for: {', '.join(unsourced)}.",
                    "why_it_matters": "Confirmed values cannot be traced to the contract text.",
                    "how_to_resolve": "Attach the document and clause for each term in the rate terms.",
                    "request": None})
    docs = list(db.scalars(select(ContractDocumentRecord).where(ContractDocumentRecord.loan_contract_id == contract_pk)))
    kinds = {d.doc_type for d in docs}
    if not docs:
        out.append({"item": "No contract documents have been uploaded; reset notices and rate-change communications are not stored in LedgerTwin.",
                    "why_it_matters": "Contract terms cannot be traced to the documents, and missing reset notices or rate communications "
                                      "cannot be detected; the borrower must check their own records.",
                    "how_to_resolve": "Upload the sanction letter, loan agreement, KFS and every reset or rate-revision letter.",
                    "request": "Please provide all rate-revision and reset notices issued for this loan, with the date each was sent."})
    else:
        if not kinds & {"LOAN_AGREEMENT", "SANCTION_LETTER", "KEY_FACT_STATEMENT"}:
            out.append({"item": "No loan agreement, sanction letter or KFS has been uploaded.",
                        "why_it_matters": "Only reset notices or other documents are on file, so the contractual terms are not backed by a source document.",
                        "how_to_resolve": "Upload the contract documents.", "request": None})
        if "RESET_NOTICE" not in kinds:
            out.append({"item": "No reset notice or rate-change communication has been uploaded.",
                        "why_it_matters": "Whether the lender notified each reset, and the rate and date it stated, cannot be checked.",
                        "how_to_resolve": "Upload every reset or rate-revision letter you received.",
                        "request": "Please provide every rate-reset or rate-revision notice issued for this loan, with the date each was sent."})
        else:
            out.append({"item": "Uploaded reset notices are stored as evidence but are not read or compared automatically.",
                        "why_it_matters": "LedgerTwin does not extract the rate or effective date from reset notices, so they are not cross-checked against the expected reset.",
                        "how_to_resolve": "Compare each notice with the expected rate and date in section 3 manually.", "request": None})
    none = [p["instalment_number"] for p in ver["periods"] if p["charged_interest"] is None]
    if none:
        out.append({"item": f"No interest charge appears on the statement for instalments {none}.",
                    "why_it_matters": "Those periods cannot be verified; the statement may not itemise interest.",
                    "how_to_resolve": "Obtain a statement that shows interest charged per period.",
                    "request": f"Please provide the interest charged for the periods ending on the due dates of instalments {none}."})
    if ver["unassigned_interest_postings"]:
        out.append({"item": f"{len(ver['unassigned_interest_postings'])} interest posting(s) fall outside every instalment period.",
                    "why_it_matters": "They were not compared with any expected period.",
                    "how_to_resolve": "Check dates and the charge window used.", "request": None})
    types = db.execute(select(PostedTransactionRecord.transaction_type).where(
        PostedTransactionRecord.loan_contract_id == contract_pk).distinct()).scalars().all()
    other = sorted(t for t in types if t != "INTEREST_CHARGE")
    if other and pay is None:
        out.append({"item": f"No payment/fee comparison has been run; the statement contains {', '.join(other)} rows.",
                    "why_it_matters": "Payments, fees and penalties were not compared with the floating-rate Shadow Ledger.",
                    "how_to_resolve": "Run the payment and fee reconciliation.", "request": None})
    if pay is not None and pay["summary"]["by_classification"]["UNSUPPORTED_BY_EVIDENCE"]:
        out.append({"item": f"{pay['summary']['by_classification']['UNSUPPORTED_BY_EVIDENCE']} posted charge(s) have no recorded contractual fee or document basis.",
                    "why_it_matters": "Without the contract clause or fee schedule, these charges can be neither explained nor challenged.",
                    "how_to_resolve": "Upload the fee schedule / agreement, or add the contractual fee to the contract record.", "request": None})
    if pay is not None and pay["balance"]["lender_reported_outstanding"] is None:
        out.append({"item": "No lender-reported outstanding balance was supplied.",
                    "why_it_matters": "The outstanding-balance comparison is derived from matched payments only, not checked against the lender's figure.",
                    "how_to_resolve": "Obtain the lender's outstanding principal for the as-of date and re-run the payment reconciliation.", "request":
                    "Please provide the outstanding principal balance on your records as at the as-of date, with the date it was computed."})
    if last_benchmark_date and as_of > last_benchmark_date:
        out.append({"item": f"Benchmark history is loaded only up to {last_benchmark_date.isoformat()}; the report covers dates to {as_of.isoformat()}.",
                    "why_it_matters": "Resets after the last loaded point assume no change in the benchmark.",
                    "how_to_resolve": "Load benchmark history up to the as-of date (with source references).", "request": None})
    if att and att["conclusion"]["status"] in ("NO_FITTING_EXPLANATION", "PARTIAL_EXPLANATION_ONLY", "INSUFFICIENT_DATA"):
        out.append({"item": f"Fault attribution: {att['conclusion']['status']}.",
                    "why_it_matters": att["conclusion"]["statement"],
                    "how_to_resolve": "Add statement months or the lender's interest-calculation details.", "request": None})
    if att is None:
        out.append({"item": "Fault attribution has not been run.", "why_it_matters": "Competing explanations were not tested.",
                    "how_to_resolve": "Run fault attribution after rate verification.", "request": None})
    return out


def build_report(db: Session, contract_id: str, generated_by: str | None) -> dict:
    svc = RateTermsService(db)
    c = svc.contract(contract_id)
    terms_rec: ContractRateTermsRecord = svc.latest(contract_id)
    flr = _latest(db, FloatingLedgerRunRecord, c.id)
    ver_rec = _latest(db, RateVerificationRunRecord, c.id)
    att_rec = _latest(db, AttributionRunRecord, c.id)
    pay_rec = _latest(db, PaymentReconciliationRunRecord, c.id)
    pay = json.loads(pay_rec.result_json) if pay_rec else None
    from app.core.exceptions import ResourceNotFoundError

    if terms_rec is None or flr is None or ver_rec is None:
        raise ResourceNotFoundError(
            "A report needs confirmed rate terms, a floating Shadow Ledger run and a rate verification run.",
            details={"contract_id": contract_id, "has_rate_terms": terms_rec is not None,
                     "has_floating_ledger": flr is not None, "has_rate_verification": ver_rec is not None})
    ledger = json.loads(flr.result_json)
    ver = json.loads(ver_rec.result_json)
    att = json.loads(att_rec.result_json) if att_rec else None
    impact = build_impact(ver, att)
    txs = list(db.scalars(select(PostedTransactionRecord).where(PostedTransactionRecord.loan_contract_id == c.id)
                          .order_by(PostedTransactionRecord.transaction_date, PostedTransactionRecord.id)))
    batches = list(db.scalars(select(IngestionBatchRecord).where(IngestionBatchRecord.loan_contract_id == c.id)))
    bench = list(db.scalars(select(BenchmarkRateRecord).where(
        BenchmarkRateRecord.benchmark_name == terms_rec.benchmark_name).order_by(BenchmarkRateRecord.effective_date)))
    last_bm = bench[-1].effective_date if bench else None
    as_of = datetime.strptime(ver["as_of_date"], "%Y-%m-%d").date()
    missing = _missing_evidence(db, c.id, terms_rec, ver, att, ledger, last_bm, as_of, pay)
    by_type: dict[str, int] = {}
    for t in txs:
        by_type[t.transaction_type] = by_type.get(t.transaction_type, 0) + 1
    f = lambda d: None if d is None else format(d, "f")  # noqa: E731
    classes: dict[str, int] = {}
    for p in ver["periods"]:
        classes[p["classification"]] = classes.get(p["classification"], 0) + 1
    used = {(p["effective_date"], p["rate_percent"], p["source_reference"]) for p in ledger["benchmark_points_used"]}
    sections = [
        {"number": 1, "title": "Loan summary", "content": {
            "contract_id": c.contract_id, "principal_amount": f(c.principal_amount), "currency": c.currency,
            "disbursement_date": c.disbursement_date.isoformat(), "first_payment_date": c.first_payment_date.isoformat(),
            "tenure_months": c.tenure_months, "loan_type": "Floating-rate (benchmark-linked) amortising loan",
            "verification_as_of_date": ver["as_of_date"]}},
        {"number": 2, "title": "Contractual terms (as confirmed by the user)", "content": {
            "rate_terms_version": terms_rec.version, "status": terms_rec.status, "confirmed_by": terms_rec.confirmed_by,
            "confirmed_at": terms_rec.confirmed_at.isoformat() if terms_rec.confirmed_at else None,
            "terms": {"benchmark_name": terms_rec.benchmark_name, "spread": f(terms_rec.spread), "day_count": terms_rec.day_count,
                      "reset_frequency_months": terms_rec.reset_frequency_months,
                      "first_reset_date": terms_rec.first_reset_date.isoformat() if terms_rec.first_reset_date else None,
                      "reference_lag_days": terms_rec.reference_lag_days, "reset_effect": terms_rec.reset_effect,
                      "initial_rate_basis": terms_rec.initial_rate_basis, "initial_rate": f(terms_rec.initial_rate),
                      "rounding": f"{c.calculation_policy.rounding_mode}, {c.calculation_policy.monetary_precision} dp"},
            "term_sources": json.loads(terms_rec.term_sources_json),
            "documents_on_file": [{"document_id": d.document_id, "doc_type": d.doc_type, "filename": d.filename,
                                   "sha256": d.sha256, "pages": d.page_count, "uploaded_by": d.uploaded_by}
                                  for d in db.scalars(select(ContractDocumentRecord).where(ContractDocumentRecord.loan_contract_id == c.id))],
            "calculation_assumptions": ledger["assumptions"]}},
        {"number": 3, "title": "Expected Shadow Ledger (independent of the lender statement)", "content": {
            "floating_run_id": flr.run_id, "calculation_fingerprint": ledger["calculation_fingerprint"],
            "instalments": ledger["instalments"], "total_interest": ledger["total_interest"], "cleared": ledger["cleared"],
            "ledger": [{k: r[k] for k in ("instalment_number", "period_start", "due_date", "opening_balance", "rate_at_period_start",
                                           "interest_component", "scheduled_payment", "principal_component", "closing_balance")}
                       for r in ledger["rows"]]}},
        {"number": 4, "title": "Actual lender ledger (statement rows as imported)", "content": {
            "ingestion_batches": [{"batch_id": b.batch_id, "source_filename": b.source_filename, "total_rows": b.total_rows,
                                   "accepted_rows": b.accepted_rows, "rejected_rows": b.rejected_rows, "duplicate_rows": b.duplicate_rows}
                                  for b in batches],
            "rows_by_type": by_type, "total_rows": len(txs), "truncated": len(txs) > MAX_TX_ROWS,
            "transactions": [{"transaction_id": t.transaction_id, "date": (t.value_date or t.transaction_date).isoformat(),
                              "type": t.transaction_type, "amount": f(t.amount), "source_file": t.source_file,
                              "source_row_number": t.source_row_number, "external_reference": t.external_reference}
                             for t in txs[:MAX_TX_ROWS]]}},
        {"number": 5, "title": "Reconciliation results (interest, period by period)", "content": {
            "rate_verification_run_id": ver["run_id"], "parameters": ver["parameters"], "classification_counts": classes,
            "totals": ver["totals"],
            "periods": [{k: p[k] for k in ("instalment_number", "due_date", "expected_opening_balance", "expected_annual_rate",
                                           "expected_interest", "charged_interest", "difference", "implied_annual_rate",
                                           "rate_difference_bps", "status", "classification")} for p in ver["periods"]],
            "payments_and_fees": ({k: pay[k] for k in ("run_id", "as_of_date", "summary", "balance", "assumptions")} if pay else
                                  {"status": "NOT_RUN", "statement": "Payment and fee comparison has not been run for this contract."}),
            "note": "Interest classification here is two-way (contractually explained / requires clarification). 'Unsupported by available "
                    "contractual evidence' is not assigned because contract documents are not stored in LedgerTwin."}},
        {"number": 6, "title": "Identified discrepancies", "content": {
            "periods_requiring_clarification": [
                {k: p[k] for k in ("instalment_number", "due_date", "expected_interest", "charged_interest", "difference", "status")}
                | {"statement_rows": p["evidence_rows"]}
                for p in ver["periods"] if p["classification"] == "REQUIRES_CLARIFICATION"],
            "payment_and_fee_items_needing_attention": [
                {k: i[k] for k in ("match_status", "classification", "instalment_number", "expected_date", "expected_amount", "matched_amount",
                                   "difference_amount", "reason", "statement_row", "document_references")}
                for i in (pay["items"] if pay else []) if i["classification"] != "CONTRACTUALLY_EXPLAINED"],
            "rate_observations": ver["rate_observations"],
            "unassigned_interest_postings": ver["unassigned_interest_postings"]}},
        {"number": 7, "title": "Possible fault hypotheses", "content": (
            {"fault_attribution_run_id": att["run_id"], "conclusion": att["conclusion"],
             "search_summary": att.get("search_summary"), "notes": att["notes"],
             "hypotheses": [{k: h[k] for k in ("hypothesis_id", "status", "assumptions", "fitted_parameters", "periods_explained",
                                               "periods_observed", "max_absolute_residual", "why", "indistinguishable_from",
                                               "evidence_needed_to_distinguish")} for h in att["hypotheses"]]}
            if att else {"status": "NOT_RUN", "statement": "Fault attribution has not been run for this contract."})},
        {"number": 8, "title": "Supporting calculations", "content": {
            "method": ("Interest per instalment = sum over rate segments of opening balance x annual rate x year fraction, rounded once. "
                       "Annual rate = benchmark value observed on (reset date - reference lag) + spread. All arithmetic is exact Decimal."),
            "calculation_fingerprint": ledger["calculation_fingerprint"],
            "benchmark_points_used": ledger["benchmark_points_used"],
            "per_instalment_rate_segments": [{"instalment_number": r["instalment_number"], "segments": r["segments"]} for r in ledger["rows"]]}},
        {"number": 9, "title": "Financial impact", "content": impact},
        {"number": 10, "title": "Missing evidence", "content": {"items": [{k: v for k, v in m.items() if k != "request"} for m in missing]}},
        {"number": 11, "title": "RBI and other references (only as supplied by the user)", "content": {
            "statement": ("LedgerTwin does not contain or assert RBI circulars or regulatory clauses. The references below are the "
                          "source references the user supplied with the benchmark history used in this report; they have not been "
                          "independently verified by LedgerTwin."),
            "benchmark_name": terms_rec.benchmark_name,
            "references_used_in_calculation": [{"effective_date": d, "rate_percent": r, "source_reference": s} for d, r, s in sorted(used)],
            "all_loaded_points": [{"effective_date": b.effective_date.isoformat(), "rate_percent": f(b.rate_percent),
                                   "source_reference": b.source_reference, "import_batch_id": b.import_batch_id} for b in bench]}},
        {"number": 12, "title": "Recommended questions for the lender", "content": {"questions": _questions(ver, att, missing, pay)}},
    ]
    body = {
        "contract_id": contract_id,
        "inputs": {"floating_run_id": flr.run_id, "rate_verification_run_id": ver["run_id"],
                   "fault_attribution_run_id": att["run_id"] if att else None, "rate_terms_version": terms_rec.version},
        "disclaimer": DISCLAIMER, "sections": sections,
    }
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    return body | {"content_sha256": digest}


def _render(obj) -> str:
    e = html.escape
    if isinstance(obj, dict):
        return "<table>" + "".join(f"<tr><th>{e(str(k))}</th><td>{_render(v)}</td></tr>" for k, v in obj.items()) + "</table>"
    if isinstance(obj, list):
        if not obj:
            return "<em>none</em>"
        if all(isinstance(x, dict) and all(not isinstance(v, (dict, list)) for v in x.values()) for x in obj):
            cols = list(dict.fromkeys(k for x in obj for k in x))
            head = "".join(f"<th>{e(str(c))}</th>" for c in cols)
            rows = "".join("<tr>" + "".join(f"<td>{e('' if x.get(c) is None else str(x.get(c)))}</td>" for c in cols) + "</tr>" for x in obj)
            return f"<table class='grid'><tr>{head}</tr>{rows}</table>"
        return "<ul>" + "".join(f"<li>{_render(x)}</li>" for x in obj) + "</ul>"
    return e("" if obj is None else str(obj))


def render_html(report: dict, report_id: str, generated_at: str) -> str:
    e = html.escape
    toc = "".join(f"<li><a href='#s{s['number']}'>{s['number']}. {e(s['title'])}</a></li>" for s in report["sections"])
    secs = "".join(f"<h2 id='s{s['number']}'>{s['number']}. {e(s['title'])}</h2>{_render(s['content'])}" for s in report["sections"])
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>LedgerTwin audit report " + e(report_id) + "</title>"
        "<style>body{font-family:'Times New Roman',serif;max-width:1000px;margin:2rem auto;padding:0 1rem;color:#111}"
        "table{border-collapse:collapse;margin:.4rem 0;width:100%;font-size:.85rem}th,td{border:1px solid #bbb;padding:3px 6px;"
        "text-align:left;vertical-align:top}th{background:#eef2f5}.grid th{background:#dde5ea}h1,h2{color:#1f2d3a}"
        ".warn{border:1px solid #b08;padding:.6rem;background:#fdf3f8}@media print{h2{page-break-before:auto}}</style></head><body>"
        f"<h1>LedgerTwin: Floating-Rate Loan Verification Report</h1><p>Contract {e(report['contract_id'])} · report {e(report_id)} · "
        f"generated {e(generated_at)} · SHA-256 {e(report['content_sha256'])}</p>"
        f"<p class='warn'><strong>Important.</strong> {e(report['disclaimer'])}</p><ol>{toc}</ol>{secs}</body></html>")
