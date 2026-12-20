"""Request and response schemas for benchmark history and the floating-rate Shadow Ledger."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import DayCountConvention, RoundingMode
from app.core.exceptions import ContractValidationError
from app.services.contract.domain import RoundingPolicy
from app.services.floating.domain import FloatingLedger, FloatingLoanTerms, ResetEffect


def _dec(value: str, name: str) -> Decimal:
    try:
        d = Decimal(value)
    except InvalidOperation as exc:
        raise ContractValidationError(f"{name} must be a decimal string.", error_code="FLOATING_TERMS_INVALID") from exc
    if not d.is_finite():
        raise ContractValidationError(f"{name} must be finite.", error_code="FLOATING_TERMS_INVALID")
    return d


class BenchmarkImportResponse(BaseModel):
    batch_id: str
    source_filename: str
    total_rows: int
    inserted: int
    duplicates_skipped: int
    errors: list[dict]


class BenchmarkSummaryResponse(BaseModel):
    benchmark_name: str
    points: int
    first_effective_date: date
    last_effective_date: date


class BenchmarkListResponse(BaseModel):
    benchmarks: list[BenchmarkSummaryResponse]


class BenchmarkPointResponse(BaseModel):
    effective_date: date
    rate_percent: str
    source_reference: str
    notes: str | None
    import_batch_id: str
    source_filename: str
    source_row_number: int
    imported_at: datetime


class BenchmarkHistoryResponse(BaseModel):
    benchmark_name: str
    total_points: int
    points: list[BenchmarkPointResponse]
    changes: list[dict]


class FloatingLedgerRequest(BaseModel):
    """All contractual inputs are explicit; amounts and rates are decimal STRINGS (JSON numbers are refused)."""

    model_config = ConfigDict(extra="forbid")

    contract_ref: str = Field(min_length=1, max_length=64)
    principal: str
    disbursement_date: date
    first_payment_date: date
    tenure_months: int = Field(ge=1, le=600)
    benchmark_name: str = Field(min_length=1, max_length=64)
    spread: str = Field(description="Annual fraction over the benchmark, e.g. '0.0275' for 2.75%")
    day_count: DayCountConvention
    reset_frequency_months: int = Field(ge=1, le=60)
    first_reset_date: date
    reference_lag_days: int = Field(ge=0, le=365)
    reset_effect: ResetEffect
    rounding_mode: RoundingMode
    monetary_precision: int = Field(ge=0, le=6)
    initial_rate: str | None = Field(default=None, description="Annual fraction before the first reset, if the contract states one")
    max_instalments: int = Field(default=600, ge=1, le=1200)

    def to_terms(self) -> FloatingLoanTerms:
        return FloatingLoanTerms(
            contract_ref=self.contract_ref,
            principal=_dec(self.principal, "principal"),
            disbursement_date=self.disbursement_date,
            first_payment_date=self.first_payment_date,
            tenure_months=self.tenure_months,
            benchmark_name=self.benchmark_name,
            spread=_dec(self.spread, "spread"),
            day_count=self.day_count,
            reset_frequency_months=self.reset_frequency_months,
            first_reset_date=self.first_reset_date,
            reference_lag_days=self.reference_lag_days,
            reset_effect=self.reset_effect,
            rounding=RoundingPolicy(self.rounding_mode, self.monetary_precision),
            initial_rate=None if self.initial_rate is None else _dec(self.initial_rate, "initial_rate"),
            max_instalments=self.max_instalments,
        )


def _f(d: Decimal | None) -> str | None:
    return None if d is None else format(d, "f")


def ledger_to_response(ledger: FloatingLedger) -> dict:
    return {
        "contract_ref": ledger.terms.contract_ref,
        "benchmark_name": ledger.terms.benchmark_name,
        "calculation_fingerprint": ledger.calculation_fingerprint,
        "cleared": ledger.cleared,
        "instalments": ledger.instalments,
        "total_interest": _f(ledger.total_interest),
        "total_paid": _f(ledger.total_paid),
        "assumptions": list(ledger.assumptions),
        "benchmark_points_used": [
            {"effective_date": d, "rate_percent": r, "source_reference": s} for d, r, s in ledger.benchmark_points_used
        ],
        "rows": [
            {
                "instalment_number": r.instalment_number,
                "period_start": r.period_start.isoformat(),
                "due_date": r.due_date.isoformat(),
                "opening_balance": _f(r.opening_balance),
                "rate_at_period_start": _f(r.rate_at_period_start),
                "interest_component": _f(r.interest_component),
                "scheduled_payment": _f(r.scheduled_payment),
                "principal_component": _f(r.principal_component),
                "closing_balance": _f(r.closing_balance),
                "emi_recalculated": r.emi_recalculated,
                "rounding_adjustment": _f(r.rounding_adjustment),
                "negative_amortisation": r.negative_amortisation,
                "segments": [
                    {
                        "start": s.start.isoformat(),
                        "end": s.end.isoformat(),
                        "annual_rate": _f(s.annual_rate),
                        "rate_basis": s.rate_basis,
                        "reset_date": s.reset_date.isoformat() if s.reset_date else None,
                        "benchmark_observation_date": s.benchmark_observation_date.isoformat() if s.benchmark_observation_date else None,
                        "benchmark_effective_date": s.benchmark_effective_date.isoformat() if s.benchmark_effective_date else None,
                        "benchmark_rate_percent": _f(s.benchmark_rate_percent),
                        "benchmark_source_reference": s.benchmark_source_reference,
                        "year_fraction": _f(s.year_fraction.quantize(Decimal("0.0000000001"))),
                        "raw_interest": _f(s.raw_interest.quantize(Decimal("0.000001"))),
                    }
                    for s in r.segments
                ],
            }
            for r in ledger.rows
        ],
    }
