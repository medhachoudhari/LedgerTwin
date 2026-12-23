"""Pydantic v2 schemas for Catala-style Rules Workbench, ActuVerify Z3, Co-Lending, and Fault Debugger."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from app.core.config import DayCountConvention, RoundingMode


def _finite(val: Decimal) -> Decimal:
    if not val.is_finite():
        raise ValueError("Value must be a finite decimal.")
    return val


class RulePackCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    contract_id: str | None = Field(default=None, max_length=64)
    version: str = Field(default="1.0.0", min_length=1, max_length=32)


class RuleClauseCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_file: str = Field(min_length=1, max_length=255)
    page: StrictInt = Field(ge=1)
    clause_text: str = Field(min_length=1)
    effective_date: date
    end_date: date | None = None
    priority: StrictInt = Field(default=100, ge=1, le=10000)
    rounding_mode: RoundingMode = RoundingMode.ROUND_HALF_UP
    day_count_convention: DayCountConvention = DayCountConvention.EQUAL_MONTHLY
    cap_or_floor: dict[str, Any] | str | None = None
    exception_condition: dict[str, Any] | str | None = None
    rule_ast: dict[str, Any] = Field(default_factory=dict)
    is_ai_suggested: bool = False
    is_ambiguous: bool = False

    @model_validator(mode="after")
    def check_dates(self) -> "RuleClauseCreateRequest":
        if self.end_date is not None and self.end_date < self.effective_date:
            raise ValueError("end_date cannot precede effective_date.")
        return self


class RulePackApproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer_id: str = Field(min_length=1, max_length=128)
    notes: str | None = Field(default=None, max_length=500)


class RuleClauseResponse(BaseModel):
    clause_uid: str
    source_file: str
    page: int
    clause_text: str
    clause_sha256: str
    effective_date: date
    end_date: date | None
    priority: int
    rounding_mode: RoundingMode
    day_count_convention: DayCountConvention
    cap_or_floor: Any = None
    exception_condition: Any = None
    rule_ast: dict[str, Any]
    status: str
    is_ai_suggested: bool
    is_ambiguous: bool
    reviewed_by: str | None
    reviewed_at: datetime | None


class RulePackResponse(BaseModel):
    pack_id: str
    name: str
    contract_id: str | None
    version: str
    status: str
    verification_status: str | None
    created_by: str
    approved_by: str | None
    approved_at: datetime | None
    clauses: list[RuleClauseResponse] = Field(default_factory=list)


class RuleVerificationFinding(BaseModel):
    property: Literal["GAP_DETECTION", "CONFLICT_DETECTION", "REGULATORY_INVARIANTS"]
    code: Literal["GAP_FOUND", "CONFLICT_FOUND", "INVARIANT_VIOLATION"]
    message: str
    clause_ids: list[str]
    counterexample: dict[str, Any] = Field(default_factory=dict)


class RuleVerifyResponse(BaseModel):
    pack_id: str
    status: Literal["VERIFIED", "GAP_FOUND", "CONFLICT_FOUND", "INVARIANT_VIOLATION"]
    logic: str
    properties_checked: list[str]
    findings: list[RuleVerificationFinding] = Field(default_factory=list)
    pack_status: str


# ---- Co-Lending Quad-Twin Schemas ----
class CoLendingReconcileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    loan_id: str = Field(default="CLM-001", min_length=1, max_length=64)
    principal_amount: Decimal = Field(gt=Decimal("0"))
    tenure_months: StrictInt = Field(ge=1, le=600)
    bank_share_pct: Decimal = Field(gt=Decimal("0"), le=Decimal("90"))
    nbfc_share_pct: Decimal = Field(ge=Decimal("10"), lt=Decimal("100"))
    bank_rate_pct: Decimal = Field(ge=Decimal("0"), le=Decimal("100"))
    nbfc_rate_pct: Decimal = Field(ge=Decimal("0"), le=Decimal("100"))
    servicing_fee_pct: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"), le=Decimal("25"))
    funding_lag_days: StrictInt = Field(default=0, ge=0, le=365)
    sma_npa_sync_lag_business_days: StrictInt = Field(default=1, ge=0, le=60)
    disbursement_date: date = Field(default=date(2026, 1, 1))
    first_payment_date: date = Field(default=date(2026, 2, 1))

    @field_validator(
        "principal_amount",
        "bank_share_pct",
        "nbfc_share_pct",
        "bank_rate_pct",
        "nbfc_rate_pct",
        "servicing_fee_pct",
        mode="after",
    )
    @classmethod
    def check_finite(cls, v: Decimal) -> Decimal:
        return _finite(v)

    @model_validator(mode="after")
    def check_splits_and_dates(self) -> "CoLendingReconcileRequest":
        if self.bank_share_pct + self.nbfc_share_pct != Decimal("100"):
            raise ValueError("bank_share_pct + nbfc_share_pct must equal 100.")
        if self.first_payment_date <= self.disbursement_date:
            raise ValueError("first_payment_date must be strictly after disbursement_date.")
        return self


class CoLendingSchedulePeriod(BaseModel):
    instalment_number: int
    due_date: date
    borrower_emi: Decimal
    borrower_interest: Decimal
    borrower_principal: Decimal
    bank_interest: Decimal
    nbfc_interest: Decimal
    rounding_delta: Decimal


class CoLendingReconcileResponse(BaseModel):
    run_id: str
    loan_id: str
    borrower_contractual_twin: dict[str, Any]
    originator_nbfc_twin: dict[str, Any]
    partner_bank_twin: dict[str, Any]
    ind_as_109_summary_twin: dict[str, Any]
    schedule_preview: list[CoLendingSchedulePeriod]


# ---- Counterfactual Causal Fault Debugger Schemas ----
class FaultDebugRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of_date: date | None = None
    tolerance: Decimal = Field(default=Decimal("0.01"), ge=Decimal("0"))
    sanction_date: date | None = None
    partial_month_days: StrictInt | None = Field(default=None, ge=1, le=29)
    benchmark_rate_cut_bps: Decimal | None = Field(default=None, gt=Decimal("0"), le=Decimal("1000"))
    reset_delay_months: StrictInt | None = Field(default=None, ge=1, le=24)

    @field_validator("tolerance", "benchmark_rate_cut_bps", mode="after")
    @classmethod
    def check_finite(cls, v: Decimal | None) -> Decimal | None:
        return _finite(v) if v is not None else None


class FaultHypothesisResponse(BaseModel):
    rank: int
    fault_code: str
    fault_name: str
    fit_status: Literal["EXACT_MATCH", "PARTIAL_FIT", "NO_FIT"]
    explained_variance: Decimal
    residual_variance: Decimal
    plain_language_evidence: str


class FaultDebugResponse(BaseModel):
    loan_id: str
    observed_variance: Decimal
    expected_baseline_total: Decimal
    observed_statement_total: Decimal
    top_hypothesis: FaultHypothesisResponse | None
    hypotheses: list[FaultHypothesisResponse]
