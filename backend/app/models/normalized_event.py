"""Idempotent normalized financial event ORM model."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.types import PrecisionDecimal

if TYPE_CHECKING:
    from app.models.loan_contract import LoanContractRecord


class NormalizedEventRecord(Base):
    """Normalized ledger/statement event protected by a composite idempotency key."""

    __tablename__ = "normalized_events"
    __table_args__ = (
        Index(
            "ix_normalized_events_idempotency",
            "portfolio_id",
            "correlation_id",
            "reference_type",
            "reference_id",
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_uid: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    portfolio_id: Mapped[str] = mapped_column(String(64), nullable=False, default="DEFAULT")
    correlation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    reference_type: Mapped[str] = mapped_column(String(64), nullable=False)
    reference_id: Mapped[str] = mapped_column(String(128), nullable=False)
    loan_contract_id: Mapped[int | None] = mapped_column(
        ForeignKey("loan_contracts.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    event_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(PrecisionDecimal(18, 6), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    contract: Mapped["LoanContractRecord | None"] = relationship()
