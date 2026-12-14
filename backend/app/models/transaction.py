"""SQLAlchemy 2.x ORM models for transaction ingestion batches and posted transactions."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.types import PrecisionDecimal

if TYPE_CHECKING:
    from app.models.loan_contract import LoanContractRecord


class IngestionBatchRecord(Base):
    """Audit record for a single CSV transaction import execution."""

    __tablename__ = "ingestion_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    loan_contract_id: Mapped[int] = mapped_column(
        ForeignKey("loan_contracts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    accepted_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    rejected_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    duplicate_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    import_status: Mapped[str] = mapped_column(String(40), nullable=False)
    row_errors_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    duplicate_notices_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )

    contract: Mapped["LoanContractRecord"] = relationship(
        back_populates="ingestion_batches"
    )
    transactions: Mapped[list["PostedTransactionRecord"]] = relationship(
        back_populates="ingestion_batch",
        cascade="all, delete-orphan",
        order_by="PostedTransactionRecord.source_row_number",
    )


class PostedTransactionRecord(Base):
    """Persisted transaction record imported from a lender statement CSV."""

    __tablename__ = "posted_transactions"
    __table_args__ = (
        UniqueConstraint(
            "loan_contract_id",
            "row_fingerprint",
            name="uq_posted_transactions_contract_fingerprint",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    loan_contract_id: Mapped[int] = mapped_column(
        ForeignKey("loan_contracts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    contract_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    external_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    transaction_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    value_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    transaction_type: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal] = mapped_column(PrecisionDecimal(18, 6), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_file: Mapped[str] = mapped_column(String(255), nullable=False)
    source_row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    ingestion_batch_id: Mapped[str] = mapped_column(
        ForeignKey("ingestion_batches.batch_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    row_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    contract: Mapped["LoanContractRecord"] = relationship(
        back_populates="posted_transactions"
    )
    ingestion_batch: Mapped[IngestionBatchRecord] = relationship(
        back_populates="transactions"
    )
