"""Contract document upload, deterministic term proposals with provenance, and the review-before-use workflow.

All documents here are SYNTHETIC. Extraction is pattern matching on English text; these tests show it finds what
the patterns describe, quotes exactly where it found it, and proposes nothing that is not in the text.
"""

import io
import re
from decimal import Decimal

import pytest

from app.core.exceptions import ContractValidationError
from app.services.documents.extraction import conflicting_terms, extract_candidates, normalize_user_value
from app.services.documents.text import extract_text

LETTER = """SANCTION LETTER (SYNTHETIC SAMPLE)
1. Facility
1.1 Sanctioned amount: Rs. 50,00,000.00 for a tenure of 20 years. EMI of Rs. 41,822 payable monthly.
2. Interest
2.1 The rate of interest is linked to the RBI Repo Rate plus a spread of 2.75% per annum.
2.2 The rate shall be reset quarterly. The first reset will be effective on 01/07/2025. On each reset the EMI will be revised and the tenure remains unchanged.
2.3 Interest shall be calculated on the basis of actual number of days elapsed over a year of 365 days.
3. Charges
3.1 Processing fee of 0.50% of the loan amount. Penal charges of 2% p.a.
"""

CID = "SYN-DOC-1"
CONTRACT = {
    "contract_id": CID, "principal_amount": "5000000.00", "annual_interest_rate": "0.0925", "tenure_months": 240,
    "disbursement_date": "2025-04-01", "first_payment_date": "2025-05-01", "payment_frequency": "MONTHLY", "currency": "INR",
    "day_count_convention": "EQUAL_MONTHLY", "rounding_policy": {"rounding_mode": "ROUND_HALF_UP", "monetary_precision": 2},
    "payment_allocation_order": "FEES_INTEREST_PRINCIPAL", "applicable_fees": [],
}


