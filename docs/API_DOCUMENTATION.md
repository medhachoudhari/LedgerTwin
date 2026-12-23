# API Documentation (`/api/v1`)

All monetary values in JSON responses use exact string-encoded `Decimal` representations (`PrecisionDecimal` persistence on SQLite). Clients should send amounts as strings. **Correction to earlier wording:** binary JSON `float` values are rejected for the reconciliation `amount_tolerance` and by the floating-rate endpoints (which accept strings only), but `POST /api/v1/contracts` was observed to accept a JSON number for `principal_amount`; so send strings.

The interactive OpenAPI description is served at `/docs` and `/openapi.json`. The service exposes **59 endpoints**: 2 health endpoints and 22 original business endpoints (sections 1–5 below), 9 authentication endpoints (see [AUTHENTICATION.md](AUTHENTICATION.md)), and the 26 floating-rate endpoints in sections 7–13. Business endpoints require a signed-in session; every non-`GET` request (and the audit-report `GET` with `record_audit_event=true`) requires the `analyst` or `admin` role.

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

## 7. Benchmark History (Floating-Rate Extension)

| Method & Path | Summary | Status Codes |
|---|---|---|
| `POST /api/v1/benchmarks/import` | Import user-supplied, source-referenced benchmark rates (CSV `benchmark_name, effective_date, rate_percent, source_reference`); whole file rejected on any invalid row; never overwrites a stored rate | `201`, `422` |
| `GET /api/v1/benchmarks` | List loaded benchmarks with point counts and date range | `200` |
| `GET /api/v1/benchmarks/{benchmark_name}/history` | Effective-dated points with source and row provenance, and the rate-change timeline | `200`, `404` |
| `POST /api/v1/floating-ledger/calculate` | Stateless reconstruction from request terms (strings only) and stored history; returns a calculation fingerprint | `200`, `422` |

## 8. Contract Rate Terms

| Method & Path | Summary | Status Codes |
|---|---|---|
| `PUT /api/v1/contracts/{contract_id}/rate-terms` | Save floating-rate terms as a new **DRAFT** version; omitted terms are listed in `missing_terms`, never assumed; optional per-term source (`document`, `clause`, `quote`, `page`) | `201`, `404`, `422` |
| `GET /api/v1/contracts/{contract_id}/rate-terms` | Latest version with `missing_terms`, `ready_to_confirm` and sources | `200`, `404` |
| `GET /api/v1/contracts/{contract_id}/rate-terms/versions` | All versions (audit history) | `200`, `404` |
| `POST /api/v1/contracts/{contract_id}/rate-terms/confirm` | Confirm the latest version; refused with `RATE_TERMS_INCOMPLETE` while any term is missing and with `RATE_TERMS_INVALID` / `UNSUPPORTED_CONVENTION` if the terms could not be calculated (e.g. a reset before disbursement, or an off-cycle reset under `EQUAL_MONTHLY`) | `200`, `404`, `422` |

No floating-rate calculation runs until the latest version is `CONFIRMED` (`422 RATE_TERMS_NOT_CONFIRMED`).

## 9. Floating Shadow Ledger, Verification, Attribution (Floating-Rate Extension)

| Method & Path | Summary | Status Codes |
|---|---|---|
| `POST /api/v1/contracts/{contract_id}/floating-ledger/generate` | Generate and persist the independent floating-rate Shadow Ledger from confirmed terms (`BENCHMARK_DATA_MISSING` if history does not cover a reset) | `201`, `404`, `422` |
| `GET /api/v1/contracts/{contract_id}/floating-ledger` | Latest persisted run | `200`, `404` |
| `POST /api/v1/contracts/{contract_id}/rate-verification` | Compare `INTEREST_CHARGE` rows with expected interest per period (`as_of_date`, `amount_tolerance`, `rate_tolerance_bps`, `charge_window_days`); the response includes `periods`, `rate_observations`, `reset_checks` (what each contractual reset implies and whether the charged rate followed it) and `rate_changes_outside_reset_schedule` | `201`, `404`, `422` |
| `GET /api/v1/contracts/{contract_id}/rate-verification` | Latest verification run | `200`, `404` |
| `POST /api/v1/contracts/{contract_id}/fault-attribution` | Test competing explanations against the latest (or a named) verification run | `201`, `404`, `422` |
| `GET /api/v1/contracts/{contract_id}/fault-attribution` | Latest attribution run | `200`, `404` |

## 10. Payment, Fee and Balance Reconciliation (Floating-Rate Extension)

