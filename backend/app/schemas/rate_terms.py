"""Schemas for contract rate terms, persisted floating-ledger runs and rate verification."""

from datetime import date
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import DayCountConvention
from app.core.exceptions import ContractValidationError
from app.services.floating.domain import ResetEffect


class TermSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document: str = Field(min_length=1, max_length=255)
    clause: str | None = Field(default=None, max_length=255)
    quote: str | None = Field(default=None, max_length=1000)
    page: int | None = Field(default=None, ge=1)
    document_id: str | None = Field(default=None, max_length=64)


class RateTermsRequest(BaseModel):
    """Any term may be omitted (saved as DRAFT, listed as missing). Nothing is defaulted."""

    model_config = ConfigDict(extra="forbid")

    benchmark_name: str | None = Field(default=None, max_length=64)
    spread: str | None = Field(default=None, description="Annual fraction, e.g. '0.0275'")
    day_count: DayCountConvention | None = None
    reset_frequency_months: int | None = Field(default=None, ge=1, le=60)
    first_reset_date: date | None = None
    reference_lag_days: int | None = Field(default=None, ge=0, le=365)
    reset_effect: ResetEffect | None = None
    initial_rate_basis: str | None = Field(default=None, pattern="^(STATED_RATE|BENCHMARK_AT_DISBURSEMENT)$")
    initial_rate: str | None = None
    term_sources: dict[str, TermSource] = Field(default_factory=dict)

    def values(self) -> dict:
        def dec(v: str | None, name: str) -> Decimal | None:
            if v is None:
                return None
            try:
                d = Decimal(v)
            except InvalidOperation as exc:
                raise ContractValidationError(f"{name} must be a decimal string.", error_code="RATE_TERMS_INVALID") from exc
            if not d.is_finite():
                raise ContractValidationError(f"{name} must be finite.", error_code="RATE_TERMS_INVALID")
            return d

        spread, initial = dec(self.spread, "spread"), dec(self.initial_rate, "initial_rate")
        if spread is not None and not Decimal("-0.5") <= spread <= Decimal("0.5"):
            raise ContractValidationError("spread must be an annual fraction between -0.5 and 0.5.", error_code="RATE_TERMS_INVALID")
        if initial is not None and not Decimal(0) <= initial <= Decimal(1):
            raise ContractValidationError("initial_rate must be an annual fraction between 0 and 1.", error_code="RATE_TERMS_INVALID")
        return {
            "benchmark_name": self.benchmark_name, "spread": spread,
            "day_count": self.day_count.value if self.day_count else None,
            "reset_frequency_months": self.reset_frequency_months, "first_reset_date": self.first_reset_date,
            "reference_lag_days": self.reference_lag_days,
            "reset_effect": self.reset_effect.value if self.reset_effect else None,
            "initial_rate_basis": self.initial_rate_basis, "initial_rate": initial,
        }


class RateVerificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    as_of_date: date
    ingestion_batch_id: str | None = None
    amount_tolerance: str = Field(default="1.00", description="Absolute INR difference treated as within tolerance")
    rate_tolerance_bps: str = Field(default="5", description="Basis points of rate difference treated as matching")
    charge_window_days: int = Field(default=0, ge=0, le=10)


class AttributionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rate_verification_run_id: str | None = Field(default=None, description="Defaults to the latest verification run")
    amount_tolerance: str = Field(default="1.00")
    max_combination_size: int = Field(default=2, ge=1, le=3)


def terms_response(rec, missing: list[str]) -> dict:
    import json

    def f(v):
        return None if v is None else format(v, "f")

    return {
        "version": rec.version, "status": rec.status, "is_latest": rec.is_latest,
        "benchmark_name": rec.benchmark_name, "spread": f(rec.spread), "day_count": rec.day_count,
        "reset_frequency_months": rec.reset_frequency_months,
        "first_reset_date": rec.first_reset_date.isoformat() if rec.first_reset_date else None,
        "reference_lag_days": rec.reference_lag_days, "reset_effect": rec.reset_effect,
        "initial_rate_basis": rec.initial_rate_basis, "initial_rate": f(rec.initial_rate),
        "term_sources": json.loads(rec.term_sources_json), "missing_terms": missing,
        "ready_to_confirm": not missing and rec.status != "CONFIRMED",
        "created_by": rec.created_by, "created_at": rec.created_at.isoformat(),
        "confirmed_by": rec.confirmed_by, "confirmed_at": rec.confirmed_at.isoformat() if rec.confirmed_at else None,
    }
