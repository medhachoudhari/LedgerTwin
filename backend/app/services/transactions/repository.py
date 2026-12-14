"""SQLAlchemy persistence repository for transaction ingestion batches and records."""

from dataclasses import asdict
from datetime import date
import json

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import ResourceNotFoundError, TransactionIngestionError
from app.models.loan_contract import LoanContractRecord
from app.models.transaction import IngestionBatchRecord, PostedTransactionRecord
from app.services.transactions.domain import (
    CsvIngestionResult,
    PostedTransaction,
    TransactionType,
)


class TransactionRepository:
    """Handles persistence and retrieval of ingestion batches and posted transactions."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_existing_fingerprints(self, loan_contract_id: int) -> dict[str, str]:
        """Return mapping of row_fingerprint -> transaction_id for a contract."""
        stmt = select(
            PostedTransactionRecord.row_fingerprint,
            PostedTransactionRecord.transaction_id,
        ).where(PostedTransactionRecord.loan_contract_id == loan_contract_id)
        rows = self.db.execute(stmt).all()
        return {fp: txn_id for fp, txn_id in rows}

    def save_ingestion_result(
        self,
        contract_record: LoanContractRecord,
        result: CsvIngestionResult,
    ) -> IngestionBatchRecord:
        """Persist an ingestion batch and accepted transactions atomically."""
        errors_payload = [asdict(err) for err in result.row_errors]
        duplicates_payload = [asdict(dup) for dup in result.duplicate_notices]

        batch_record = IngestionBatchRecord(
            batch_id=result.batch_id,
            loan_contract_id=contract_record.id,
            source_filename=result.source_filename,
            imported_at=result.imported_at,
            total_rows=result.total_rows,
            accepted_rows=result.accepted_rows,
            rejected_rows=result.rejected_rows,
            duplicate_rows=result.duplicate_rows,
            import_status=result.import_status.value,
            row_errors_json=json.dumps(errors_payload),
            duplicate_notices_json=json.dumps(duplicates_payload),
        )
        for txn in result.accepted_transactions:
            batch_record.transactions.append(
                PostedTransactionRecord(
                    transaction_id=txn.transaction_id,
                    loan_contract_id=contract_record.id,
                    contract_id=txn.contract_id,
                    external_reference=txn.external_reference,
                    transaction_date=txn.transaction_date,
                    value_date=txn.value_date,
                    transaction_type=txn.transaction_type.value,
                    amount=txn.amount,
                    currency=txn.currency,
                    description=txn.description,
                    source_file=txn.source_file,
                    source_row_number=txn.source_row_number,
                    ingestion_batch_id=result.batch_id,
                    row_fingerprint=txn.row_fingerprint,
                    created_at=txn.created_at,
                )
            )

        try:
            self.db.add(batch_record)
            self.db.commit()
        except SQLAlchemyError as exc:
            self.db.rollback()
            raise TransactionIngestionError(
                "Database error while saving ingested transactions; rolled back batch.",
                error_code="INGESTION_PERSISTENCE_ERROR",
                details={"batch_id": result.batch_id, "reason": str(exc)},
            ) from exc

        return self.get_batch_by_id(result.batch_id)

    def list_transactions(
        self,
        contract_id: str,
        *,
        transaction_type: TransactionType | None = None,
        batch_id: str | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> list[PostedTransactionRecord]:
        """List persisted posted transactions for a validated contract."""
        contract_exists = self.db.scalar(
            select(LoanContractRecord.id).where(
                LoanContractRecord.contract_id == contract_id
            )
        )
        if contract_exists is None:
            raise ResourceNotFoundError(
                f"Contract '{contract_id}' was not found.",
                details={"contract_id": contract_id},
            )

        stmt = select(PostedTransactionRecord).where(
            PostedTransactionRecord.contract_id == contract_id
        )
        if transaction_type is not None:
            stmt = stmt.where(
                PostedTransactionRecord.transaction_type == transaction_type.value
            )
        if batch_id is not None:
            stmt = stmt.where(PostedTransactionRecord.ingestion_batch_id == batch_id)
        if from_date is not None:
            stmt = stmt.where(PostedTransactionRecord.transaction_date >= from_date)
        if to_date is not None:
            stmt = stmt.where(PostedTransactionRecord.transaction_date <= to_date)

        stmt = stmt.order_by(
            PostedTransactionRecord.transaction_date.asc(),
            PostedTransactionRecord.source_row_number.asc(),
            PostedTransactionRecord.id.asc(),
        )
        return list(self.db.scalars(stmt).all())

    def get_batch_by_id(self, batch_id: str) -> IngestionBatchRecord:
        """Retrieve an ingestion batch record with its contract relation."""
        stmt = (
            select(IngestionBatchRecord)
            .where(IngestionBatchRecord.batch_id == batch_id)
            .options(selectinload(IngestionBatchRecord.contract))
        )
        record = self.db.scalar(stmt)
        if record is None:
            raise ResourceNotFoundError(
                f"Ingestion batch '{batch_id}' was not found.",
                details={"batch_id": batch_id},
            )
        return record

    @staticmethod
    def to_domain(record: PostedTransactionRecord) -> PostedTransaction:
        """Convert a persisted PostedTransactionRecord into an immutable domain model."""
        return PostedTransaction(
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
            row_fingerprint=record.row_fingerprint,
            created_at=record.created_at,
        )
