"""Document upload, term proposals, review decisions and hand-off to the rate-terms draft."""

import hashlib
import json
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ContractValidationError, ResourceNotFoundError
from app.models.documents import ContractDocumentRecord, DocumentExtractionRecord
from app.services.documents.extraction import (
    INFORMATIONAL, RATE_TERMS, TERM_LABELS, conflicting_terms, extract_candidates, normalize_user_value, Candidate)
from app.services.documents.text import OCR_LOW_CONFIDENCE_THRESHOLD, extract_text
from app.services.rate_terms.service import RateTermsService

DOC_TYPES = ("LOAN_AGREEMENT", "KEY_FACT_STATEMENT", "SANCTION_LETTER", "RESET_NOTICE", "OTHER")
EXTRACTED_TYPES = ("LOAN_AGREEMENT", "KEY_FACT_STATEMENT", "SANCTION_LETTER")


class DocumentService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.terms = RateTermsService(db)

    # ----- upload -----
    def upload(
        self,
        contract_id: str,
        filename: str,
        data: bytes,
        doc_type: str,
        user: str | None,
        *,
        require_ocr: bool = False,
    ) -> ContractDocumentRecord:
        contract = self.terms.contract(contract_id)
        if doc_type not in DOC_TYPES:
            raise ContractValidationError("Unknown document type.", error_code="DOCUMENT_TYPE_INVALID", details={"allowed": list(DOC_TYPES)})
        safe_name = (filename or "document").replace("\\", "/").rsplit("/", 1)[-1][:255]
        text = extract_text(safe_name, data, raise_on_ocr_unavailable=require_ocr)
        sha = hashlib.sha256(data).hexdigest()
        dup = self.db.scalar(select(ContractDocumentRecord).where(
            ContractDocumentRecord.loan_contract_id == contract.id, ContractDocumentRecord.sha256 == sha))
        if dup is not None:
            raise ContractValidationError("This exact file was already uploaded for this contract.",
                                          error_code="DOCUMENT_ALREADY_UPLOADED", details={"document_id": dup.document_id})

        cands = extract_candidates(text.pages) if (text.has_text and doc_type in EXTRACTED_TYPES) else []
        conflicts = conflicting_terms(cands)
        low_conf = text.ocr_confidence is not None and text.ocr_confidence < OCR_LOW_CONFIDENCE_THRESHOLD
        doc_review_status = (
            "REVIEW_REQUIRED"
            if (text.extraction_method == "ocr" or low_conf or bool(conflicts))
            else ("NOT_REQUIRED" if not text.has_text else "READY")
        )

        rec = ContractDocumentRecord(
            document_id=f"DOC-{uuid.uuid4().hex[:12].upper()}", loan_contract_id=contract.id, doc_type=doc_type, filename=safe_name,
            content_type=text.content_type, size_bytes=len(data), sha256=sha, page_count=len(text.pages),
            text_status="TEXT_EXTRACTED" if text.has_text else "NO_TEXT_LAYER",
            extraction_method=text.extraction_method,
            ocr_confidence=text.ocr_confidence,
            ocr_status=text.ocr_status,
            review_status=doc_review_status,
            pages_json=json.dumps(text.pages),
            content=data, uploaded_by=user)
        self.db.add(rec)
        self.db.flush()
        for c in cands:
            c_review = (
                "REVIEW_REQUIRED"
                if (text.extraction_method == "ocr" or low_conf or c.term in conflicts or c.note is not None)
                else "READY"
            )
            self.db.add(self._row(rec.id, c, review_status=c_review))
        self.db.commit()
        self.db.refresh(rec)
        return rec

    @staticmethod
    def _row(doc_pk: int, c: Candidate, *, review_status: str = "REVIEW_REQUIRED") -> DocumentExtractionRecord:
        return DocumentExtractionRecord(
            extraction_id=f"EXT-{uuid.uuid4().hex[:12].upper()}", document_pk=doc_pk, term=c.term, pattern_id=c.pattern_id,
            raw_match=c.raw_match, value=c.value, normalized=c.normalized, page=c.page, char_start=c.char_start, char_end=c.char_end,
            clause=c.clause, context=c.context, note=c.note, applies_to_rate_terms=c.applies_to_rate_terms,
            review_status=review_status)

    # ----- reads -----
    def get(self, document_id: str) -> ContractDocumentRecord:
        rec = self.db.scalar(select(ContractDocumentRecord).where(ContractDocumentRecord.document_id == document_id))
        if rec is None:
            raise ResourceNotFoundError(f"Document '{document_id}' was not found.", details={"document_id": document_id})
        return rec

    def list_for_contract(self, contract_id: str) -> list[ContractDocumentRecord]:
        c = self.terms.contract(contract_id)
        return list(self.db.scalars(select(ContractDocumentRecord).where(
            ContractDocumentRecord.loan_contract_id == c.id).order_by(ContractDocumentRecord.id)))

    def extractions(self, doc: ContractDocumentRecord) -> list[DocumentExtractionRecord]:
        return list(self.db.scalars(select(DocumentExtractionRecord).where(
            DocumentExtractionRecord.document_pk == doc.id).order_by(DocumentExtractionRecord.page, DocumentExtractionRecord.char_start)))

    def contract_extractions(self, contract_pk: int) -> list[DocumentExtractionRecord]:
        return list(self.db.scalars(select(DocumentExtractionRecord).join(
            ContractDocumentRecord, ContractDocumentRecord.id == DocumentExtractionRecord.document_pk).where(
            ContractDocumentRecord.loan_contract_id == contract_pk)))

    def meta(self, doc: ContractDocumentRecord) -> dict:
        n = len(self.extractions(doc))
        ocr_conf_str = format(doc.ocr_confidence, "f") if doc.ocr_confidence is not None else None
        if doc.text_status == "TEXT_EXTRACTED":
            if doc.doc_type not in EXTRACTED_TYPES:
                parsing = "Stored as evidence only; this document type is not parsed for terms."
            elif doc.extraction_method == "ocr":
                parsing = (
                    f"Extracted via OCR (confidence: {ocr_conf_str}%). "
                    "All proposed terms are marked REVIEW_REQUIRED — verify against the scanned PDF before accepting."
                    if ocr_conf_str is not None
                    else "Extracted via OCR. All proposed terms are marked REVIEW_REQUIRED — verify against the scanned PDF."
                )
            else:
                parsing = "Terms proposed for review."
        elif doc.ocr_status == "OCR_UNAVAILABLE":
            parsing = (
                "No text layer found (scanned PDF). OCR fallback is unavailable in this environment "
                "(OCR_UNAVAILABLE: system Tesseract not installed); enter terms manually."
            )
        else:
            parsing = "No text layer found and OCR detected no readable text on the scanned pages; enter terms manually."

        return {
            "document_id": doc.document_id,
            "doc_type": doc.doc_type,
            "filename": doc.filename,
            "content_type": doc.content_type,
            "size_bytes": doc.size_bytes,
            "sha256": doc.sha256,
            "page_count": doc.page_count,
            "text_status": doc.text_status,
            "extraction_method": doc.extraction_method,
            "ocr_confidence": ocr_conf_str,
            "ocr_status": doc.ocr_status,
            "review_status": doc.review_status,
            "uploaded_by": doc.uploaded_by,
            "uploaded_at": doc.uploaded_at.isoformat(),
            "proposed_terms": n,
            "parsing": parsing,
        }

    def detail(self, doc: ContractDocumentRecord) -> dict:
        contract = self.terms.contract_by_pk(doc.loan_contract_id)
        rows = self.extractions(doc)
        cands = [Candidate(r.term, r.pattern_id, r.raw_match, r.value, r.normalized, r.page, r.char_start, r.char_end, r.clause, r.context, r.note) for r in rows]
        conflicts = conflicting_terms(cands)
        found = {r.term for r in rows}
        out = []
        for r in rows:
            match = None
            if r.term == "principal":
                match = Decimal(r.normalized) == contract.principal_amount
            elif r.term == "tenure_months":
                match = int(r.normalized) == contract.tenure_months
            out.append({
                "extraction_id": r.extraction_id, "term": r.term, "label": TERM_LABELS.get(r.term, r.term), "value": r.value,
                "normalized": r.normalized, "page": r.page, "clause": r.clause, "quote": r.raw_match, "context": r.context,
                "char_start": r.char_start, "char_end": r.char_end, "note": r.note, "applies_to_rate_terms": r.applies_to_rate_terms,
                "review_status": r.review_status,
                "conflicts_with_other_values": r.term in conflicts, "matches_contract_record": match,
                "decision": r.decision, "user_value": r.user_value, "decided_by": r.decided_by,
                "decided_at": r.decided_at.isoformat() if r.decided_at else None})
        return {**self.meta(doc), "proposals": out, "conflicts": conflicts,
                "not_found_in_this_document": [t for t in (*RATE_TERMS, *INFORMATIONAL[:4]) if t not in found] if doc.doc_type in EXTRACTED_TYPES and doc.text_status == "TEXT_EXTRACTED" else [],
                "disclaimer": "Proposals are pattern matches on the document text, shown with the exact quote. Check each against the original before accepting."}

    # ----- review -----
    def decide(self, extraction_id: str, action: str, value: str | None, user: str | None) -> DocumentExtractionRecord:
        r = self.db.scalar(select(DocumentExtractionRecord).where(DocumentExtractionRecord.extraction_id == extraction_id))
        if r is None:
            raise ResourceNotFoundError(f"Extraction '{extraction_id}' was not found.", details={"extraction_id": extraction_id})
        if action == "REJECT":
            r.decision, r.user_value, r.user_normalized = "REJECTED", None, None
        elif action == "ACCEPT":
            if value is not None and value.strip() and value.strip() != r.value:
                disp, norm = normalize_user_value(r.term, value)
                r.user_value, r.user_normalized = disp, norm
            else:
                r.user_value = r.user_normalized = None
            r.decision = "ACCEPTED"
        else:
            raise ContractValidationError("action must be ACCEPT or REJECT.", error_code="EXTRACTION_ACTION_INVALID")
        r.decided_by, r.decided_at = user, datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(r)
        return r

    def apply_to_rate_terms(self, contract_id: str, user: str | None):
        contract = self.terms.contract(contract_id)
        accepted = [r for r in self.contract_extractions(contract.id) if r.decision == "ACCEPTED" and r.applies_to_rate_terms]
        if not accepted:
            raise ContractValidationError("No accepted proposals apply to the rate terms. Accept at least one first.", error_code="NO_ACCEPTED_PROPOSALS")
        by_term: dict[str, list[DocumentExtractionRecord]] = {}
        for r in accepted:
            by_term.setdefault(r.term, []).append(r)
        conflicts = {t: sorted({(x.user_normalized or x.normalized) for x in xs}) for t, xs in by_term.items()
                     if len({(x.user_normalized or x.normalized) for x in xs}) > 1}
        if conflicts:
            raise ContractValidationError("Accepted proposals disagree on a term; reject all but one value per term.",
                                          error_code="CONFLICTING_ACCEPTED_VALUES", details={"conflicts": conflicts})
        latest = self.terms.latest(contract_id)
        values = {k: getattr(latest, k) if latest else None for k in (
            "benchmark_name", "spread", "day_count", "reset_frequency_months", "first_reset_date", "reference_lag_days",
            "reset_effect", "initial_rate_basis", "initial_rate")}
        sources = json.loads(latest.term_sources_json) if latest else {}
        docs = {d.id: d for d in self.list_for_contract(contract_id)}
        applied = []
        for term, xs in by_term.items():
            x = xs[0]
            norm = x.user_normalized or x.normalized
            if term == "spread":
                values["spread"] = Decimal(norm)
            elif term == "reset_frequency_months":
                values[term] = int(norm)
            elif term == "first_reset_date":
                values[term] = date.fromisoformat(norm)
            else:
                values[term] = norm
            doc = docs[x.document_pk]
            sources[term] = {"document": doc.filename, "document_id": doc.document_id, "page": x.page,
                             **({"clause": x.clause} if x.clause else {}), "quote": x.raw_match[:1000]}
            applied.append({"term": term, "value": x.user_value or x.value, "extraction_id": x.extraction_id})
        rec = self.terms.save_draft(contract_id, values, sources, user)
        return rec, applied
