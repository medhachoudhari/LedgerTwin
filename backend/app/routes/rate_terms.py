"""Endpoints: contract rate terms (confirm-before-calculate), persisted floating ledger, rate verification."""

import json
import uuid
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.exceptions import ContractValidationError, ResourceNotFoundError
from app.database.session import get_db
from datetime import date

from app.models.rate_terms import AttributionRunRecord, FloatingLedgerRunRecord, RateVerificationRunRecord
from app.models.transaction import PostedTransactionRecord
from app.models.auth import UserRecord
from app.routes.deps import get_optional_user
from app.schemas.floating import ledger_to_response
from app.schemas.rate_terms import AttributionRequest, RateTermsRequest, RateVerificationRequest, terms_response
from app.services.benchmark.service import BenchmarkService
from app.services.floating.engine import FloatingRateShadowLedgerEngine
from app.services.attribution.engine import attribute
from app.services.rate_terms.service import RateTermsService, missing_terms
from app.services.rate_verification.service import InterestPosting, verify_interest

router = APIRouter(prefix="/contracts", tags=["Rate Terms & Verification"])


def _actor(user: UserRecord | None) -> str:
    return user.email if user else "unauthenticated (auth not enforced)"


def _dec(value: str, name: str) -> Decimal:
    try:
        d = Decimal(value)
    except InvalidOperation as exc:
        raise ContractValidationError(f"{name} must be a decimal string.", error_code="RATE_VERIFICATION_INVALID") from exc
    if not d.is_finite() or d < 0:
        raise ContractValidationError(f"{name} must be a non-negative number.", error_code="RATE_VERIFICATION_INVALID")
    return d


@router.put("/{contract_id}/rate-terms", status_code=status.HTTP_201_CREATED,
            summary="Save floating-rate terms as a new DRAFT version (missing terms are listed, never assumed)")
def save_rate_terms(contract_id: str, payload: RateTermsRequest, db: Session = Depends(get_db),
                    user: UserRecord | None = Depends(get_optional_user)) -> dict:
    svc = RateTermsService(db)
    sources = {k: v.model_dump(exclude_none=True) for k, v in payload.term_sources.items()}
    rec = svc.save_draft(contract_id, payload.values(), sources, _actor(user))
    return terms_response(rec, missing_terms(rec))


@router.get("/{contract_id}/rate-terms", summary="Latest rate-terms version with missing terms and sources")
def get_rate_terms(contract_id: str, db: Session = Depends(get_db)) -> dict:
    rec = RateTermsService(db).latest(contract_id)
    if rec is None:
        raise ResourceNotFoundError("No rate terms saved for this contract.", details={"contract_id": contract_id})
    return terms_response(rec, missing_terms(rec))


@router.get("/{contract_id}/rate-terms/versions", summary="All saved rate-terms versions (audit history)")
def rate_terms_versions(contract_id: str, db: Session = Depends(get_db)) -> dict:
    versions = RateTermsService(db).history(contract_id)
    return {"contract_id": contract_id, "total": len(versions),
            "versions": [terms_response(v, missing_terms(v)) for v in versions]}


@router.post("/{contract_id}/rate-terms/confirm", summary="Confirm the latest rate terms (required before calculation)")
def confirm_rate_terms(contract_id: str, db: Session = Depends(get_db),
                       user: UserRecord | None = Depends(get_optional_user)) -> dict:
    rec = RateTermsService(db).confirm(contract_id, _actor(user))
    return terms_response(rec, missing_terms(rec))


@router.post("/{contract_id}/floating-ledger/generate", status_code=status.HTTP_201_CREATED,
             summary="Generate and persist the independent floating-rate Shadow Ledger from confirmed terms")
