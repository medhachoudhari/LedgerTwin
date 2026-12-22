"""Models for uploaded contract documents and the terms proposed from them."""

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, deferred, mapped_column

from app.database.base import Base
from app.database.types import PrecisionDecimal


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ContractDocumentRecord(Base):
    """An uploaded borrower document. The original bytes are kept so every proposed term can be traced to its source.

    No delete endpoint exists: documents are evidence referenced by reports. Access requires sign-in; there is no
    per-user ownership and the bytes are not encrypted at rest.
    """

    __tablename__ = "contract_documents"
    __table_args__ = (UniqueConstraint("loan_contract_id", "sha256", name="uq_document_contract_sha"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    loan_contract_id: Mapped[int] = mapped_column(ForeignKey("loan_contracts.id", ondelete="CASCADE"), nullable=False, index=True)
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False)
    text_status: Mapped[str] = mapped_column(String(24), nullable=False)  # TEXT_EXTRACTED | NO_TEXT_LAYER
    extraction_method: Mapped[str] = mapped_column(String(24), nullable=False, default="text_layer", server_default="'text_layer'")
    ocr_confidence: Mapped[Decimal | None] = mapped_column(PrecisionDecimal(6, 2), nullable=True)
    ocr_status: Mapped[str] = mapped_column(String(24), nullable=False, default="NOT_NEEDED", server_default="'NOT_NEEDED'")
    review_status: Mapped[str] = mapped_column(String(24), nullable=False, default="NOT_REQUIRED", server_default="'NOT_REQUIRED'")
    pages_json: Mapped[str] = deferred(mapped_column(Text, nullable=False, default="[]"))
    content: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))
    uploaded_by: Mapped[str | None] = mapped_column(String(254), nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class DocumentExtractionRecord(Base):
    """A term PROPOSED from a document. It has no effect until a person accepts it and applies it to the rate terms."""

    __tablename__ = "document_extractions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    extraction_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    document_pk: Mapped[int] = mapped_column(ForeignKey("contract_documents.id", ondelete="CASCADE"), nullable=False, index=True)
    term: Mapped[str] = mapped_column(String(32), nullable=False)
    pattern_id: Mapped[str] = mapped_column(String(48), nullable=False)
    raw_match: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized: Mapped[str] = mapped_column(String(255), nullable=False)
    page: Mapped[int] = mapped_column(Integer, nullable=False)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)
    clause: Mapped[str | None] = mapped_column(String(32), nullable=True)
    context: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    applies_to_rate_terms: Mapped[bool] = mapped_column(Boolean, nullable=False)
    review_status: Mapped[str] = mapped_column(String(24), nullable=False, default="REVIEW_REQUIRED", server_default="'REVIEW_REQUIRED'")
    decision: Mapped[str] = mapped_column(String(12), nullable=False, default="PENDING")  # PENDING | ACCEPTED | REJECTED
    user_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    user_normalized: Mapped[str | None] = mapped_column(String(255), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(254), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
