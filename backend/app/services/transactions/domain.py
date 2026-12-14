"""Pure domain models for posted transaction ingestion and batch tracking."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from app.core.exceptions import TransactionIngestionError
from app.services.contract.domain import ensure_strict_decimal


class TransactionType(str, Enum):
    """Supported transaction types for ingested lender statements."""

    PAYMENT = "PAYMENT"
    PRINCIPAL_ADJUSTMENT = "PRINCIPAL_ADJUSTMENT"
    INTEREST_CHARGE = "INTEREST_CHARGE"
    FEE_CHARGE = "FEE_CHARGE"
    LATE_FEE = "LATE_FEE"
    REVERSAL = "REVERSAL"
    REFUND = "REFUND"
    OTHER = "OTHER"


class ImportStatus(str, Enum):
    """Summary status of a CSV transaction ingestion batch."""

    COMPLETED = "COMPLETED"
    COMPLETED_WITH_DUPLICATES = "COMPLETED_WITH_DUPLICATES"
    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"
    DUPLICATE_BATCH = "DUPLICATE_BATCH"
    FAILED = "FAILED"


@dataclass(frozen=True)
class CsvColumnMapping:
    """Configurable mapping from canonical LedgerTwin fields to CSV column headers."""

    transaction_date: str = "transaction_date"
    transaction_type: str = "transaction_type"
    amount: str = "amount"
    currency: str = "currency"
    external_reference: str = "external_reference"
    value_date: str = "value_date"
    description: str = "description"
    date_format: str = "%Y-%m-%d"
    custom_optional_fields: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        required_pairs = (
            ("transaction_date", self.transaction_date),
            ("transaction_type", self.transaction_type),
            ("amount", self.amount),
            ("currency", self.currency),
        )
        for field_name, col_name in required_pairs:
            cleaned = col_name.strip()
            if not cleaned:
                raise TransactionIngestionError(
                    f"Column mapping for '{field_name}' must not be blank.",
                    details={"field": field_name},
                )
            object.__setattr__(self, field_name, cleaned)

        for opt_name in ("external_reference", "value_date", "description"):
            val = getattr(self, opt_name)
            object.__setattr__(self, opt_name, val.strip())

        if not self.date_format.strip():
            raise TransactionIngestionError("date_format must not be blank.")

    @classmethod
    def from_overrides(
        cls,
        overrides: dict[str, str] | None = None,
        *,
        date_format: str = "%Y-%m-%d",
    ) -> "CsvColumnMapping":
        """Build a CsvColumnMapping from optional user-supplied header overrides."""
        if not overrides:
            return cls(date_format=date_format)

        allowed_fields = {
            "transaction_date",
            "transaction_type",
            "amount",
            "currency",
            "external_reference",
            "value_date",
            "description",
        }
        unknown_keys = sorted(set(overrides.keys()) - allowed_fields)
        if unknown_keys:
            raise TransactionIngestionError(
                f"Unknown column_mapping keys: {unknown_keys}.",
                details={"unknown_keys": unknown_keys, "allowed": sorted(allowed_fields)},
            )

        optional_keys = {"external_reference", "value_date", "description"}
        custom_opt = frozenset(k for k in overrides if k in optional_keys)
        return cls(
            transaction_date=overrides.get("transaction_date", "transaction_date"),
            transaction_type=overrides.get("transaction_type", "transaction_type"),
            amount=overrides.get("amount", "amount"),
            currency=overrides.get("currency", "currency"),
            external_reference=overrides.get("external_reference", "external_reference"),
            value_date=overrides.get("value_date", "value_date"),
            description=overrides.get("description", "description"),
            date_format=date_format,
            custom_optional_fields=custom_opt,
        )


@dataclass(frozen=True)
class PostedTransaction:
    """Validated domain entity representing a single ingested statement transaction."""

    transaction_id: str
    contract_id: str
    external_reference: str | None
    transaction_date: date
    value_date: date | None
    transaction_type: TransactionType
    amount: Decimal
    currency: str
    description: str | None
    source_file: str
    source_row_number: int
    ingestion_batch_id: str
    row_fingerprint: str
    created_at: datetime

    def __post_init__(self) -> None:
        amt = ensure_strict_decimal(self.amount, "amount")
        if amt <= Decimal("0"):
            raise TransactionIngestionError(
                "Transaction amount must be strictly positive.",
                details={"amount": str(amt)},
            )
        if self.source_row_number < 2:
            raise TransactionIngestionError(
                "source_row_number must be >= 2 (row 1 is CSV header).",
                details={"source_row_number": self.source_row_number},
            )


@dataclass(frozen=True)
class RowValidationError:
    """Structured row-level validation failure with exact CSV row number."""

    row_number: int
    field: str
    error_code: str
    message: str
    raw_row: dict[str, str]


@dataclass(frozen=True)
class DuplicateRowNotice:
    """Structured notice for a detected duplicate source row."""

    row_number: int
    duplicate_kind: str
    fingerprint: str
    existing_transaction_id: str
    message: str


@dataclass(frozen=True)
class CsvIngestionResult:
    """Complete deterministic output of parsing and validating a CSV import."""

    batch_id: str
    contract_id: str
    source_filename: str
    imported_at: datetime
    total_rows: int
    accepted_rows: int
    rejected_rows: int
    duplicate_rows: int
    empty_rows_skipped: int
    import_status: ImportStatus
    accepted_transactions: tuple[PostedTransaction, ...]
    row_errors: tuple[RowValidationError, ...]
    duplicate_notices: tuple[DuplicateRowNotice, ...]
