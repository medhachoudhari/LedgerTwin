"""Pydantic v2 API schemas for transaction ingestion, batches, and queries."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.services.transactions.domain import ImportStatus, TransactionType


class RowValidationErrorResponse(BaseModel):
    """Row-level CSV validation error with exact physical line number."""

    row_number: int
    field: str
    error_code: str
    message: str
    raw_row: dict[str, str]


class DuplicateRowNoticeResponse(BaseModel):
    """Details of a duplicate source row skipped during CSV ingestion."""

    row_number: int
    duplicate_kind: str
    fingerprint: str
    existing_transaction_id: str
    message: str


class IngestionBatchResponse(BaseModel):
    """Summary of an ingestion batch execution."""

    model_config = ConfigDict(from_attributes=True)

    batch_id: str
    contract_id: str
    source_filename: str
    imported_at: datetime
    total_rows: int
    accepted_rows: int
    rejected_rows: int
    duplicate_rows: int
    import_status: ImportStatus
    row_errors: list[RowValidationErrorResponse]
    duplicate_notices: list[DuplicateRowNoticeResponse]


class PostedTransactionResponse(BaseModel):
    """Persisted transaction record response."""

    model_config = ConfigDict(from_attributes=True)

    transaction_id: str
    contract_id: str
    external_reference: str | None = None
    transaction_date: date
    value_date: date | None = None
    transaction_type: TransactionType
    amount: Decimal
    currency: str
    description: str | None = None
    source_file: str
    source_row_number: int
    ingestion_batch_id: str
    created_at: datetime


class TransactionImportResponse(BaseModel):
    """Complete result returned by CSV transaction import."""

    batch: IngestionBatchResponse
    empty_rows_skipped: int
    accepted_transactions: list[PostedTransactionResponse]


class TransactionListResponse(BaseModel):
    """Collection of posted transactions for a contract."""

    contract_id: str
    total_count: int
    transactions: list[PostedTransactionResponse]