def make_pdf(pages: list[list[str]]) -> bytes:
    """Smallest valid text-layer PDF (Helvetica, ASCII), built by hand so no PDF-writing dependency is needed."""
    objs: list[bytes] = []
    n_pages = len(pages)
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n_pages))
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode())
    font_id = 3 + 2 * n_pages
    for i, lines in enumerate(pages):
        body = "BT /F1 10 Tf 40 780 Td 14 TL " + " ".join(
            "(" + ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") ' " for ln in lines) + "ET"
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {4 + 2 * i} 0 R /Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode())
        objs.append(f"<< /Length {len(body)} >>\nstream\n{body}\nendstream".encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


# ---------- pure extraction ----------

def by_term(cands):
    d = {}
    for c in cands:
        d.setdefault(c.term, []).append(c)
    return d


def test_proposals_found_with_page_clause_and_exact_quote():
    cands = extract_candidates([LETTER])
    t = by_term(cands)
    assert t["principal"][0].value == "5000000.00" and t["principal"][0].clause == "1.1"
    assert t["tenure_months"][0].value == "240" and "years" in t["tenure_months"][0].note.lower()
    assert t["spread"][0].value == "2.75" and t["spread"][0].normalized == "0.0275" and t["spread"][0].clause == "2.1"
    assert t["reset_frequency_months"][0].value == "3"
    assert t["first_reset_date"][0].value == "2025-07-01" and "DD/MM/YYYY" in t["first_reset_date"][0].note
    assert t["day_count"][0].value == "ACT_365" and t["reset_effect"][0].value == "RECALC_EMI"
    assert t["benchmark_name"][0].raw_match == "RBI Repo Rate"
    assert {c.value for c in t["charge"]} == {"processing fee: 0.50%", "penal charges: 2%"}
    assert "interest_rate" not in t  # the only percentage near "rate of interest" is the spread, which must not be mislabelled
    for c in cands:  # provenance: the quote is exactly the text at the recorded position
        assert re.sub(r"\s+", " ", LETTER[c.char_start:c.char_end]).strip() == c.raw_match
        assert c.page == 1 and c.raw_match in c.context


def test_page_numbers_follow_the_pages_supplied():
    cands = extract_candidates(["Cover page only.", "2.1 The spread of 1.50% applies."])
    assert [(c.term, c.page) for c in cands] == [("spread", 2)]


def test_nothing_is_proposed_when_the_text_does_not_say_it():
    assert extract_candidates(["This letter confirms receipt of your application and thanks you for your interest."]) == []


def test_disagreeing_values_are_flagged_not_resolved():
    cands = extract_candidates(["2.1 A spread of 2.75% applies.", "9.4 Annexure: spread of 3.00% applies."])
    assert conflicting_terms(cands) == {"spread": ["0.0275", "0.03"]}


def test_user_values_are_validated():
    assert normalize_user_value("spread", "3.00") == ("3.00", "0.03")
    assert normalize_user_value("first_reset_date", "2025-07-01")[1] == "2025-07-01"
    for term, bad in (("spread", "2,75"), ("spread", "99"), ("reset_frequency_months", "0"), ("first_reset_date", "01/07/2025"),
                      ("day_count", "ACT/365"), ("reset_effect", "maybe"), ("benchmark_name", " ")):
        with pytest.raises(ContractValidationError) as e:
            normalize_user_value(term, bad)
        assert e.value.error_code == "EXTRACTION_VALUE_INVALID"


# ---------- text extraction ----------

def test_text_and_pdf_are_read_and_pages_preserved():
    assert extract_text("a.txt", b"hello").pages == ["hello"]
    pdf = extract_text("a.pdf", make_pdf([["1.1 Sanctioned amount: Rs. 100000.", "Page one."], ["2.1 A spread of 1.50% applies."]]))
    assert len(pdf.pages) == 2 and "spread of 1.50%" in pdf.pages[1] and pdf.has_text
    cands = extract_candidates(pdf.pages)
    assert {(c.term, c.page) for c in cands} == {("principal", 1), ("spread", 2)}


def test_pdf_without_text_layer_is_reported_not_guessed():
    t = extract_text("scan.pdf", make_pdf([[""]]))
    assert not t.has_text


@pytest.mark.parametrize(
    "name,data,code",
    [
        ("a.txt", b"", "DOCUMENT_INVALID"),
        ("a.docx", b"x", "DOCUMENT_TYPE_UNSUPPORTED"),
        ("a.txt", b"\xff\xfe\x00bad", "DOCUMENT_INVALID"),
        ("a.pdf", b"not a pdf", "DOCUMENT_INVALID"),
        ("a.pdf", b"%PDF-1.4\ntruncated", "DOCUMENT_UNREADABLE"),
        ("a.txt", b"x" * (10 * 1024 * 1024 + 1), "DOCUMENT_TOO_LARGE"),
    ],
    ids=[
        "empty-txt",
        "unsupported-docx",
        "invalid-utf8-txt",
        "fake-pdf",
        "truncated-pdf",
        "oversized-10mb-txt",
    ],
)
def test_bad_files_are_refused_with_a_reason(name, data, code):
    with pytest.raises(ContractValidationError) as e:
        extract_text(name, data)
    assert e.value.error_code == code


# ---------- API workflow ----------

def up(client, name, data, doc_type="SANCTION_LETTER", cid=CID):
    return client.post(f"/api/v1/contracts/{cid}/documents", data={"doc_type": doc_type}, files={"file": (name, io.BytesIO(data), "application/octet-stream")})


@pytest.fixture
def c(client):
    assert client.post("/api/v1/contracts", json=CONTRACT).status_code == 201
    return client


def pick(doc, term):
    return next(p for p in doc["proposals"] if p["term"] == term)


def test_upload_lists_proposals_with_sources_and_keeps_original(c):
    r = up(c, "sanction.txt", LETTER.encode())
    assert r.status_code == 201
    doc = r.json()
    assert doc["text_status"] == "TEXT_EXTRACTED" and doc["proposed_terms"] == len(doc["proposals"]) > 0
    sp = pick(doc, "spread")
    assert sp["page"] == 1 and sp["clause"] == "2.1" and sp["quote"] == "spread of 2.75%" and sp["decision"] == "PENDING"
    assert "interest_rate" not in {p["term"] for p in doc["proposals"]}
    assert "reference_lag_days" not in {p["term"] for p in doc["proposals"]}
    assert c.get(f"/api/v1/documents/{doc['document_id']}/file").content == LETTER.encode()
    assert "attachment" in c.get(f"/api/v1/documents/{doc['document_id']}/file").headers["content-disposition"]
    assert "spread of 2.75%" in c.get(f"/api/v1/documents/{doc['document_id']}/text").json()["pages"][0]["text"]
    assert c.get(f"/api/v1/contracts/{CID}/documents").json()["total"] == 1
    assert up(c, "again.txt", LETTER.encode()).json()["error_code"] == "DOCUMENT_ALREADY_UPLOADED"


def test_informational_terms_are_compared_with_the_contract_record_not_applied(c):
    doc = up(c, "s.txt", LETTER.encode()).json()
    assert pick(doc, "principal")["matches_contract_record"] is True and pick(doc, "tenure_months")["matches_contract_record"] is True
    other = {**CONTRACT, "contract_id": "SYN-DOC-2", "principal_amount": "100000.00", "tenure_months": 12}
    c.post("/api/v1/contracts", json=other)
    d2 = up(c, "s.txt", LETTER.encode(), cid="SYN-DOC-2").json()
    assert pick(d2, "principal")["matches_contract_record"] is False and pick(d2, "tenure_months")["matches_contract_record"] is False


def test_nothing_reaches_the_rate_terms_until_a_person_accepts(c):
    up(c, "s.txt", LETTER.encode())
    assert c.get(f"/api/v1/contracts/{CID}/rate-terms").status_code == 404
    r = c.post(f"/api/v1/contracts/{CID}/rate-terms/from-documents")
    assert r.status_code == 422 and r.json()["error_code"] == "NO_ACCEPTED_PROPOSALS"
    assert c.get(f"/api/v1/contracts/{CID}/rate-terms").status_code == 404


def test_accept_edit_reject_then_apply_creates_unconfirmed_draft_with_provenance(c):
    doc = up(c, "s.txt", LETTER.encode()).json()
    d = lambda term, **kw: c.post(f"/api/v1/documents/extractions/{pick(doc, term)['extraction_id']}/decision", json=kw)  # noqa: E731
    assert d("spread", action="ACCEPT", value="2.80").json()["value"] == "2.80"
    assert d("reset_frequency_months", action="ACCEPT").json()["decision"] == "ACCEPTED"
    assert d("day_count", action="ACCEPT").status_code == 200
    assert d("benchmark_name", action="ACCEPT", value="TEST").status_code == 200
    assert d("first_reset_date", action="REJECT").json()["decision"] == "REJECTED"
    r = c.post(f"/api/v1/contracts/{CID}/rate-terms/from-documents")
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["status"] == "DRAFT" and Decimal(t["spread"]) == Decimal("0.028")
    assert t["benchmark_name"] == "TEST" and t["reset_frequency_months"] == 3 and t["day_count"] == "ACT_365"
    assert t["first_reset_date"] is None and "first_reset_date" in t["missing_terms"] and t["ready_to_confirm"] is False
    src = t["term_sources"]["spread"]
    assert src["document"] == "s.txt" and src["page"] == 1 and src["clause"] == "2.1" and src["quote"] == "spread of 2.75%"
    assert c.post(f"/api/v1/contracts/{CID}/rate-terms/confirm").json()["error_code"] == "RATE_TERMS_INCOMPLETE"
    assert {a["term"] for a in r.json()["applied_from_documents"]} == {"spread", "reset_frequency_months", "day_count", "benchmark_name"}


def test_accepted_values_that_disagree_are_refused(c):
    doc = up(c, "s.txt", ("2.1 A spread of 2.75% applies.\n" + "9.9 Annexure: spread of 3.00% applies.\n").encode()).json()
    for p in doc["proposals"]:
        c.post(f"/api/v1/documents/extractions/{p['extraction_id']}/decision", json={"action": "ACCEPT"})
    assert doc["conflicts"]["spread"] and all(p["conflicts_with_other_values"] for p in doc["proposals"])
    r = c.post(f"/api/v1/contracts/{CID}/rate-terms/from-documents")
    assert r.status_code == 422 and r.json()["error_code"] == "CONFLICTING_ACCEPTED_VALUES"


def test_extracted_terms_can_complete_the_full_calculation_path(c):
    c.post("/api/v1/benchmarks/import", files={"file": ("b.csv", io.BytesIO(
        b"benchmark_name,effective_date,rate_percent,source_reference\nTEST,2025-01-01,6.50,SYNTHETIC-TEST\n"), "text/csv")})
    doc = up(c, "s.txt", LETTER.encode()).json()
    for term, val in (("spread", None), ("reset_frequency_months", None), ("day_count", None), ("reset_effect", None),
                      ("first_reset_date", None), ("benchmark_name", "TEST")):
        assert c.post(f"/api/v1/documents/extractions/{pick(doc, term)['extraction_id']}/decision", json={"action": "ACCEPT", "value": val}).status_code == 200
    t = c.post(f"/api/v1/contracts/{CID}/rate-terms/from-documents").json()
    assert set(t["missing_terms"]) == {"reference_lag_days", "initial_rate_basis"}  # not in the letter, so NOT assumed
    body = {k: t[k] for k in ("benchmark_name", "day_count", "reset_frequency_months", "first_reset_date", "reset_effect")}
    body |= {"spread": t["spread"], "reference_lag_days": 0, "initial_rate_basis": "BENCHMARK_AT_DISBURSEMENT", "term_sources": t["term_sources"]}
    saved = c.put(f"/api/v1/contracts/{CID}/rate-terms", json=body)
    assert saved.status_code == 201 and saved.json()["missing_terms"] == []
    assert saved.json()["term_sources"]["spread"]["quote"] == "spread of 2.75%"  # provenance survives a manual save
    assert c.post(f"/api/v1/contracts/{CID}/rate-terms/confirm").json()["status"] == "CONFIRMED"
    gen = c.post(f"/api/v1/contracts/{CID}/floating-ledger/generate")
    assert gen.status_code == 201 and gen.json()["rows"][0]["rate_at_period_start"] == "0.0925"  # 6.50 + 2.75


def test_reset_notices_are_stored_but_not_parsed(c):
    r = up(c, "notice.txt", b"Your rate will be reset with a spread of 9.99% from 01/01/2026.", doc_type="RESET_NOTICE").json()
    assert r["proposals"] == [] and "evidence only" in r["parsing"]


def test_scanned_pdf_reports_no_text_layer(c):
    r = up(c, "scan.pdf", make_pdf([[""]])).json()
    assert r["text_status"] == "NO_TEXT_LAYER" and r["proposals"] == [] and "OCR" in r["parsing"]


def test_pdf_upload_end_to_end(c):
    r = up(c, "agreement.pdf", make_pdf([["1.1 Sanctioned amount: Rs. 50,00,000.00 for a tenure of 20 years."], ["2.1 A spread of 2.75% applies."]]), doc_type="LOAN_AGREEMENT").json()
    assert pick(r, "spread")["page"] == 2 and pick(r, "principal")["matches_contract_record"] is True and r["page_count"] == 2


def test_input_errors(c):
    assert up(c, "s.txt", LETTER.encode(), doc_type="NOPE").json()["error_code"] == "DOCUMENT_TYPE_INVALID"
    assert up(c, "s.exe", b"MZ").json()["error_code"] == "DOCUMENT_TYPE_UNSUPPORTED"
    assert up(c, "s.txt", b"x", cid="NOPE").status_code == 404
    doc = up(c, "s.txt", LETTER.encode()).json()
    eid = doc["proposals"][0]["extraction_id"]
    assert c.post(f"/api/v1/documents/extractions/{eid}/decision", json={"action": "MAYBE"}).status_code == 422
    assert c.post("/api/v1/documents/extractions/EXT-NOPE/decision", json={"action": "ACCEPT"}).status_code == 404
    bad = c.post(f"/api/v1/documents/extractions/{pick(doc, 'spread')['extraction_id']}/decision", json={"action": "ACCEPT", "value": "abc"})
    assert bad.status_code == 422 and bad.json()["error_code"] == "EXTRACTION_VALUE_INVALID"
    assert c.get("/api/v1/documents/DOC-NOPE").status_code == 404