def generate_floating_ledger(contract_id: str, db: Session = Depends(get_db)) -> dict:
    svc = RateTermsService(db)
    terms, rate_rec = svc.confirmed_engine_terms(contract_id)
    history = BenchmarkService(db).history(terms.benchmark_name)
    ledger = FloatingRateShadowLedgerEngine().build(terms, history)
    contract = svc.contract(contract_id)
    body = ledger_to_response(ledger)
    run_id = f"FLR-{uuid.uuid4().hex[:12].upper()}"
    db.execute(update(FloatingLedgerRunRecord).where(
        FloatingLedgerRunRecord.loan_contract_id == contract.id).values(is_latest=False))
    db.add(FloatingLedgerRunRecord(
        run_id=run_id, loan_contract_id=contract.id, rate_terms_id=rate_rec.id,
        calculation_fingerprint=ledger.calculation_fingerprint, instalments=ledger.instalments,
        cleared=ledger.cleared, total_interest=ledger.total_interest, result_json=json.dumps(body), is_latest=True))
    db.commit()
    return {"run_id": run_id, "rate_terms_version": rate_rec.version, **body}


def _latest_floating(db: Session, contract_id: str) -> FloatingLedgerRunRecord:
    c = RateTermsService(db).contract(contract_id)
    run = db.scalar(select(FloatingLedgerRunRecord).where(
        FloatingLedgerRunRecord.loan_contract_id == c.id, FloatingLedgerRunRecord.is_latest.is_(True)))
    if run is None:
        raise ResourceNotFoundError("No floating-rate Shadow Ledger has been generated.", details={"contract_id": contract_id})
    return run


@router.get("/{contract_id}/floating-ledger", summary="Latest persisted floating-rate Shadow Ledger run")
def latest_floating_ledger(contract_id: str, db: Session = Depends(get_db)) -> dict:
    run = _latest_floating(db, contract_id)
    return {"run_id": run.run_id, "generated_at": run.generated_at.isoformat(), **json.loads(run.result_json)}


@router.post("/{contract_id}/rate-verification", status_code=status.HTTP_201_CREATED,
             summary="Compare lender-charged interest with the contract-based expectation")
def run_rate_verification(contract_id: str, payload: RateVerificationRequest, db: Session = Depends(get_db)) -> dict:
    svc = RateTermsService(db)
    contract = svc.contract(contract_id)
    if payload.as_of_date < contract.disbursement_date:
        raise ContractValidationError("as_of_date cannot precede disbursement_date.", error_code="INVALID_AS_OF_DATE")
    run = _latest_floating(db, contract_id)
    terms, _ = svc.confirmed_engine_terms(contract_id)
    ledger = FloatingRateShadowLedgerEngine().build(terms, BenchmarkService(db).history(terms.benchmark_name))
    warnings = []
    if ledger.calculation_fingerprint != run.calculation_fingerprint:
        warnings.append("The stored floating-ledger run no longer matches the current terms or benchmark history; "
                        "verification used a fresh calculation. Regenerate the ledger to record it.")
    q = select(PostedTransactionRecord).where(
        PostedTransactionRecord.loan_contract_id == contract.id,
        PostedTransactionRecord.transaction_type == "INTEREST_CHARGE")
    if payload.ingestion_batch_id:
        q = q.where(PostedTransactionRecord.ingestion_batch_id == payload.ingestion_batch_id)
    postings = [InterestPosting(
        t.transaction_id, t.value_date or t.transaction_date, t.amount, t.source_file, t.source_row_number,
        t.external_reference) for t in db.scalars(q)]
    result = verify_interest(
        ledger, postings, as_of_date=payload.as_of_date,
        amount_tolerance=_dec(payload.amount_tolerance, "amount_tolerance"),
        rate_tolerance_bps=_dec(payload.rate_tolerance_bps, "rate_tolerance_bps"),
        charge_window_days=payload.charge_window_days)
    result["warnings"] = warnings
    run_id = f"RVR-{uuid.uuid4().hex[:12].upper()}"
    result = {"run_id": run_id, "contract_id": contract_id, "floating_run_id": run.run_id, **result}
    db.add(RateVerificationRunRecord(
        run_id=run_id, loan_contract_id=contract.id, floating_run_id=run.run_id,
        ingestion_batch_id=payload.ingestion_batch_id, as_of_date=payload.as_of_date, result_json=json.dumps(result)))
    db.commit()
    return result


