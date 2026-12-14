"""REST API endpoints for CSV transaction ingestion and batch tracking."""

from datetime import date
import json

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import TransactionIngestionError
from app.database.session import get_db
from app.models.transaction import IngestionBatchRecord, PostedTransactionRecord
from app.schemas.transaction import (
    DuplicateRowNoticeResponse,
    IngestionBatchResponse,
    PostedTransactionResponse,
    RowValidationErrorResponse,
    TransactionImportResponse,
    TransactionListResponse,
)
from app.services.contract.repository import ContractRepository
from app.services.transactions.domain import (
    CsvColumnMapping,
    ImportStatus,
    TransactionType,
)
from app.services.transactions.repository import TransactionRepository
from app.services.transactions.service import TransactionIngestionService

contract_transactions_router = APIRouter(
    prefix="/contracts", tags=["Transaction Ingestion"]
)
batches_router = APIRouter(
    prefix="/ingestion-batches", tags=["Transaction Ingestion"]
)


def _to_transaction_response(
    record: PostedTransactionRecord,
) -> PostedTransactionResponse:
    return PostedTransactionResponse(
        transaction_id=record.transaction_id,
        contract_id=record.contract_id,
        external_reference=record.external_reference,
        transaction_date=record.transaction_date,
        value_date=record.value_date,
        transaction_type=TransactionType(record.transaction_type),
        amount=record.amount,
        currency=record.currency,
        description=record.description,
        source_file=record.source_file,
        source_row_number=record.source_row_number,
        ingestion_batch_id=record.ingestion_batch_id,
        created_at=record.created_at,
    )


def _to_batch_response(record: IngestionBatchRecord) -> IngestionBatchResponse:
    row_errors = [
        RowValidationErrorResponse.model_validate(item)
        for item in json.loads(record.row_errors_json)
    ]
    duplicate_notices = [
        DuplicateRowNoticeResponse.model_validate(item)
        for item in json.loads(record.duplicate_notices_json)
    ]
    return IngestionBatchResponse(
        batch_id=record.batch_id,
        contract_id=record.contract.contract_id,
        source_filename=record.source_filename,
        imported_at=record.imported_at,
        total_rows=record.total_rows,
        accepted_rows=record.accepted_rows,
        rejected_rows=record.rejected_rows,
        duplicate_rows=record.duplicate_rows,
        import_status=ImportStatus(record.import_status),
        row_errors=row_errors,
        duplicate_notices=duplicate_notices,
    )


def _parse_column_mapping(
    column_mapping_json: str | None,
    date_format: str,
) -> CsvColumnMapping:
    if column_mapping_json is None or not column_mapping_json.strip():
        return CsvColumnMapping.from_overrides(None, date_format=date_format)
    try:
        parsed = json.loads(column_mapping_json)
    except json.JSONDecodeError as exc:
        raise TransactionIngestionError(
            "column_mapping must be valid JSON.",
            error_code="INVALID_COLUMN_MAPPING_JSON",
            details={"reason": str(exc)},
        ) from exc
    if not isinstance(parsed, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in parsed.items()
    ):
        raise TransactionIngestionError(
            "column_mapping must be a JSON object mapping field names to CSV headers.",
            error_code="INVALID_COLUMN_MAPPING_FORMAT",
        )
    return CsvColumnMapping.from_overrides(parsed, date_format=date_format)


@contract_transactions_router.post(
    "/{contract_id}/transactions/import",
    response_model=TransactionImportResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Import lender statement transactions from a CSV file",
)
async def import_contract_transactions(
    contract_id: str,
    file: UploadFile = File(...),
    column_mapping: str | None = Form(default=None),
    date_format: str = Form(default="%Y-%m-%d"),
    strict_mode: bool = Form(default=False),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TransactionImportResponse:
    """Validate, deduplicate, and ingest CSV transactions for a loan contract."""
    contract_repo = ContractRepository(db)
    contract_record = contract_repo.get_record_by_contract_id(contract_id)
    domain_contract = contract_repo.to_domain(contract_record)

    mapping = _parse_column_mapping(column_mapping, date_format)
    max_bytes = settings.max_csv_upload_bytes
    raw_bytes = await file.read(max_bytes + 1)
    if len(raw_bytes) > max_bytes:
        raise TransactionIngestionError(
            f"CSV upload exceeds maximum allowed size ({max_bytes} bytes).",
            error_code="CSV_FILE_TOO_LARGE",
            details={"max_bytes": max_bytes},
        )
    source_filename = file.filename or "uploaded_transactions.csv"

    tx_repo = TransactionRepository(db)
    existing_fingerprints = tx_repo.get_existing_fingerprints(contract_record.id)

    service = TransactionIngestionService()
    result = service.ingest_csv_bytes(
        raw_bytes=raw_bytes,
        source_filename=source_filename,
        contract=domain_contract,
        column_mapping=mapping,
        existing_fingerprints=existing_fingerprints,
        max_bytes=max_bytes,
        max_rows=settings.max_csv_rows,
    )

    if strict_mode and result.rejected_rows > 0:
        raise TransactionIngestionError(
            f"Strict import rejected due to {result.rejected_rows} invalid row(s); "
            "no transactions were persisted.",
            error_code="STRICT_IMPORT_VALIDATION_FAILED",
            details={
                "rejected_rows": result.rejected_rows,
                "row_errors": [
                    {
                        "row_number": err.row_number,
                        "field": err.field,
                        "error_code": err.error_code,
                        "message": err.message,
                    }
                    for err in result.row_errors
                ],
            },
        )

    batch_record = tx_repo.save_ingestion_result(contract_record, result)
    return TransactionImportResponse(
        batch=_to_batch_response(batch_record),
        empty_rows_skipped=result.empty_rows_skipped,
        accepted_transactions=[
            _to_transaction_response(tx) for tx in batch_record.transactions
        ],
    )


@contract_transactions_router.get(
    "/{contract_id}/transactions",
    response_model=TransactionListResponse,
    summary="List ingested posted transactions for a loan contract",
)
def list_contract_transactions(
    contract_id: str,
    transaction_type: TransactionType | None = Query(default=None),
    batch_id: str | None = Query(default=None),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
) -> TransactionListResponse:
    """Return ingested posted transactions for a contract ordered chronologically."""
    tx_repo = TransactionRepository(db)
    records = tx_repo.list_transactions(
        contract_id,
        transaction_type=transaction_type,
        batch_id=batch_id,
        from_date=from_date,
        to_date=to_date,
    )
    return TransactionListResponse(
        contract_id=contract_id,
        total_count=len(records),
        transactions=[_to_transaction_response(r) for r in records],
    )


@batches_router.get(
    "/{batch_id}",
    response_model=IngestionBatchResponse,
    summary="Retrieve ingestion batch metadata and validation details",
)
def get_ingestion_batch(
    batch_id: str,
    db: Session = Depends(get_db),
) -> IngestionBatchResponse:
    """Fetch a persisted ingestion batch record by batch_id."""
    tx_repo = TransactionRepository(db)
    record = tx_repo.get_batch_by_id(batch_id)
    return _to_batch_response(record)
