"""SQLAlchemy model for user-supplied benchmark-rate history (no values are bundled)."""

from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import Date, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.database.types import PrecisionDecimal


class BenchmarkRateRecord(Base):
    """One sourced benchmark rate effective from a date. Rows are never silently overwritten."""

    __tablename__ = "benchmark_rates"
    __table_args__ = (
        UniqueConstraint("benchmark_name", "effective_date", name="uq_benchmark_name_effective_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    benchmark_name: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    rate_percent: Mapped[Decimal] = mapped_column(PrecisionDecimal(precision=9, scale=4), nullable=False)
    source_reference: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_rate_text: Mapped[str] = mapped_column(String(32), nullable=False)
    import_batch_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    source_row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
