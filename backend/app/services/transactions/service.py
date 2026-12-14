"""Posted transaction CSV ingestion and duplicate-detection service (Phase 2)."""

from collections.abc import Mapping
import csv
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import io
import re
from uuid import uuid4

import pandas as pd

from app.core.exceptions import TransactionIngestionError
from app.services.contract.domain import LoanContract
from app.services.transactions.domain import (
    CsvColumnMapping,
    CsvIngestionResult,
    DuplicateRowNotice,
    ImportStatus,
    PostedTransaction,
    RowValidationError,
    TransactionType,
)
from app.utils.decimal_math import quantize_money

_STRICT_DECIMAL_PATTERN = re.compile(r"^[+-]?\d+(?:\.\d+)?$")


def compute_row_fingerprint(
    *,
    contract_id: str,
    external_reference: str | None,
    transaction_date: date,
    value_date: date | None,
    transaction_type: TransactionType,
    amount: Decimal,
    currency: str,
    description: str | None,
) -> str:
    """Compute a deterministic SHA-256 content fingerprint for duplicate detection.

    Deliberately excludes ``source_file`` and ``source_row_number`` so:
    - Matching filenames alone never block genuinely new transactions.
    - Renamed files containing already-imported rows are still caught.
    - Identical amounts on different dates produce distinct fingerprints.
    """
    canonical_parts = (
        contract_id.strip(),
        (external_reference or "").strip(),
        transaction_date.isoformat(),
        value_date.isoformat() if value_date is not None else "",
        transaction_type.value,
        format(amount.normalize(), "f"),
        currency.strip().upper(),
        (description or "").strip(),
    )
    payload = "|".join(canonical_parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class TransactionIngestionService:
    """Ingests and validates CSV lender transaction statements into LedgerTwin."""

    @staticmethod
    def decode_csv_bytes(raw_bytes: bytes) -> str:
        """Decode UTF-8 or UTF-8-SIG (BOM) CSV bytes into text."""
        if not raw_bytes:
            raise TransactionIngestionError(
                "Uploaded CSV file is empty.",
                error_code="EMPTY_CSV_FILE",
            )
        try:
            return raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise TransactionIngestionError(
                "CSV file must be valid UTF-8 or UTF-8-SIG encoded text.",
                error_code="INVALID_ENCODING",
                details={"reason": str(exc)},
            ) from exc

    @staticmethod
    def _parse_csv_to_dataframe(
        csv_text: str,
        mapping: CsvColumnMapping,
        *,
        max_rows: int | None = None,
    ) -> tuple[pd.DataFrame, list[int], list[RowValidationError], int]:
        """Parse CSV text preserving 1-based line numbers and string cell types.

        Uses csv.reader first so completely empty rows and ragged column counts
        are tracked with exact physical CSV row numbers, then builds a Pandas
        DataFrame with ``dtype=str`` (no float coercion).
        """
        reader = csv.reader(io.StringIO(csv_text))
        try:
            raw_headers = next(reader)
        except StopIteration as exc:
            raise TransactionIngestionError(
                "CSV file contains no header row.",
                error_code="EMPTY_CSV_FILE",
            ) from exc
        except csv.Error as exc:
            raise TransactionIngestionError(
                f"Malformed CSV header structure: {exc}",
                error_code="MALFORMED_CSV_STRUCTURE",
                details={"reason": str(exc)},
            ) from exc

        headers = [h.strip() for h in raw_headers]
        if not any(headers):
            raise TransactionIngestionError(
                "CSV header row is blank.",
                error_code="EMPTY_CSV_HEADER",
            )
        if len(set(headers)) != len(headers):
            raise TransactionIngestionError(
                "CSV header contains duplicate column names.",
                error_code="DUPLICATE_CSV_HEADERS",
                details={"headers": headers},
            )

        required_cols = [
            mapping.transaction_date,
            mapping.transaction_type,
            mapping.amount,
            mapping.currency,
        ]
        for opt_field in mapping.custom_optional_fields:
            required_cols.append(getattr(mapping, opt_field))

        missing_cols = [col for col in required_cols if col not in headers]
        if missing_cols:
            raise TransactionIngestionError(
                f"Missing required CSV column(s): {missing_cols}.",
                error_code="MISSING_CSV_COLUMNS",
                details={"missing_columns": missing_cols, "found_headers": headers},
            )

        valid_rows: list[list[str]] = []
        line_numbers: list[int] = []
        structural_errors: list[RowValidationError] = []
        empty_rows_skipped = 0
        non_empty_count = 0

        try:
            for line_num, raw_row in enumerate(reader, start=2):
                if not raw_row or all(cell.strip() == "" for cell in raw_row):
                    empty_rows_skipped += 1
                    continue
                non_empty_count += 1
                if max_rows is not None and non_empty_count > max_rows:
                    raise TransactionIngestionError(
                        f"CSV exceeds maximum allowed row count ({max_rows}).",
                        error_code="CSV_ROW_LIMIT_EXCEEDED",
                        details={"max_rows": max_rows},
                    )
                if len(raw_row) != len(headers):
                    structural_errors.append(
                        RowValidationError(
                            row_number=line_num,
                            field="__row__",
                            error_code="COLUMN_COUNT_MISMATCH",
                            message=(
                                f"Row {line_num} has {len(raw_row)} column(s), "
                                f"expected {len(headers)}."
                            ),
                            raw_row={f"col_{i + 1}": v for i, v in enumerate(raw_row)},
                        )
                    )
                    continue
                valid_rows.append([cell.strip() for cell in raw_row])
                line_numbers.append(line_num)
        except csv.Error as exc:
            raise TransactionIngestionError(
                f"Malformed CSV structure: {exc}",
                error_code="MALFORMED_CSV_STRUCTURE",
                details={"reason": str(exc)},
            ) from exc

        df = pd.DataFrame(valid_rows, columns=headers, dtype="string").fillna("")
        return df, line_numbers, structural_errors, empty_rows_skipped

    def ingest_csv_bytes(
        self,
        *,
        raw_bytes: bytes,
        source_filename: str,
        contract: LoanContract,
        column_mapping: CsvColumnMapping | None = None,
        existing_fingerprints: Mapping[str, str] | None = None,
        batch_id: str | None = None,
        max_bytes: int | None = None,
        max_rows: int | None = None,
    ) -> CsvIngestionResult:
        """Parse, validate, and deduplicate CSV transaction records for a contract."""
        if max_bytes is not None and len(raw_bytes) > max_bytes:
            raise TransactionIngestionError(
                f"CSV upload exceeds maximum allowed size ({max_bytes} bytes).",
                error_code="CSV_FILE_TOO_LARGE",
                details={"max_bytes": max_bytes, "received_bytes": len(raw_bytes)},
            )

        cleaned_filename = source_filename.strip() or "uploaded_transactions.csv"
        mapping = column_mapping or CsvColumnMapping()
        existing_map = dict(existing_fingerprints or {})
        assigned_batch_id = batch_id or f"BATCH-{uuid4().hex[:12].upper()}"
        imported_at = datetime.now(timezone.utc)

        csv_text = self.decode_csv_bytes(raw_bytes)
        df, line_numbers, row_errors, empty_rows_skipped = self._parse_csv_to_dataframe(
            csv_text,
            mapping,
            max_rows=max_rows,
        )

        total_rows = len(line_numbers) + len(row_errors)
        if total_rows == 0:
            raise TransactionIngestionError(
                "CSV file contains a header row but no non-empty transaction rows.",
                error_code="NO_TRANSACTION_ROWS",
            )

        accepted: list[PostedTransaction] = []
        duplicates: list[DuplicateRowNotice] = []
        seen_in_file: dict[str, str] = {}

        precision = contract.rounding_policy.monetary_precision
        rounding_mode = contract.rounding_policy.rounding_mode

        has_ext_ref_col = mapping.external_reference in df.columns
        has_val_date_col = mapping.value_date in df.columns
        has_desc_col = mapping.description in df.columns

        for df_idx, row in df.iterrows():
            row_num = line_numbers[int(df_idx)]
            raw_dict = {str(col): str(row[col]) for col in df.columns}

            parsed, err = self._validate_row(
                row=raw_dict,
                row_number=row_num,
                contract=contract,
                mapping=mapping,
                has_ext_ref_col=has_ext_ref_col,
                has_val_date_col=has_val_date_col,
                has_desc_col=has_desc_col,
                precision=precision,
                rounding_mode=rounding_mode,
                source_filename=cleaned_filename,
                batch_id=assigned_batch_id,
                imported_at=imported_at,
            )
            if err is not None:
                row_errors.append(err)
                continue

            assert parsed is not None
            fp = parsed.row_fingerprint

            if fp in seen_in_file:
                existing_txn_id = seen_in_file[fp]
                duplicates.append(
                    DuplicateRowNotice(
                        row_number=row_num,
                        duplicate_kind="DUPLICATE_IN_FILE",
                        fingerprint=fp,
                        existing_transaction_id=existing_txn_id,
                        message=(
                            f"Row {row_num} duplicates an earlier row in this CSV "
                            f"(kept {existing_txn_id})."
                        ),
                    )
                )
                continue

            if fp in existing_map:
                existing_txn_id = existing_map[fp]
                duplicates.append(
                    DuplicateRowNotice(
                        row_number=row_num,
                        duplicate_kind="DUPLICATE_EXISTING_RECORD",
                        fingerprint=fp,
                        existing_transaction_id=existing_txn_id,
                        message=(
                            f"Row {row_num} matches already-ingested transaction "
                            f"'{existing_txn_id}'; original record preserved."
                        ),
                    )
                )
                continue

            seen_in_file[fp] = parsed.transaction_id
            accepted.append(parsed)

        row_errors.sort(key=lambda e: e.row_number)
        status = self._determine_import_status(
            accepted_count=len(accepted),
            rejected_count=len(row_errors),
            duplicate_count=len(duplicates),
        )

        return CsvIngestionResult(
            batch_id=assigned_batch_id,
            contract_id=contract.contract_id,
            source_filename=cleaned_filename,
            imported_at=imported_at,
            total_rows=total_rows,
            accepted_rows=len(accepted),
            rejected_rows=len(row_errors),
            duplicate_rows=len(duplicates),
            empty_rows_skipped=empty_rows_skipped,
            import_status=status,
            accepted_transactions=tuple(accepted),
            row_errors=tuple(row_errors),
            duplicate_notices=tuple(duplicates),
        )

    @staticmethod
    def _determine_import_status(
        *,
        accepted_count: int,
        rejected_count: int,
        duplicate_count: int,
    ) -> ImportStatus:
        if rejected_count == 0 and duplicate_count == 0 and accepted_count > 0:
            return ImportStatus.COMPLETED
        if rejected_count == 0 and duplicate_count > 0 and accepted_count > 0:
            return ImportStatus.COMPLETED_WITH_DUPLICATES
        if accepted_count > 0 and rejected_count > 0:
            return ImportStatus.PARTIAL_SUCCESS
        if accepted_count == 0 and rejected_count == 0 and duplicate_count > 0:
            return ImportStatus.DUPLICATE_BATCH
        return ImportStatus.FAILED

    @staticmethod
    def _validate_row(
        *,
        row: dict[str, str],
        row_number: int,
        contract: LoanContract,
        mapping: CsvColumnMapping,
        has_ext_ref_col: bool,
        has_val_date_col: bool,
        has_desc_col: bool,
        precision: int,
        rounding_mode,
        source_filename: str,
        batch_id: str,
        imported_at: datetime,
    ) -> tuple[PostedTransaction | None, RowValidationError | None]:
        # 1. transaction_date
        raw_txn_date = row[mapping.transaction_date].strip()
        if not raw_txn_date:
            return None, RowValidationError(
                row_number=row_number,
                field="transaction_date",
                error_code="MISSING_TRANSACTION_DATE",
                message=f"Row {row_number}: transaction_date is required.",
                raw_row=row,
            )
        try:
            txn_date = datetime.strptime(raw_txn_date, mapping.date_format).date()
        except ValueError:
            return None, RowValidationError(
                row_number=row_number,
                field="transaction_date",
                error_code="INVALID_TRANSACTION_DATE",
                message=(
                    f"Row {row_number}: invalid transaction_date '{raw_txn_date}' "
                    f"(expected format {mapping.date_format})."
                ),
                raw_row=row,
            )

        # 2. optional value_date
        val_date: date | None = None
        if has_val_date_col:
            raw_val_date = row[mapping.value_date].strip()
            if raw_val_date:
                try:
                    val_date = datetime.strptime(
                        raw_val_date, mapping.date_format
                    ).date()
                except ValueError:
                    return None, RowValidationError(
                        row_number=row_number,
                        field="value_date",
                        error_code="INVALID_VALUE_DATE",
                        message=(
                            f"Row {row_number}: invalid value_date '{raw_val_date}' "
                            f"(expected format {mapping.date_format})."
                        ),
                        raw_row=row,
                    )

        # 3. transaction_type
        raw_type = row[mapping.transaction_type].strip().upper()
        try:
            txn_type = TransactionType(raw_type)
        except ValueError:
            return None, RowValidationError(
                row_number=row_number,
                field="transaction_type",
                error_code="INVALID_TRANSACTION_TYPE",
                message=(
                    f"Row {row_number}: unsupported transaction_type "
                    f"'{row[mapping.transaction_type]}'."
                ),
                raw_row=row,
            )

        # 4. amount (strict Decimal parsing)
        raw_amount = row[mapping.amount].strip()
        if not raw_amount or not _STRICT_DECIMAL_PATTERN.match(raw_amount):
            return None, RowValidationError(
                row_number=row_number,
                field="amount",
                error_code="MALFORMED_AMOUNT",
                message=(
                    f"Row {row_number}: malformed monetary amount '{raw_amount}'."
                ),
                raw_row=row,
            )
        try:
            parsed_amount = Decimal(raw_amount)
        except InvalidOperation:
            return None, RowValidationError(
                row_number=row_number,
                field="amount",
                error_code="MALFORMED_AMOUNT",
                message=(
                    f"Row {row_number}: malformed monetary amount '{raw_amount}'."
                ),
                raw_row=row,
            )
        if not parsed_amount.is_finite() or parsed_amount <= Decimal("0"):
            return None, RowValidationError(
                row_number=row_number,
                field="amount",
                error_code="INVALID_AMOUNT_VALUE",
                message=(
                    f"Row {row_number}: amount must be strictly positive "
                    f"(got '{raw_amount}')."
                ),
                raw_row=row,
            )

        quantized = quantize_money(
            parsed_amount,
            precision=precision,
            rounding_mode=rounding_mode,
        )
        if parsed_amount != quantized:
            return None, RowValidationError(
                row_number=row_number,
                field="amount",
                error_code="AMOUNT_PRECISION_EXCEEDED",
                message=(
                    f"Row {row_number}: amount '{raw_amount}' exceeds contract "
                    f"monetary precision ({precision} decimal places)."
                ),
                raw_row=row,
            )

        # 5. currency validation
        raw_currency = row[mapping.currency].strip().upper()
        if len(raw_currency) != 3 or not raw_currency.isalpha():
            return None, RowValidationError(
                row_number=row_number,
                field="currency",
                error_code="INVALID_CURRENCY_FORMAT",
                message=(
                    f"Row {row_number}: invalid currency code '{row[mapping.currency]}'."
                ),
                raw_row=row,
            )
        if raw_currency != contract.currency:
            return None, RowValidationError(
                row_number=row_number,
                field="currency",
                error_code="CURRENCY_MISMATCH",
                message=(
                    f"Row {row_number}: currency '{raw_currency}' does not match "
                    f"contract currency '{contract.currency}'."
                ),
                raw_row=row,
            )

        ext_ref: str | None = None
        if has_ext_ref_col:
            cleaned_ext = row[mapping.external_reference].strip()
            ext_ref = cleaned_ext or None

        description: str | None = None
        if has_desc_col:
            cleaned_desc = row[mapping.description].strip()
            description = cleaned_desc or None

        fingerprint = compute_row_fingerprint(
            contract_id=contract.contract_id,
            external_reference=ext_ref,
            transaction_date=txn_date,
            value_date=val_date,
            transaction_type=txn_type,
            amount=quantized,
            currency=raw_currency,
            description=description,
        )

        txn = PostedTransaction(
            transaction_id=f"TXN-{uuid4().hex[:16].upper()}",
            contract_id=contract.contract_id,
            external_reference=ext_ref,
            transaction_date=txn_date,
            value_date=val_date,
            transaction_type=txn_type,
            amount=quantized,
            currency=raw_currency,
            description=description,
            source_file=source_filename,
            source_row_number=row_number,
            ingestion_batch_id=batch_id,
            row_fingerprint=fingerprint,
            created_at=imported_at,
        )
        return txn, None
