"""SQLAlchemy 2.x ORM models for calculation policies, loan contracts, and fees."""

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.database.types import PrecisionDecimal

if TYPE_CHECKING:
    from app.models.amortization import AmortizationScheduleRunRecord
    from app.models.reconciliation import ReconciliationRunRecord
    from app.models.shadow_ledger import ShadowLedgerRunRecord
    from app.models.transaction import IngestionBatchRecord, PostedTransactionRecord


class CalculationPolicyRecord(TimestampMixin, Base):
    """Persisted snapshot of explicit calculation policy parameters."""

    __tablename__ = "calculation_policies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    day_count_convention: Mapped[str] = mapped_column(String(32), nullable=False)
    rounding_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    monetary_precision: Mapped[int] = mapped_column(Integer, nullable=False)
    payment_allocation_order: Mapped[str] = mapped_column(String(40), nullable=False)
    grace_period_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    amount_tolerance: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    date_tolerance_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    contracts: Mapped[list["LoanContractRecord"]] = relationship(
        back_populates="calculation_policy"
    )


class LoanContractRecord(TimestampMixin, Base):
    """Persisted fixed-rate amortising loan contract."""

    __tablename__ = "loan_contracts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    contract_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    loan_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="fixed_rate_amortising_loan"
    )
    principal_amount: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    annual_interest_rate: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(12, 8), nullable=False
    )
    tenure_months: Mapped[int] = mapped_column(Integer, nullable=False)
    disbursement_date: Mapped[date] = mapped_column(Date, nullable=False)
    first_payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    payment_frequency: Mapped[str] = mapped_column(String(24), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    calculation_policy_id: Mapped[int] = mapped_column(
        ForeignKey("calculation_policies.id", ondelete="RESTRICT"),
        nullable=False,
    )

    calculation_policy: Mapped[CalculationPolicyRecord] = relationship(
        back_populates="contracts"
    )
    applicable_fees: Mapped[list["ContractFeeRecord"]] = relationship(
        back_populates="contract",
        cascade="all, delete-orphan",
        order_by="ContractFeeRecord.id",
    )
    schedule_runs: Mapped[list["AmortizationScheduleRunRecord"]] = relationship(
        back_populates="contract",
        cascade="all, delete-orphan",
        order_by="AmortizationScheduleRunRecord.id",
    )
    ingestion_batches: Mapped[list["IngestionBatchRecord"]] = relationship(
        back_populates="contract",
        cascade="all, delete-orphan",
        order_by="IngestionBatchRecord.id",
    )
    posted_transactions: Mapped[list["PostedTransactionRecord"]] = relationship(
        back_populates="contract",
        cascade="all, delete-orphan",
        order_by="PostedTransactionRecord.transaction_date",
    )
    shadow_ledger_runs: Mapped[list["ShadowLedgerRunRecord"]] = relationship(
        back_populates="contract",
        cascade="all, delete-orphan",
        order_by="ShadowLedgerRunRecord.id",
    )
    reconciliation_runs: Mapped[list["ReconciliationRunRecord"]] = relationship(
        back_populates="contract",
        cascade="all, delete-orphan",
        order_by="ReconciliationRunRecord.id",
    )


class ContractFeeRecord(TimestampMixin, Base):
    """Persisted contractual fee attached to a loan contract."""

    __tablename__ = "contract_fees"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    loan_contract_id: Mapped[int] = mapped_column(
        ForeignKey("loan_contracts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    fee_code: Mapped[str] = mapped_column(String(64), nullable=False)
    fee_type: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal] = mapped_column(PrecisionDecimal(18, 6), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)

    contract: Mapped[LoanContractRecord] = relationship(back_populates="applicable_fees")
