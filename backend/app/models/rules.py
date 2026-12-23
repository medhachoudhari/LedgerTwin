"""SQLAlchemy 2.x ORM models for Catala-style prose-locked rule packs and Co-Lending runs."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.database.types import PrecisionDecimal


class RulePackRecord(TimestampMixin, Base):
    """Versioned container of prose-locked loan calculation rules."""

    __tablename__ = "rule_packs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pack_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    contract_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT")
    verification_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    verification_result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False, default="system")
    approved_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    clauses: Mapped[list["RuleClauseRecord"]] = relationship(
        back_populates="rule_pack",
        cascade="all, delete-orphan",
        order_by="RuleClauseRecord.priority.asc(), RuleClauseRecord.id.asc()",
    )


class RuleClauseRecord(TimestampMixin, Base):
    """Executable rule AST locked directly beneath its verbatim contract clause prose."""

    __tablename__ = "rule_clauses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    clause_uid: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    rule_pack_id: Mapped[int] = mapped_column(
        ForeignKey("rule_packs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_file: Mapped[str] = mapped_column(String(255), nullable=False)
    page: Mapped[int] = mapped_column(Integer, nullable=False)
    clause_text: Mapped[str] = mapped_column(Text, nullable=False)
    clause_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    rounding_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    day_count_convention: Mapped[str] = mapped_column(String(32), nullable=False)
    cap_or_floor: Mapped[str | None] = mapped_column(Text, nullable=True)
    exception_condition: Mapped[str | None] = mapped_column(Text, nullable=True)
    rule_ast_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")

    status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT")
    is_ai_suggested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_ambiguous: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    rule_pack: Mapped[RulePackRecord] = relationship(back_populates="clauses")


class CoLendingReconciliationRecord(TimestampMixin, Base):
    """Persisted Quad-Twin Co-Lending reconciliation summary (Jan 1, 2026 Directions)."""

    __tablename__ = "colending_reconciliations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    loan_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    principal_amount: Mapped[Decimal] = mapped_column(PrecisionDecimal(18, 6), nullable=False)
    bank_share_pct: Mapped[Decimal] = mapped_column(PrecisionDecimal(10, 4), nullable=False)
    nbfc_share_pct: Mapped[Decimal] = mapped_column(PrecisionDecimal(10, 4), nullable=False)
    bank_rate_pct: Mapped[Decimal] = mapped_column(PrecisionDecimal(10, 4), nullable=False)
    nbfc_rate_pct: Mapped[Decimal] = mapped_column(PrecisionDecimal(10, 4), nullable=False)
    blended_rate_pct: Mapped[Decimal] = mapped_column(PrecisionDecimal(10, 4), nullable=False)
    month_1_borrower_interest: Mapped[Decimal] = mapped_column(PrecisionDecimal(18, 6), nullable=False)
    month_1_bank_interest: Mapped[Decimal] = mapped_column(PrecisionDecimal(18, 6), nullable=False)
    month_1_nbfc_interest: Mapped[Decimal] = mapped_column(PrecisionDecimal(18, 6), nullable=False)
    month_1_rounding_delta: Mapped[Decimal] = mapped_column(PrecisionDecimal(18, 6), nullable=False)
    summary_json: Mapped[str] = mapped_column(Text, nullable=False)
