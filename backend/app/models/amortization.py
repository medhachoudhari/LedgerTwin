"""SQLAlchemy 2.x ORM models for persisted amortisation schedule runs and items."""

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Date, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.database.types import PrecisionDecimal

if TYPE_CHECKING:
    from app.models.loan_contract import CalculationPolicyRecord, LoanContractRecord


class AmortizationScheduleRunRecord(TimestampMixin, Base):
    """Persisted summary of a generated amortisation schedule bound to a policy snapshot."""

    __tablename__ = "amortization_schedule_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    loan_contract_id: Mapped[int] = mapped_column(
        ForeignKey("loan_contracts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    calculation_policy_id: Mapped[int] = mapped_column(
        ForeignKey("calculation_policies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    emi_amount: Mapped[Decimal] = mapped_column(PrecisionDecimal(18, 6), nullable=False)
    total_interest: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    total_principal: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    total_payable: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    final_instalment_adjustment: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    is_latest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    contract: Mapped["LoanContractRecord"] = relationship(
        back_populates="schedule_runs"
    )
    calculation_policy: Mapped["CalculationPolicyRecord"] = relationship()
    items: Mapped[list["ExpectedScheduleItemRecord"]] = relationship(
        back_populates="schedule_run",
        cascade="all, delete-orphan",
        order_by="ExpectedScheduleItemRecord.instalment_number",
    )


class ExpectedScheduleItemRecord(Base):
    """Persisted instalment line item belonging to an amortisation schedule run."""

    __tablename__ = "expected_schedule_items"
    __table_args__ = (
        UniqueConstraint(
            "schedule_run_id",
            "instalment_number",
            name="uq_expected_schedule_items_run_instalment",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    schedule_run_id: Mapped[int] = mapped_column(
        ForeignKey("amortization_schedule_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    instalment_number: Mapped[int] = mapped_column(Integer, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    opening_balance: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    scheduled_payment: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    principal_component: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    interest_component: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    closing_balance: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )
    rounding_adjustment: Mapped[Decimal] = mapped_column(
        PrecisionDecimal(18, 6), nullable=False
    )

    schedule_run: Mapped[AmortizationScheduleRunRecord] = relationship(
        back_populates="items"
    )
