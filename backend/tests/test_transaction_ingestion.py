"""Unit tests for CSV transaction ingestion, validation, and duplicate detection."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.core.exceptions import TransactionIngestionError
from app.services.contract import LoanContract, PaymentFrequency, RoundingPolicy
from app.services.transactions import (
    CsvColumnMapping,
    ImportStatus,
    TransactionIngestionService,
    TransactionType,
)


def _sample_contract() -> LoanContract:
    return LoanContract(
        contract_id="SYNTH-INGEST-001",
        principal_amount=Decimal("500000.00"),
        annual_interest_rate=Decimal("0.10"),
        tenure_months=36,
        disbursement_date=date(2026, 1, 1),
        first_payment_date=date(2026, 2, 1),
        payment_frequency=PaymentFrequency.MONTHLY,
        currency="INR",
        day_count_convention=DayCountConvention.EQUAL_MONTHLY,
        rounding_policy=RoundingPolicy(RoundingMode.ROUND_HALF_UP, 2),
        payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
        applicable_fees=(),
    )


def test_ingest_synthetic_csv_dataset_and_row_numbers() -> None:
    """Verify synthetic CSV produces expected accepted, duplicate, and rejected counts."""
    csv_path = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "synthetic"
        / "synthetic_statement_500k_36m.csv"
    )
    raw_bytes = csv_path.read_bytes()
    service = TransactionIngestionService()

    result = service.ingest_csv_bytes(
        raw_bytes=raw_bytes,
        source_filename=csv_path.name,
        contract=_sample_contract(),
    )

    # 8 data rows: 5 accepted (2 valid EMI, 1 partial, 1 reversal, 1 fee),
    # 1 duplicate (row 4), 2 invalid (row 6 bad date, row 7 malformed amount)
    assert result.total_rows == 8
    assert result.accepted_rows == 5
    assert result.duplicate_rows == 1
    assert result.rejected_rows == 2
    assert result.import_status == ImportStatus.PARTIAL_SUCCESS

    assert [err.row_number for err in result.row_errors] == [6, 7]
    assert result.row_errors[0].error_code == "INVALID_TRANSACTION_DATE"
    assert result.row_errors[1].error_code == "MALFORMED_AMOUNT"

    assert len(result.duplicate_notices) == 1
    assert result.duplicate_notices[0].row_number == 4
    assert result.duplicate_notices[0].duplicate_kind == "DUPLICATE_IN_FILE"

    # Verify exact Decimal types and source provenance on accepted rows
    first = result.accepted_transactions[0]
    assert isinstance(first.amount, Decimal)
    assert first.amount == Decimal("16133.59")
    assert first.source_file == "synthetic_statement_500k_36m.csv"
    assert first.source_row_number == 2
    assert result.accepted_transactions[-1].transaction_type == TransactionType.FEE_CHARGE
    assert result.accepted_transactions[-1].value_date is None


def test_utf8_sig_bom_and_empty_rows_handled_cleanly() -> None:
    """Verify UTF-8 BOM stripping and blank line skipping preserve exact row numbers."""
    csv_content = (
        "\ufeffexternal_reference,transaction_date,value_date,transaction_type,amount,currency,description\n"
        "REF-1,2026-02-01,,PAYMENT,16133.59,INR,EMI 1\n"
        "\n"
        "   ,   , , , , , \n"
        "REF-2,2026-03-01,,PAYMENT,16133.59,INR,EMI 2\n"
    )
    service = TransactionIngestionService()
    result = service.ingest_csv_bytes(
        raw_bytes=csv_content.encode("utf-8"),
        source_filename="bom_statement.csv",
        contract=_sample_contract(),
    )

    assert result.total_rows == 2
    assert result.accepted_rows == 2
    assert result.empty_rows_skipped == 2
    assert result.import_status == ImportStatus.COMPLETED
    # Physical file line numbers preserved: row 2 and row 5
    assert [tx.source_row_number for tx in result.accepted_transactions] == [2, 5]


def test_custom_column_mapping_and_date_format() -> None:
    """Verify configurable CSV column mapping and explicit date format."""
    csv_text = (
        "ref_no,posting_dt,val_dt,txn_kind,amt,ccy,narration\n"
        "UTR-901,01-02-2026,01-02-2026,PAYMENT,16133.59,INR,Custom header EMI\n"
    )
    mapping = CsvColumnMapping.from_overrides(
        {
            "external_reference": "ref_no",
            "transaction_date": "posting_dt",
            "value_date": "val_dt",
            "transaction_type": "txn_kind",
            "amount": "amt",
            "currency": "ccy",
            "description": "narration",
        },
        date_format="%d-%m-%Y",
    )
    service = TransactionIngestionService()
    result = service.ingest_csv_bytes(
        raw_bytes=csv_text.encode("utf-8"),
        source_filename="bank_export.csv",
        contract=_sample_contract(),
        column_mapping=mapping,
    )

    assert result.accepted_rows == 1
    tx = result.accepted_transactions[0]
    assert tx.external_reference == "UTR-901"
    assert tx.transaction_date == date(2026, 2, 1)
    assert tx.value_date == date(2026, 2, 1)
    assert tx.amount == Decimal("16133.59")


def test_missing_required_column_raises_structured_error() -> None:
    """Verify missing mapped columns fail fast with MISSING_CSV_COLUMNS."""
    csv_text = "transaction_date,transaction_type,currency\n2026-02-01,PAYMENT,INR\n"
    service = TransactionIngestionService()
    with pytest.raises(TransactionIngestionError) as exc_info:
        service.ingest_csv_bytes(
            raw_bytes=csv_text.encode("utf-8"),
            source_filename="missing_amt.csv",
            contract=_sample_contract(),
        )
    assert exc_info.value.error_code == "MISSING_CSV_COLUMNS"
    assert "amount" in exc_info.value.details["missing_columns"]


def test_rejects_currency_mismatch_subprecision_and_unsupported_type() -> None:
    """Verify row-level rejection of currency mismatch, >2dp precision, and bad type."""
    csv_text = (
        "transaction_date,transaction_type,amount,currency\n"
        "2026-02-01,PAYMENT,16133.59,USD\n"
        "2026-02-02,PAYMENT,16133.591,INR\n"
        "2026-02-03,MAGIC_CREDIT,100.00,INR\n"
        "2026-02-04,PAYMENT,-50.00,INR\n"
    )
    service = TransactionIngestionService()
    result = service.ingest_csv_bytes(
        raw_bytes=csv_text.encode("utf-8"),
        source_filename="invalid_rows.csv",
        contract=_sample_contract(),
    )

    assert result.accepted_rows == 0
    assert result.rejected_rows == 4
    assert result.import_status == ImportStatus.FAILED
    assert [err.error_code for err in result.row_errors] == [
        "CURRENCY_MISMATCH",
        "AMOUNT_PRECISION_EXCEEDED",
        "INVALID_TRANSACTION_TYPE",
        "INVALID_AMOUNT_VALUE",
    ]


def test_identical_amounts_on_different_dates_are_not_duplicates() -> None:
    """Verify identical payment amounts across different dates are both accepted."""
    csv_text = (
        "transaction_date,transaction_type,amount,currency,description\n"
        "2026-02-01,PAYMENT,16133.59,INR,Monthly EMI\n"
        "2026-03-01,PAYMENT,16133.59,INR,Monthly EMI\n"
        "2026-04-01,PAYMENT,16133.59,INR,Monthly EMI\n"
    )
    service = TransactionIngestionService()
    result = service.ingest_csv_bytes(
        raw_bytes=csv_text.encode("utf-8"),
        source_filename="three_emis.csv",
        contract=_sample_contract(),
    )

    assert result.accepted_rows == 3
    assert result.duplicate_rows == 0
    assert result.import_status == ImportStatus.COMPLETED


def test_oversized_csv_field_raises_structured_malformed_csv_error() -> None:
    """Verify csv.Error (e.g., field > csv.field_size_limit) is caught cleanly."""
    huge_desc = "A" * 140_000
    csv_text = (
        "transaction_date,transaction_type,amount,currency,description\n"
        f"2026-02-01,PAYMENT,100.00,INR,{huge_desc}\n"
    )
    service = TransactionIngestionService()
    with pytest.raises(TransactionIngestionError) as exc_info:
        service.ingest_csv_bytes(
            raw_bytes=csv_text.encode("utf-8"),
            source_filename="oversized_field.csv",
            contract=_sample_contract(),
        )
    assert exc_info.value.error_code == "MALFORMED_CSV_STRUCTURE"


def test_enforces_max_bytes_and_max_rows_limits() -> None:
    """Verify explicit size and row caps reject oversized CSV payloads."""
    csv_bytes = (
        "transaction_date,transaction_type,amount,currency\n"
        "2026-02-01,PAYMENT,100.00,INR\n"
        "2026-03-01,PAYMENT,100.00,INR\n"
        "2026-04-01,PAYMENT,100.00,INR\n"
    ).encode("utf-8")
    service = TransactionIngestionService()

    with pytest.raises(TransactionIngestionError) as exc_bytes:
        service.ingest_csv_bytes(
            raw_bytes=csv_bytes,
            source_filename="too_big.csv",
            contract=_sample_contract(),
            max_bytes=50,
        )
    assert exc_bytes.value.error_code == "CSV_FILE_TOO_LARGE"

    with pytest.raises(TransactionIngestionError) as exc_rows:
        service.ingest_csv_bytes(
            raw_bytes=csv_bytes,
            source_filename="too_many_rows.csv",
            contract=_sample_contract(),
            max_rows=2,
        )
    assert exc_rows.value.error_code == "CSV_ROW_LIMIT_EXCEEDED"
