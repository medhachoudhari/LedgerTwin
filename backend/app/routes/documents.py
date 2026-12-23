"""Endpoints: contract document upload, source viewing, proposal review and hand-off to the rate terms."""

import json
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.core.exceptions import ResourceNotFoundError
from app.database.session import get_db
from app.models.auth import UserRecord
from app.routes.deps import get_optional_user
from app.schemas.rate_terms import terms_response
from app.services.documents.service import DocumentService
from app.services.rate_terms.service import missing_terms

contract_documents_router = APIRouter(prefix="/contracts", tags=["Contract Documents"])
documents_router = APIRouter(prefix="/documents", tags=["Contract Documents"])


def _actor(user: UserRecord | None) -> str:
    return user.email if user else "unauthenticated (auth not enforced)"


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["ACCEPT", "REJECT"]
    value: str | None = None


@contract_documents_router.post("/{contract_id}/documents", status_code=status.HTTP_201_CREATED,
                                summary="Upload a loan agreement, KFS, sanction letter or reset notice (text-layer or scanned PDF, or .txt)")
async def upload_document(contract_id: str, file: UploadFile = File(...), doc_type: str = Form(...),
                          require_ocr: bool = Form(False),
                          db: Session = Depends(get_db), user: UserRecord | None = Depends(get_optional_user)) -> dict:
    svc = DocumentService(db)
    data = await file.read(10 * 1024 * 1024 + 1)
    rec = svc.upload(contract_id, file.filename or "document", data, doc_type, _actor(user), require_ocr=require_ocr)
    return svc.detail(rec)


@contract_documents_router.get("/{contract_id}/documents", summary="Documents uploaded for a contract")
def list_documents(contract_id: str, db: Session = Depends(get_db)) -> dict:
    svc = DocumentService(db)
    docs = svc.list_for_contract(contract_id)
    return {"contract_id": contract_id, "total": len(docs), "documents": [svc.meta(d) for d in docs]}


@contract_documents_router.post("/{contract_id}/rate-terms/from-documents", status_code=status.HTTP_201_CREATED,
                                summary="Create a DRAFT rate-terms version from ACCEPTED proposals (still needs confirming)")
def apply_to_terms(contract_id: str, db: Session = Depends(get_db), user: UserRecord | None = Depends(get_optional_user)) -> dict:
    rec, applied = DocumentService(db).apply_to_rate_terms(contract_id, _actor(user))
    return {**terms_response(rec, missing_terms(rec)), "applied_from_documents": applied}


@documents_router.get("/{document_id}", summary="Document metadata with proposed terms and their source quotes")
def get_document(document_id: str, db: Session = Depends(get_db)) -> dict:
    svc = DocumentService(db)
    return svc.detail(svc.get(document_id))


@documents_router.get("/{document_id}/text", summary="Extracted text by page (for viewing a proposal's source)")
def document_text(document_id: str, db: Session = Depends(get_db)) -> dict:
    doc = DocumentService(db).get(document_id)
    return {"document_id": doc.document_id, "pages": [{"page": i, "text": t} for i, t in enumerate(json.loads(doc.pages_json), 1)]}


@documents_router.get("/{document_id}/file", summary="Download the original uploaded file")
def document_file(document_id: str, db: Session = Depends(get_db)) -> Response:
    doc = DocumentService(db).get(document_id)
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in doc.filename)
    return Response(doc.content, media_type=doc.content_type,
                    headers={"Content-Disposition": f'attachment; filename="{safe}"', "X-Content-Type-Options": "nosniff"})


@documents_router.post("/extractions/{extraction_id}/decision", summary="Accept (optionally with a corrected value) or reject a proposed term")
def decide(extraction_id: str, payload: DecisionRequest, db: Session = Depends(get_db),
           user: UserRecord | None = Depends(get_optional_user)) -> dict:
    svc = DocumentService(db)
    r = svc.decide(extraction_id, payload.action, payload.value, _actor(user))
    return {"extraction_id": r.extraction_id, "term": r.term, "decision": r.decision, "value": r.user_value or r.value,
            "decided_by": r.decided_by, "decided_at": r.decided_at.isoformat() if r.decided_at else None}
