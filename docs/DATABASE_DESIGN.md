# Database Design

## 1. Persistence Strategy

LedgerTwin uses **SQLAlchemy 2.x** with **SQLite** for local, self-contained verification.

- Declarative base (`Base`) in `backend/app/database/base.py` enforces consistent constraint naming (`ix_`, `uq_`, `ck_`, `fk_`, `pk_`).
- SQLite connections execute `PRAGMA foreign_keys=ON` on connect (`backend/app/database/session.py`).
- **Precision-Safe Decimal Storage (`PrecisionDecimal`):** Monetary and rate columns use `PrecisionDecimal` (`backend/app/database/types.py`), storing exact decimal strings on SQLite (`VARCHAR(64)`) so SQLite `NUMERIC` affinity never coerces amounts through IEEE-754 `REAL`. Python `float` binds are rejected at runtime.

## 2. Implemented Tables (Phases 1–4)

| Table | ORM Class | Phase | Purpose |
|---|---|---|---|
| `calculation_policies` | `CalculationPolicyRecord` | Phase 1 | Persisted policy snapshot (`policy_version`, `currency`, `day_count_convention`, `rounding_mode`, `monetary_precision`, `payment_allocation_order`, `grace_period_days`, `amount_tolerance`, `date_tolerance_days`); referenced with `ON DELETE RESTRICT` |
| `loan_contracts` | `LoanContractRecord` | Phase 1 | Fixed-rate amortising loan contract (`contract_id`, `loan_type`, `principal_amount`, `annual_interest_rate`, `tenure_months`, `disbursement_date`, `first_payment_date`, `payment_frequency`, `currency`, `calculation_policy_id`) |
| `contract_fees` | `ContractFeeRecord` | Phase 1 | Explicit contractual fees (`fee_code`, `fee_type`, `amount`, `currency`, `description`) |
| `amortization_schedule_runs` | `AmortizationScheduleRunRecord` | Phase 1 | Generated schedule summary (`emi_amount`, `total_interest`, `total_principal`, `total_payable`, `final_instalment_adjustment`, `is_latest`) |
| `expected_schedule_items` | `ExpectedScheduleItemRecord` | Phase 1 | Per-instalment baseline rows with unique `(schedule_run_id, instalment_number)` |
| `ingestion_batches` | `IngestionBatchRecord` | Phase 2 | Audit record per CSV import (`batch_id`, `source_filename`, counts, `import_status`, serialized row errors & duplicate notices) |
| `posted_transactions` | `PostedTransactionRecord` | Phase 2 | Normalized statement transactions (`transaction_id`, `external_reference`, dates, `transaction_type`, `amount`, provenance, `row_fingerprint`) with unique `(loan_contract_id, row_fingerprint)` |
| `shadow_ledger_runs` | `ShadowLedgerRunRecord` | Phase 3 | Immutable historical Shadow Ledger runs (`run_id`, `contract_snapshot_json`, `contract_snapshot_hash`, expected totals, `is_latest`) |
| `shadow_ledger_events` | `ShadowLedgerEventRecord` | Phase 3 | Ordered expected contractual events (`DISBURSEMENT`, `CONTRACTUAL_FEE`, `SCHEDULED_EMI`) with unique `(shadow_ledger_run_id, event_sequence)` |
| `reconciliation_runs` | `ReconciliationRunRecord` | Phase 4 | Immutable reconciliation execution record (`run_id`, contract/shadow/batch/policy links, `as_of_date`, policy flags, summary counts, closing `PrecisionDecimal` balances, `policy_snapshot_json`, `is_latest`) |
| `transaction_matches` | `TransactionMatchRecord` | Phase 4 | Deterministic matches linking `shadow_event_id` and/or `posted_transaction_id` with `match_status`, `confidence_level`, `matched_amount`, `difference_amount`, `difference_days`, principal/interest/fee splits |
| `reconciliation_exceptions` | `ReconciliationExceptionRecord` | Phase 4 | Investigative discrepancies (`exception_id`, `exception_type`, `severity`, shadow event & posted tx FKs, quantitative `Decimal` deltas, date deltas, `explanation`, `evidence_json`) |
| `reconciliation_balance_points` | `ReconciliationBalancePointRecord` | Phase 4 | Chronological running-balance timeline checkpoints (`sequence_number`, `event_date`, `source_kind`, expected vs reconstructed principal, `interest_due`, `fee_due`, `unapplied_credit`, `advance_instalment_reserve`, `unreconciled_reversal_debit`, `unreconciled_refund_debit`) with unique `(reconciliation_run_id, sequence_number)` |
| `audit_logs` | `AuditLogRecord` | Phase 4 | Immutable execution & `REVIEWER_DECISION` / `REPORT_GENERATION` append-only audit log tied to `reconciliation_run_id` |

## 3. Foreign-Key Isolation & Historical Preservation Guarantees

- Child tables (`transaction_matches`, `reconciliation_exceptions`, `reconciliation_balance_points`, `audit_logs`) enforce `ON DELETE CASCADE` on `reconciliation_run_id`.
- `reconciliation_runs` uses `ON DELETE RESTRICT` on `calculation_policy_id` so calculation rules governing historical runs can never be silently altered or deleted.
- Executing a new reconciliation run flips prior `is_latest` rows for that contract to `False` rather than overwriting or deleting historical runs, matches, exceptions, timelines, or reviewer audit records.
