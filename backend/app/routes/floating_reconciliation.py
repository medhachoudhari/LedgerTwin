"""Endpoints: payment/fee/balance comparison against the floating-rate Shadow Ledger."""

import json
import uuid
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.core.exceptions import ContractValidationError, ResourceNotFoundError
from app.database.session import get_db
from app.models.documents import ContractDocumentRecord, DocumentExtractionRecord
from app.models.rate_terms import PaymentReconciliationRunRecord
from app.services.benchmark.service import BenchmarkService
from app.services.contract.repository import ContractRepository
from app.services.floating.engine import FloatingRateShadowLedgerEngine
from app.services.floating_reconciliation.service import reconcile_payments
from app.services.rate_terms.service import RateTermsService
from app.services.reconciliation.policy import ReconciliationPolicyConfig
from app.services.transactions.repository import TransactionRepository

router = APIRouter(prefix="/contracts", tags=["Floating-Rate Payment & Fee Reconciliation"])


class FloatingReconcileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    as_of_date: date
    ingestion_batch_id: str | None = None
    lender_reported_outstanding: str | None = Field(default=None, description="Lender's reported outstanding principal at as_of_date")
    grace_period_days: int | None = Field(default=None, ge=0, le=90)
    amount_tolerance: str | None = None
    date_tolerance_days: int | None = Field(default=None, ge=0, le=31)


def _dec(v: str | None, name: str) -> Decimal | None:
    if v is None:
        return None
    try:
        d = Decimal(v)
    except InvalidOperation as exc:
        raise ContractValidationError(f"{name} must be a decimal string.", error_code="FLOATING_RECONCILIATION_INVALID") from exc
    if not d.is_finite() or d < 0:
        raise ContractValidationError(f"{name} must be a non-negative number.", error_code="FLOATING_RECONCILIATION_INVALID")
    return d


@router.post("/{contract_id}/floating-reconciliation", status_code=status.HTTP_201_CREATED,
             summary="Compare payments, fees and balance with the floating-rate Shadow Ledger (3-way classification)")
def run_floating_reconciliation(contract_id: str, payload: FloatingReconcileRequest, db: Session = Depends(get_db)) -> dict:
    svc = RateTermsService(db)
    record = ContractRepository(db).get_record_by_contract_id(contract_id)
    if payload.as_of_date < record.disbursement_date:
        raise ContractValidationError("as_of_date cannot precede disbursement_date.", error_code="INVALID_AS_OF_DATE")
    terms, _ = svc.confirmed_engine_terms(contract_id)
    ledger = FloatingRateShadowLedgerEngine().build(terms, BenchmarkService(db).history(terms.benchmark_name))
    domain_contract = ContractRepository.to_domain(record)
    tx_repo = TransactionRepository(db)
    txs = [tx_repo.to_domain(r) for r in tx_repo.list_transactions(contract_id, batch_id=payload.ingestion_batch_id)]
    cp = record.calculation_policy
    tol = _dec(payload.amount_tolerance, "amount_tolerance")
    policy = ReconciliationPolicyConfig(
        currency=cp.currency, day_count_convention=DayCountConvention.EQUAL_MONTHLY, rounding_mode=RoundingMode(cp.rounding_mode),
        monetary_precision=cp.monetary_precision, payment_allocation_order=PaymentAllocationOrder(cp.payment_allocation_order),
        grace_period_days=payload.grace_period_days if payload.grace_period_days is not None else cp.grace_period_days,
        amount_tolerance=tol if tol is not None else cp.amount_tolerance,
        date_tolerance_days=payload.date_tolerance_days if payload.date_tolerance_days is not None else cp.date_tolerance_days)
    charges = [
        {"value": e.value, "document": d.filename, "document_id": d.document_id, "page": e.page, "clause": e.clause, "quote": e.raw_match,
         "decision": e.decision}
        for e, d in db.execute(select(DocumentExtractionRecord, ContractDocumentRecord).join(
            ContractDocumentRecord, ContractDocumentRecord.id == DocumentExtractionRecord.document_pk).where(
            ContractDocumentRecord.loan_contract_id == record.id, DocumentExtractionRecord.term == "charge",
            DocumentExtractionRecord.decision != "REJECTED")).all()]
    result = reconcile_payments(domain_contract, ledger, txs, policy, as_of_date=payload.as_of_date, document_charges=charges,
                                lender_reported_outstanding=_dec(payload.lender_reported_outstanding, "lender_reported_outstanding"))
    run_id = f"PRR-{uuid.uuid4().hex[:12].upper()}"
    result = {"run_id": run_id, "contract_id": contract_id, "ingestion_batch_id": payload.ingestion_batch_id, **result}
    db.add(PaymentReconciliationRunRecord(
        run_id=run_id, loan_contract_id=record.id, floating_run_fingerprint=ledger.calculation_fingerprint,
        ingestion_batch_id=payload.ingestion_batch_id, as_of_date=payload.as_of_date, result_json=json.dumps(result)))
    db.commit()
    return result


@router.get("/{contract_id}/floating-reconciliation", summary="Latest payment/fee reconciliation for the floating-rate ledger")
def latest_floating_reconciliation(contract_id: str, db: Session = Depends(get_db)) -> dict:
    c = RateTermsService(db).contract(contract_id)
    rec = db.scalar(select(PaymentReconciliationRunRecord).where(
        PaymentReconciliationRunRecord.loan_contract_id == c.id).order_by(PaymentReconciliationRunRecord.id.desc()))
    if rec is None:
        raise ResourceNotFoundError("No payment reconciliation has been run.", details={"contract_id": contract_id})
    return json.loads(rec.result_json)
