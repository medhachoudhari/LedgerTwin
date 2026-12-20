"""Endpoints: financial impact analysis and the downloadable floating-rate audit report."""

import json
import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ResourceNotFoundError
from app.database.session import get_db
from app.models.auth import UserRecord
from app.models.rate_terms import (
    AttributionRunRecord, FloatingAuditReportRecord, RateVerificationRunRecord)
from app.routes.deps import get_optional_user
from app.services.audit_report.service import build_report, render_html
from app.services.impact.service import build_impact
from app.services.rate_terms.service import RateTermsService

router = APIRouter(prefix="/contracts", tags=["Impact & Audit Report (floating rate)"])


@router.get("/{contract_id}/financial-impact", summary="Verified vs estimated financial impact from the latest runs")
def financial_impact(contract_id: str, db: Session = Depends(get_db)) -> dict:
    c = RateTermsService(db).contract(contract_id)
    ver = db.scalar(select(RateVerificationRunRecord).where(
        RateVerificationRunRecord.loan_contract_id == c.id).order_by(RateVerificationRunRecord.id.desc()))
    if ver is None:
        raise ResourceNotFoundError("Run a rate verification first.", details={"contract_id": contract_id})
    att = db.scalar(select(AttributionRunRecord).where(
        AttributionRunRecord.loan_contract_id == c.id).order_by(AttributionRunRecord.id.desc()))
    return {"contract_id": contract_id, "rate_verification_run_id": ver.run_id,
            "fault_attribution_run_id": att.run_id if att else None,
            **build_impact(json.loads(ver.result_json), json.loads(att.result_json) if att else None)}


@router.post("/{contract_id}/floating-audit-report", status_code=status.HTTP_201_CREATED,
             summary="Generate and store a hashed 12-section audit report from the latest runs")
def generate_report(contract_id: str, db: Session = Depends(get_db),
                    user: UserRecord | None = Depends(get_optional_user)) -> dict:
    c = RateTermsService(db).contract(contract_id)
    actor = user.email if user else "unauthenticated (auth not enforced)"
    report = build_report(db, contract_id, actor)
    report_id = f"FAR-{uuid.uuid4().hex[:12].upper()}"
    rec = FloatingAuditReportRecord(report_id=report_id, loan_contract_id=c.id, generated_by=actor,
                                    content_sha256=report["content_sha256"], result_json=json.dumps(report))
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return {"report_id": report_id, "generated_at": rec.generated_at.isoformat(), "generated_by": actor, **report}


def _record(db: Session, contract_id: str, report_id: str | None) -> FloatingAuditReportRecord:
    c = RateTermsService(db).contract(contract_id)
    q = select(FloatingAuditReportRecord).where(FloatingAuditReportRecord.loan_contract_id == c.id)
    q = q.where(FloatingAuditReportRecord.report_id == report_id) if report_id else q.order_by(FloatingAuditReportRecord.id.desc())
    rec = db.scalar(q)
    if rec is None:
        raise ResourceNotFoundError("No audit report found.", details={"contract_id": contract_id, "report_id": report_id})
    return rec


@router.get("/{contract_id}/floating-audit-report", summary="Download a stored audit report (latest, or by report_id) as JSON or HTML")
def download_report(contract_id: str, report_id: str | None = None,
                    format: str = Query(default="json", pattern="^(json|html)$"),
                    db: Session = Depends(get_db)) -> Response:
    rec = _record(db, contract_id, report_id)
    report = json.loads(rec.result_json)
    stamp = rec.generated_at.isoformat()
    if format == "html":
        return Response(render_html(report, rec.report_id, stamp), media_type="text/html; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{rec.report_id}.html"'})
    payload = {"report_id": rec.report_id, "generated_at": stamp, "generated_by": rec.generated_by, **report}
    return Response(json.dumps(payload, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{rec.report_id}.json"'})
