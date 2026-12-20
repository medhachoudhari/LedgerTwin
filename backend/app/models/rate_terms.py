"""Models for confirmed floating-rate contract terms and the runs derived from them."""

from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.database.types import PrecisionDecimal


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ContractRateTermsRecord(Base):
    """Versioned floating-rate terms for a contract. Nothing is calculated until a version is CONFIRMED.

    Every term is nullable so an incomplete read of the contract can be saved as DRAFT; missing terms are
    listed back to the user rather than assumed. ``term_sources_json`` maps a term to its document/clause.
    """

    __tablename__ = "contract_rate_terms"
    __table_args__ = (UniqueConstraint("loan_contract_id", "version", name="uq_rate_terms_contract_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    loan_contract_id: Mapped[int] = mapped_column(
        ForeignKey("loan_contracts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    is_latest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="DRAFT")  # DRAFT | CONFIRMED
    benchmark_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    spread: Mapped[Decimal | None] = mapped_column(PrecisionDecimal(12, 8), nullable=True)
    day_count: Mapped[str | None] = mapped_column(String(24), nullable=True)
    reset_frequency_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    first_reset_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    reference_lag_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reset_effect: Mapped[str | None] = mapped_column(String(24), nullable=True)
    initial_rate_basis: Mapped[str | None] = mapped_column(String(32), nullable=True)
    initial_rate: Mapped[Decimal | None] = mapped_column(PrecisionDecimal(12, 8), nullable=True)
    term_sources_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_by: Mapped[str | None] = mapped_column(String(254), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    confirmed_by: Mapped[str | None] = mapped_column(String(254), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FloatingLedgerRunRecord(Base):
    """A persisted, reproducible floating-rate Shadow Ledger run for a contract."""

    __tablename__ = "floating_ledger_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    loan_contract_id: Mapped[int] = mapped_column(
        ForeignKey("loan_contracts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rate_terms_id: Mapped[int] = mapped_column(ForeignKey("contract_rate_terms.id", ondelete="RESTRICT"), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    calculation_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    instalments: Mapped[int] = mapped_column(Integer, nullable=False)
    cleared: Mapped[bool] = mapped_column(Boolean, nullable=False)
    total_interest: Mapped[Decimal] = mapped_column(PrecisionDecimal(18, 6), nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    is_latest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class RateVerificationRunRecord(Base):
    """A persisted comparison of lender-charged interest with the contract-based expectation."""

    __tablename__ = "rate_verification_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    loan_contract_id: Mapped[int] = mapped_column(
        ForeignKey("loan_contracts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    floating_run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    ingestion_batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)


class AttributionRunRecord(Base):
    """A persisted fault-hypothesis run derived from one rate-verification run."""

    __tablename__ = "attribution_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    loan_contract_id: Mapped[int] = mapped_column(
        ForeignKey("loan_contracts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rate_verification_run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)


class FloatingAuditReportRecord(Base):
    """An immutable, hashed snapshot of a generated floating-rate audit report."""

    __tablename__ = "floating_audit_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    loan_contract_id: Mapped[int] = mapped_column(
        ForeignKey("loan_contracts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    generated_by: Mapped[str | None] = mapped_column(String(254), nullable=True)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)


class PaymentReconciliationRunRecord(Base):
    """A persisted payment/fee comparison against the floating-rate Shadow Ledger."""

    __tablename__ = "payment_reconciliation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    loan_contract_id: Mapped[int] = mapped_column(
        ForeignKey("loan_contracts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    floating_run_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    ingestion_batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
