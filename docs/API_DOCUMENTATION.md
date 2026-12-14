# API Documentation (`/api/v1`)

All monetary values in JSON requests and responses use exact string-encoded `Decimal` representations (`PrecisionDecimal` persistence on SQLite). Binary JSON `float` values for monetary amounts or tolerances are rejected with HTTP `422`.

---

## 1. System Health

| Method & Path | Summary | Status Codes |
|---|---|---|
| `GET /health` | Liveness and SQLite database connectivity status | `200`, `503` |
| `GET /api/v1/health` | Versioned liveness, DB status, and default calculation policy metadata | `200`, `503` |

---

## 2. Loan Contracts & Amortisation (Phase 1)

| Method & Path | Summary | Status Codes |
|---|---|---|
| `POST /api/v1/contracts` | Validate and persist a fixed-rate amortising loan contract (requires explicit calculation policy & terms; no silent defaults) | `201`, `409`, `422` |
| `GET /api/v1/contracts/{contract_id}` | Retrieve persisted loan contract and attached policy snapshot | `200`, `404` |
| `POST /api/v1/contracts/{contract_id}/amortization` | Compute and persist an `EQUAL_MONTHLY` amortisation schedule run | `201`, `404`, `422` |
| `GET /api/v1/contracts/{contract_id}/schedule` | Retrieve the latest generated schedule run and instalment breakdown | `200`, `404` |

---

## 3. CSV Transaction Ingestion (Phase 2)

| Method & Path | Summary | Status Codes |
|---|---|---|
| `POST /api/v1/contracts/{contract_id}/transactions/import` | Upload UTF-8/UTF-8-SIG CSV transaction statement (`multipart/form-data`), with optional `column_mapping_json`, `date_format`, and `strict_mode` | `201`, `404`, `413`, `422` |
| `GET /api/v1/contracts/{contract_id}/transactions` | List ingested transactions for `contract_id` (filterable by `transaction_type`, `batch_id`, `from_date`, `to_date`) | `200`, `404` |
| `GET /api/v1/ingestion-batches/{batch_id}` | Retrieve batch summary counts, row-level errors, and duplicate notices | `200`, `404` |

Supported `transaction_type` values: `PAYMENT`, `PRINCIPAL_ADJUSTMENT`, `INTEREST_CHARGE`, `FEE_CHARGE`, `LATE_FEE`, `REVERSAL`, `REFUND`, `OTHER`.

---

## 4. Independent Shadow Ledger (Phase 3)

| Method & Path | Summary | Status Codes |
|---|---|---|
| `POST /api/v1/contracts/{contract_id}/shadow-ledger/generate` | Generate an immutable, SHA-256 snapshot-hashed Shadow Ledger run purely from contractual terms | `201`, `404`, `422` |
| `GET /api/v1/contracts/{contract_id}/shadow-ledger` | Retrieve latest Shadow Ledger run and events for `contract_id` | `200`, `404` |
| `GET /api/v1/contracts/{contract_id}/shadow-ledger/runs` | List all historical Shadow Ledger runs for `contract_id` newest-first | `200`, `404` |
| `GET /api/v1/shadow-ledger/runs/{run_id}` | Retrieve any historical or latest Shadow Ledger run and its events by `run_id` | `200`, `404` |

---

## 5. Reconciliation, Discrepancies & Explainable Audit Reports (Phase 4)

### 5.1 Execute & Query Runs

| Method & Path | Summary | Status Codes |
|---|---|---|
| `POST /api/v1/contracts/{contract_id}/reconcile` | Execute deterministic matching, `EQUAL_MONTHLY` dynamic balance replay, and discrepancy classification; persists an immutable run | `201`, `404`, `422` |
| `GET /api/v1/contracts/{contract_id}/reconciliation` | Retrieve the latest full reconciliation run (`matches`, `exceptions`, `balance_points`, `audit_logs`) | `200`, `404` |
| `GET /api/v1/contracts/{contract_id}/reconciliation/runs` | List all historical reconciliation runs for `contract_id` newest-first | `200`, `404` |
| `GET /api/v1/reconciliation/runs/{run_id}` | Retrieve a specific historical or latest reconciliation run by `run_id` | `200`, `404` |

