"""Rate-terms workflow: save draft (gaps flagged, nothing assumed), confirm, convert to engine inputs."""

import json
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import DayCountConvention
from app.core.exceptions import ContractValidationError, ResourceNotFoundError
from app.models.loan_contract import LoanContractRecord
from app.models.rate_terms import ContractRateTermsRecord
from app.services.contract.domain import RoundingPolicy
from app.core.config import RoundingMode
from app.services.floating.domain import FloatingLoanTerms, ResetEffect
from app.services.floating.engine import FloatingRateShadowLedgerEngine

REQUIRED_TERMS = (
    "benchmark_name", "spread", "day_count", "reset_frequency_months", "first_reset_date",
    "reference_lag_days", "reset_effect", "initial_rate_basis",
)
INITIAL_BASES = ("STATED_RATE", "BENCHMARK_AT_DISBURSEMENT")


def missing_terms(rec: ContractRateTermsRecord) -> list[str]:
    missing = [t for t in REQUIRED_TERMS if getattr(rec, t) is None]
    if rec.initial_rate_basis == "STATED_RATE" and rec.initial_rate is None:
        missing.append("initial_rate")
    return missing


class RateTermsService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def contract(self, contract_id: str) -> LoanContractRecord:
        rec = self.db.scalar(select(LoanContractRecord).where(LoanContractRecord.contract_id == contract_id))
        if rec is None:
            raise ResourceNotFoundError(f"Contract '{contract_id}' was not found.", details={"contract_id": contract_id})
        return rec

    def contract_by_pk(self, pk: int) -> LoanContractRecord:
        rec = self.db.get(LoanContractRecord, pk)
        if rec is None:
            raise ResourceNotFoundError("Contract not found.")
        return rec

    def latest(self, contract_id: str) -> ContractRateTermsRecord | None:
        c = self.contract(contract_id)
        return self.db.scalar(select(ContractRateTermsRecord).where(
            ContractRateTermsRecord.loan_contract_id == c.id, ContractRateTermsRecord.is_latest.is_(True)))

    def history(self, contract_id: str) -> list[ContractRateTermsRecord]:
        c = self.contract(contract_id)
        return list(self.db.scalars(select(ContractRateTermsRecord).where(
            ContractRateTermsRecord.loan_contract_id == c.id).order_by(ContractRateTermsRecord.version)))

    def save_draft(self, contract_id: str, values: dict, sources: dict, user: str | None) -> ContractRateTermsRecord:
        """Always creates a new DRAFT version; earlier versions are kept for audit."""
        c = self.contract(contract_id)
        previous = self.history(contract_id)
        self.db.execute(update(ContractRateTermsRecord).where(
            ContractRateTermsRecord.loan_contract_id == c.id).values(is_latest=False))
        rec = ContractRateTermsRecord(
            loan_contract_id=c.id, version=(previous[-1].version + 1) if previous else 1, is_latest=True,
            status="DRAFT", term_sources_json=json.dumps(sources, sort_keys=True), created_by=user, **values)
        self.db.add(rec)
        self.db.commit()
        self.db.refresh(rec)
        return rec

    def confirm(self, contract_id: str, user: str) -> ContractRateTermsRecord:
        rec = self.latest(contract_id)
        if rec is None:
            raise ResourceNotFoundError("No rate terms have been saved for this contract.", details={"contract_id": contract_id})
        missing = missing_terms(rec)
        if missing:
            raise ContractValidationError(
                "Rate terms are incomplete; supply every missing term before confirming.",
                error_code="RATE_TERMS_INCOMPLETE", details={"missing_terms": missing})
        # A term set that the engine would reject must not be confirmable: fail now with the reason, not at generation time.
        terms = self._to_engine_terms(self.contract(contract_id), rec)
        try:
            FloatingRateShadowLedgerEngine.validate_terms(terms)
        except ContractValidationError as exc:
            raise ContractValidationError(
                f"These terms cannot be used for a calculation: {exc.message}",
                error_code="RATE_TERMS_INVALID", details=exc.details) from exc
        rec.status = "CONFIRMED"
        rec.confirmed_by = user
        rec.confirmed_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(rec)
        return rec

    def confirmed_engine_terms(self, contract_id: str) -> tuple[FloatingLoanTerms, ContractRateTermsRecord]:
        c = self.contract(contract_id)
        rec = self.latest(contract_id)
        if rec is None or rec.status != "CONFIRMED":
            raise ContractValidationError(
                "Rate terms must be saved and confirmed by a user before any floating-rate calculation.",
                error_code="RATE_TERMS_NOT_CONFIRMED",
                details={"missing_terms": missing_terms(rec) if rec else list(REQUIRED_TERMS)})
        return self._to_engine_terms(c, rec), rec

    @staticmethod
    def _to_engine_terms(c: LoanContractRecord, rec: ContractRateTermsRecord) -> FloatingLoanTerms:
        policy = c.calculation_policy
        terms = FloatingLoanTerms(
            contract_ref=c.contract_id, principal=c.principal_amount, disbursement_date=c.disbursement_date,
            first_payment_date=c.first_payment_date, tenure_months=c.tenure_months,
            benchmark_name=rec.benchmark_name, spread=rec.spread, day_count=DayCountConvention(rec.day_count),
            reset_frequency_months=rec.reset_frequency_months, first_reset_date=rec.first_reset_date,
            reference_lag_days=rec.reference_lag_days, reset_effect=ResetEffect(rec.reset_effect),
            rounding=RoundingPolicy(RoundingMode(policy.rounding_mode), policy.monetary_precision),
            initial_rate=rec.initial_rate if rec.initial_rate_basis == "STATED_RATE" else None,
        )
        return terms
