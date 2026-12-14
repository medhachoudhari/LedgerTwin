"""SQLAlchemy 2.x ORM models for independent Shadow Ledger runs and events."""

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
    from app.models.amortization import AmortizationScheduleRunRecord
    from app.models.loan_contract import CalculationPolicyRecord, LoanContractRecord


class ShadowLedgerRunRecord(Base):
    """Immutable historical record of a Shadow Ledger generation run."""

    __tablename__ = "shadow_ledger_runs"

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
    calculation_policy_id: Mapped[int] = mapped_column(
        ForeignKey("calculation_policies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    schedule_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("amortization_schedule_runs.id", ondelete="CASCADE"),
        nullable=True,
    )
    contract_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    contract_snapshot_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    total_events: Mapped[int] = mapped_column(Integer, nullable=False)
    emi_amount: Mapped[Decimal] = mapped_column(PrecisionDecimal(18, 6), nullable=False)
    total_expected_principal: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    total_expected_interest: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    total_expected_fees: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    total_expected_payable: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    final_instalment_adjustment: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    generation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    is_latest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    contract: Mapped["LoanContractRecord"] = relationship(
        back_populates="shadow_ledger_runs"
    )
    calculation_policy: Mapped["CalculationPolicyRecord"] = relationship()
    schedule_run: Mapped["AmortizationScheduleRunRecord | None"] = relationship()
    events: Mapped[list["ShadowLedgerEventRecord"]] = relationship(
        back_populates="shadow_ledger_run",
        cascade="all, delete-orphan",
        order_by="ShadowLedgerEventRecord.event_sequence",
    )


class ShadowLedgerEventRecord(Base):
    """Single expected financial event inside an immutable Shadow Ledger run."""

    __tablename__ = "shadow_ledger_events"
    __table_args__ = (
        UniqueConstraint(
            "shadow_ledger_run_id",
            "event_sequence",
            name="uq_shadow_ledger_events_run_seq",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    shadow_ledger_run_id: Mapped[int] = mapped_column(
        ForeignKey("shadow_ledger_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    loan_contract_id: Mapped[int] = mapped_column(
        ForeignKey("loan_contracts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    contract_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    event_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    expected_amount: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    principal_component: Mapped[Decimal | None] = mapped_column(
        PrecisionDecimal(18, 6), nullable=True
    )
    interest_component: Mapped[Decimal | None] = mapped_column(
        PrecisionDecimal(18, 6), nullable=True
    )
    opening_principal_balance: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    closing_principal_balance: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    rounding_adjustment: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    schedule_reference: Mapped[str] = mapped_column(String(64), nullable=False)
    instalment_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fee_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    shadow_ledger_run: Mapped[ShadowLedgerRunRecord] = relationship(
        back_populates="events"
    )
