"""SQLAlchemy 2.x ORM models for Phase 4 reconciliation runs, matches, exceptions, timelines, and audit logs."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.types import PrecisionDecimal

if TYPE_CHECKING:
    from app.models.loan_contract import CalculationPolicyRecord, LoanContractRecord
    from app.models.shadow_ledger import ShadowLedgerEventRecord, ShadowLedgerRunRecord
    from app.models.transaction import PostedTransactionRecord


class ReconciliationRunRecord(Base):
    """Immutable historical record of a Phase 4 reconciliation execution."""

    __tablename__ = "reconciliation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    loan_contract_id: Mapped[int] = mapped_column(
        ForeignKey("loan_contracts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    contract_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    shadow_ledger_run_id: Mapped[int] = mapped_column(
        ForeignKey("shadow_ledger_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    calculation_policy_id: Mapped[int] = mapped_column(
        ForeignKey("calculation_policies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    ingestion_batch_id: Mapped[str | None] = mapped_column(
        ForeignKey("ingestion_batches.batch_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    disbursement_mode: Mapped[str] = mapped_column(String(40), nullable=False)
    processing_fee_treatment: Mapped[str] = mapped_column(String(40), nullable=False)
    excess_payment_handling: Mapped[str] = mapped_column(String(40), nullable=False)
    ambiguous_reversal_policy: Mapped[str] = mapped_column(String(40), nullable=False)
    principal_adjustment_mode: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)

    total_expected_events: Mapped[int] = mapped_column(Integer, nullable=False)
    total_posted_transactions: Mapped[int] = mapped_column(Integer, nullable=False)
    matched_count: Mapped[int] = mapped_column(Integer, nullable=False)
    unmatched_expected_count: Mapped[int] = mapped_column(Integer, nullable=False)
    unmatched_posted_count: Mapped[int] = mapped_column(Integer, nullable=False)
    exception_count: Mapped[int] = mapped_column(Integer, nullable=False)

    expected_closing_balance: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    reconstructed_closing_balance: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    balance_difference: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )

    policy_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    is_latest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    contract: Mapped["LoanContractRecord"] = relationship(
        back_populates="reconciliation_runs"
    )
    shadow_ledger_run: Mapped["ShadowLedgerRunRecord"] = relationship()
    calculation_policy: Mapped["CalculationPolicyRecord"] = relationship()
    matches: Mapped[list["TransactionMatchRecord"]] = relationship(
        back_populates="reconciliation_run",
        cascade="all, delete-orphan",
        order_by="TransactionMatchRecord.id",
    )
    exceptions: Mapped[list["ReconciliationExceptionRecord"]] = relationship(
        back_populates="reconciliation_run",
        cascade="all, delete-orphan",
        order_by="ReconciliationExceptionRecord.id",
    )
    balance_points: Mapped[list["ReconciliationBalancePointRecord"]] = relationship(
        back_populates="reconciliation_run",
        cascade="all, delete-orphan",
        order_by="ReconciliationBalancePointRecord.sequence_number",
    )
    audit_logs: Mapped[list["AuditLogRecord"]] = relationship(
        back_populates="reconciliation_run",
        cascade="all, delete-orphan",
        order_by="AuditLogRecord.id",
    )


class TransactionMatchRecord(Base):
    """Persisted match linkage between Shadow Ledger event and/or posted transaction."""

    __tablename__ = "transaction_matches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    reconciliation_run_id: Mapped[int] = mapped_column(
        ForeignKey("reconciliation_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    shadow_event_id: Mapped[int | None] = mapped_column(
        ForeignKey("shadow_ledger_events.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    posted_transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("posted_transactions.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    match_status: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence_level: Mapped[str] = mapped_column(String(16), nullable=False)
    matched_amount: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    difference_amount: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    difference_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    allocated_principal: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    allocated_interest: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    allocated_fees: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    notes: Mapped[str] = mapped_column(String(500), nullable=False, default="")

    reconciliation_run: Mapped[ReconciliationRunRecord] = relationship(
        back_populates="matches"
    )
    shadow_event: Mapped["ShadowLedgerEventRecord | None"] = relationship()
    posted_transaction: Mapped["PostedTransactionRecord | None"] = relationship()


class ReconciliationExceptionRecord(Base):
    """Persisted investigative exception generated during reconciliation."""

    __tablename__ = "reconciliation_exceptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    exception_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    reconciliation_run_id: Mapped[int] = mapped_column(
        ForeignKey("reconciliation_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    exception_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    shadow_event_id: Mapped[int | None] = mapped_column(
        ForeignKey("shadow_ledger_events.id", ondelete="CASCADE"),
        nullable=True,
    )
    posted_transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("posted_transactions.id", ondelete="CASCADE"),
        nullable=True,
    )
    expected_amount: Mapped[Decimal | None] = mapped_column(
        PrecisionDecimal(18, 6), nullable=True
    )
    actual_amount: Mapped[Decimal | None] = mapped_column(
        PrecisionDecimal(18, 6), nullable=True
    )
    difference_amount: Mapped[Decimal | None] = mapped_column(
        PrecisionDecimal(18, 6), nullable=True
    )
    expected_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    actual_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    difference_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")

    reconciliation_run: Mapped[ReconciliationRunRecord] = relationship(
        back_populates="exceptions"
    )
    shadow_event: Mapped["ShadowLedgerEventRecord | None"] = relationship()
    posted_transaction: Mapped["PostedTransactionRecord | None"] = relationship()


class ReconciliationBalancePointRecord(Base):
    """Persisted running-balance reconstruction timeline checkpoint."""

    __tablename__ = "reconciliation_balance_points"
    __table_args__ = (
        UniqueConstraint(
            "reconciliation_run_id",
            "sequence_number",
            name="uq_reconciliation_balance_points_run_seq",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reconciliation_run_id: Mapped[int] = mapped_column(
        ForeignKey("reconciliation_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    event_date: Mapped[date] = mapped_column(Date, nullable=False)
    source_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    source_reference: Mapped[str] = mapped_column(String(128), nullable=False)
    expected_principal_balance: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    reconstructed_principal_balance: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    interest_due: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    fee_due: Mapped[Decimal] = mapped_column(PrecisionDecimal(18, 6), nullable=False)
    unapplied_credit: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    advance_instalment_reserve: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    unreconciled_reversal_debit: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    unreconciled_refund_debit: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )

    reconciliation_run: Mapped[ReconciliationRunRecord] = relationship(
        back_populates="balance_points"
    )


class AuditLogRecord(Base):
    """Immutable audit execution log entry tied to a reconciliation run."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    audit_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    reconciliation_run_id: Mapped[int] = mapped_column(
        ForeignKey("reconciliation_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage: Mapped[str] = mapped_column(String(40), nullable=False)
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    details_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    reconciliation_run: Mapped[ReconciliationRunRecord] = relationship(
        back_populates="audit_logs"
    )