@router.get("/{contract_id}/rate-verification", summary="Latest rate-verification run")
def latest_rate_verification(contract_id: str, db: Session = Depends(get_db)) -> dict:
    c = RateTermsService(db).contract(contract_id)
    rec = db.scalar(select(RateVerificationRunRecord).where(
        RateVerificationRunRecord.loan_contract_id == c.id).order_by(RateVerificationRunRecord.id.desc()))
    if rec is None:
        raise ResourceNotFoundError("No rate verification has been run.", details={"contract_id": contract_id})
    return json.loads(rec.result_json)


@router.post("/{contract_id}/fault-attribution", status_code=status.HTTP_201_CREATED,
             summary="Test competing explanations for interest discrepancies against the statement evidence")
def run_fault_attribution(contract_id: str, payload: AttributionRequest, db: Session = Depends(get_db)) -> dict:
    svc = RateTermsService(db)
    contract = svc.contract(contract_id)
    q = select(RateVerificationRunRecord).where(RateVerificationRunRecord.loan_contract_id == contract.id)
    q = q.where(RateVerificationRunRecord.run_id == payload.rate_verification_run_id) if payload.rate_verification_run_id \
        else q.order_by(RateVerificationRunRecord.id.desc())
    ver = db.scalar(q)
    if ver is None:
        raise ResourceNotFoundError("Run a rate verification before fault attribution.", details={"contract_id": contract_id})
    verification = json.loads(ver.result_json)
    terms, _ = svc.confirmed_engine_terms(contract_id)
    history = BenchmarkService(db).history(terms.benchmark_name)
    ledger = FloatingRateShadowLedgerEngine().build(terms, history)
    observed = {p["instalment_number"]: Decimal(p["charged_interest"])
                for p in verification["periods"] if p["charged_interest"] is not None}
    due = {r.instalment_number: r.due_date for r in ledger.rows}
    suspects = [date.fromisoformat(c["reset_date"]) for c in verification.get("reset_checks", [])
                if c["status"] in ("STILL_AT_PREVIOUS_RATE", "NEITHER_RATE")]
    result = attribute(terms, history, observed, due, amount_tolerance=_dec(payload.amount_tolerance, "amount_tolerance"),
                       max_combination_size=payload.max_combination_size, suspect_resets=suspects)
    warnings = []
    if ledger.calculation_fingerprint != verification.get("floating_run_fingerprint"):
        warnings.append("Terms or benchmark history changed since the verification run; re-run verification.")
    run_id = f"ATR-{uuid.uuid4().hex[:12].upper()}"
    result = {"run_id": run_id, "contract_id": contract_id, "rate_verification_run_id": ver.run_id,
              "as_of_date": verification["as_of_date"], "warnings": warnings,
              "evidence_rows": {str(p["instalment_number"]): p["evidence_rows"] for p in verification["periods"] if p["evidence_rows"]},
              "disclaimer": "Explanations are arithmetic possibilities tested against the statement. They are not findings "
                            "that the lender erred, and this is not legal advice.", **result}
    db.add(AttributionRunRecord(run_id=run_id, loan_contract_id=contract.id, rate_verification_run_id=ver.run_id,
                                result_json=json.dumps(result)))
    db.commit()
    return result


@router.get("/{contract_id}/fault-attribution", summary="Latest fault-attribution run")
def latest_fault_attribution(contract_id: str, db: Session = Depends(get_db)) -> dict:
    c = RateTermsService(db).contract(contract_id)
    rec = db.scalar(select(AttributionRunRecord).where(
        AttributionRunRecord.loan_contract_id == c.id).order_by(AttributionRunRecord.id.desc()))
    if rec is None:
        raise ResourceNotFoundError("No fault attribution has been run.", details={"contract_id": contract_id})
    return json.loads(rec.result_json)