| Method & Path | Summary | Status Codes |
|---|---|---|
| `POST /api/v1/contracts/{contract_id}/floating-reconciliation` | Compare payments, fees and balance with the floating ledger; three-way classification (`CONTRACTUALLY_EXPLAINED`, `REQUIRES_CLARIFICATION`, `UNSUPPORTED_BY_EVIDENCE`); optional `lender_reported_outstanding` | `201`, `404`, `422` |
| `GET /api/v1/contracts/{contract_id}/floating-reconciliation` | Latest run | `200`, `404` |

## 11. Contract Documents

| Method & Path | Summary | Status Codes |
|---|---|---|
| `POST /api/v1/contracts/{contract_id}/documents` | Upload (multipart `file`, `doc_type` = `LOAN_AGREEMENT`, `KEY_FACT_STATEMENT`, `SANCTION_LETTER`, `RESET_NOTICE`, `OTHER`); text-layer PDF or UTF-8 `.txt`, 10 MB / 200 pages; returns proposed terms | `201`, `404`, `422` |
| `GET /api/v1/contracts/{contract_id}/documents` | List documents | `200`, `404` |
| `GET /api/v1/documents/{document_id}` | Metadata, proposals (quote, page, clause), conflicts, terms not found | `200`, `404` |
| `GET /api/v1/documents/{document_id}/text` | Extracted text by page | `200`, `404` |
| `GET /api/v1/documents/{document_id}/file` | Download the original file | `200`, `404` |
| `POST /api/v1/documents/extractions/{extraction_id}/decision` | `ACCEPT` (optionally with a corrected `value`) or `REJECT` a proposal | `200`, `404`, `422` |
| `POST /api/v1/contracts/{contract_id}/rate-terms/from-documents` | Create a DRAFT rate-terms version from accepted proposals (refused if accepted values disagree) | `201`, `404`, `422` |

## 12. Financial Impact

| Method & Path | Summary | Status Codes |
|---|---|---|
| `GET /api/v1/contracts/{contract_id}/financial-impact` | Verified month-wise and cumulative difference, estimated scenarios, comparison table | `200`, `404` |

## 13. Floating-Rate Audit Report

| Method & Path | Summary | Status Codes |
|---|---|---|
| `POST /api/v1/contracts/{contract_id}/floating-audit-report` | Generate and store a hashed 12-section report from the latest runs | `201`, `404` |
| `GET /api/v1/contracts/{contract_id}/floating-audit-report` | Download the latest (or `?report_id=`) report as an attachment; `?format=json` (default) or `html` | `200`, `404`, `422` |

Additional error codes for sections 7–13: `BENCHMARK_FILE_REJECTED`, `BENCHMARK_SOURCE_REQUIRED`, `BENCHMARK_DATA_MISSING`, `RATE_TERMS_INCOMPLETE`, `RATE_TERMS_INVALID`, `RATE_TERMS_NOT_CONFIRMED`, `DOCUMENT_TYPE_UNSUPPORTED`, `DOCUMENT_TOO_LARGE`, `DOCUMENT_UNREADABLE`, `DOCUMENT_ENCRYPTED`, `DOCUMENT_ALREADY_UPLOADED`, `EXTRACTION_VALUE_INVALID`, `CONFLICTING_ACCEPTED_VALUES`, `NO_ACCEPTED_PROPOSALS`. See [FLOATING_RATE_VERIFICATION.md](FLOATING_RATE_VERIFICATION.md).

---

## 6. Structured Error Contract

All domain and validation failures return structured JSON (`{"error_code": ..., "message": ..., "details": ...}` for LedgerTwin domain errors, or FastAPI `422` validation errors):
- `404 RESOURCE_NOT_FOUND`: Unknown contract, schedule, batch, Shadow Ledger run, reconciliation run, or exception ID.
- `409 CONTRACT_ALREADY_EXISTS`: Duplicate `contract_id`.
- `413 CSV_FILE_TOO_LARGE`: Upload exceeds configured CSV byte limit.
- `422 UNSUPPORTED_CONVENTION`: Unimplemented day-count (`ACT_365`, `ACT_360`, `THIRTY_360`) or non-monthly frequency **for the fixed-rate engine**. Note: such a contract is accepted at creation and rejected when a fixed-rate schedule or Shadow Ledger is generated. The floating-rate engine supports `ACT_365`, `ACT_360`, `THIRTY_360` and `EQUAL_MONTHLY`.
- `422 INVALID_AS_OF_DATE` / `CROSS_CONTRACT_MISMATCH` / `CONTRACT_VALIDATION_ERROR`: Invalid date ordering, cross-contract references, or schema/float validation errors.