**`POST /api/v1/contracts/{contract_id}/reconcile` Request Options (`ReconcileRequest`):**
- `as_of_date` (`YYYY-MM-DD`, required): Reconciliation evaluation cutoff (`>= contract.disbursement_date`).
- `shadow_ledger_run_id` (optional): Defaults to latest Shadow Ledger run for `contract_id`; cross-contract IDs return `422 CROSS_CONTRACT_MISMATCH`.
- `ingestion_batch_id` (optional): Restricts posted transactions to a single batch for `contract_id`; cross-contract IDs return `422 CROSS_CONTRACT_MISMATCH`.
- `disbursement_mode`: `ASSUMED_DISBURSED_ON_CONTRACT_DATE` (default) | `VERIFY_DISBURSEMENT_POSTING`.
- `processing_fee_treatment`: `NOT_IN_STATEMENT_SCOPE` (default) | `BILLED_SEPARATELY` | `DEDUCTED_FROM_DISBURSEMENT`.
- `excess_payment_handling`: `HOLD_UNALLOCATED` (mandatory default) | `PRINCIPAL_CURTAILMENT` | `ADVANCE_INSTALMENT_RESERVE`.
- `ambiguous_reversal_policy`: `FLAG_AMBIGUOUS_FOR_REVIEW` (default) | `MATCH_MOST_RECENT_LIFO`.
- `principal_adjustment_mode`: `FLAG_FOR_REVIEW` (default).
- Optional overrides: `grace_period_days`, `amount_tolerance` (string `Decimal >= 0`), `date_tolerance_days`. Extra unknown keys are rejected (`422`).

### 5.2 Inspect Matches, Unmatched Items, Discrepancies & Balance Timeline

| Method & Path | Summary | Status Codes |
|---|---|---|
| `GET /api/v1/reconciliation/runs/{run_id}/matches` | List `TransactionMatch` items; optional query filters `match_status`, `confidence_level` | `200`, `404` |
| `GET /api/v1/reconciliation/runs/{run_id}/unmatched` | Separate `unmatched_expected` and `unmatched_posted` items for investigation | `200`, `404` |
| `GET /api/v1/reconciliation/runs/{run_id}/exceptions` | List `ReconciliationException` findings; optional query filters `exception_type`, `severity` | `200`, `404` |
| `GET /api/v1/reconciliation/runs/{run_id}/balance-timeline` | Return chronological `expected_principal_balance`, `reconstructed_principal_balance`, and liability/credit buckets | `200`, `404` |

### 5.3 Explainable Audit Reports & Immutable Reviewer Decisions

| Method & Path | Summary | Status Codes |
|---|---|---|
| `GET /api/v1/reconciliation/runs/{run_id}/audit-report` | Generate explainable audit report with policy snapshots, discrepancy evidence, balance timeline, calculation history, audit trail, and reviewer decisions (`?record_audit_event=true` optionally appends `REPORT_GENERATION`) | `200`, `404` |
| `POST /api/v1/reconciliation/runs/{run_id}/reviewer-decisions` | Append an immutable reviewer disposition (`ACKNOWLEDGED`, `EXPLAINED_TIMING_OR_ROUNDING`, `LENDER_ADJUSTMENT_REQUESTED`, `BORROWER_CLARIFICATION_NEEDED`, `ESCALATED_FOR_AUDIT_REVIEW`, `RESOLVED`) | `201`, `404`, `422` |
| `GET /api/v1/reconciliation/runs/{run_id}/reviewer-decisions` | List chronological immutable reviewer decisions recorded for `run_id` | `200`, `404` |

---

## 6. Structured Error Contract

All domain and validation failures return structured JSON (`{"error_code": ..., "message": ..., "details": ...}` for LedgerTwin domain errors, or FastAPI `422` validation errors):
- `404 RESOURCE_NOT_FOUND`: Unknown contract, schedule, batch, Shadow Ledger run, reconciliation run, or exception ID.
- `409 CONTRACT_ALREADY_EXISTS`: Duplicate `contract_id`.
- `413 CSV_FILE_TOO_LARGE`: Upload exceeds configured CSV byte limit.
- `422 UNSUPPORTED_CONVENTION`: Unimplemented day-count (`ACT_365`, `ACT_360`, `THIRTY_360`) or non-monthly frequency.
- `422 INVALID_AS_OF_DATE` / `CROSS_CONTRACT_MISMATCH` / `CONTRACT_VALIDATION_ERROR`: Invalid date ordering, cross-contract references, or schema/float validation errors.
