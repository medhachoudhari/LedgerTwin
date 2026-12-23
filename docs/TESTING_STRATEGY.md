# Testing Strategy

## 1. Principles

- **Automated Verification via Pytest:** Every stage closes with a full regression pass across `backend/tests/`.
- **Isolated Test Databases:** Tests use temporary SQLite databases via Pytest fixtures (`tmp_path`) so development databases remain clean.
- **Independent Mathematical Verification:** Financial outputs are verified against exact rational arithmetic (`fractions.Fraction`), worked hand-checked examples in `docs/PHASE4_RECONCILIATION_DESIGN.md`, and accounting invariants (`sum(principal) == P`, `closing_balance_n == 0.00`), without weakening assertions or omitting Decimal checks.
- **Float-Free API Serialization Check:** Phase 4 API and report tests assert recursively that HTTP JSON responses never contain IEEE-754 `float` values.

## 2. Implemented Test Coverage (Phases 0–4: 120 Tests; Authentication: 17; Floating-Rate Extension: 115 — **252 backend tests**)

| Test Module | Phase / Stage | Scope Verified |
|---|---|---|
| `test_startup_and_health.py` | Phase 0 | FastAPI startup, lifespan execution, `/health` and `/api/v1/health` HTTP 200 & 503 handling |
| `test_database.py` | Phase 0 | SQLite engine, `PRAGMA foreign_keys=ON`, `init_db`, `get_db` lifecycle |
| `test_config.py` | Phase 0 | `Settings`, `CalculationPolicySettings`, `quantize_money` `Decimal`-only checks |
| `test_contract_validation.py` | Phase 1 | Contract/fee validation, float/invalid rate/date/frequency rejection |
| `test_amortization_engine.py` | Phase 1 | 500k/10%/36m schedule vs `fractions.Fraction`, zero-interest, leap-year anchors, unsupported convention 422s |
| `test_contracts_api.py` | Phase 1 | Contract & schedule REST endpoints, 422/409/404 handling, SQLite Decimal round-trip |
| `test_transaction_ingestion.py` | Phase 2 | CSV parsing, BOM/empty rows, column mapping, `Decimal`/currency/date validation, duplicate fingerprints, upload caps |
| `test_transactions_api.py` | Phase 2 | CSV upload, transaction query, batch tracking, strict rollback, error codes, cross-contract isolation |
| `test_shadow_ledger_service.py` | Phase 3 | Independent Shadow Ledger event reconstruction, processing vs contingent fees, rounding/month-end/reproducibility |
| `test_shadow_ledger_api.py` | Phase 3 | Shadow Ledger REST endpoints, historical snapshots, isolation, cascade deletes |
| `test_phase4_foundation_domain.py` | Phase 4 Stage 1 | `ReconciliationPolicyConfig` (`HOLD_UNALLOCATED` default, day-count guard, float rejection) & domain invariants |
| `test_phase4_foundation_repository.py` | Phase 4 Stage 1 | Phase 4 SQLite tables, FKs, historical run preservation, filters, isolation, cascades |
| `test_transaction_matching_service.py` | Phase 4 Stage 2 | Confidence tiers, tolerance/late/partial/aggregate/multi-instalment, duplicates, LIFO vs flagged reversals, 3 refund cases |
| `test_transaction_matching_integration.py` | Phase 4 Stage 2 | End-to-end matching on `synthetic_statement_500k_36m.csv` persisted in SQLite |
| `test_reconciliation_service.py` | Phase 4 Stage 3 | Chronological running-balance reconstruction: clean 3m/36m payoff, partial (`+51.12`), late (`+99.73`), arrears lump sum, 3 excess modes, reversals, refunds, `PRINCIPAL_FIRST`, duplicates |
| `test_reconciliation_integration.py` | Phase 4 Stage 3 | Full pipeline persistence across multi-policy historical runs & clean CSV SQLite verification |
| `test_discrepancy_classification_service.py` | Phase 4 Stage 4 | Deterministic classification, severities, confidences, links, split payments, and zero-fraud safeguards across all 14 `ExceptionType`s |
| `test_audit_report_integration.py` | Phase 4 Stage 4 | Persisted audit reports, calculation history, policy snapshots, immutable reviewer decisions, in-memory mode |
| `test_reconciliation_api.py` | Phase 4 Stage 5 | All 11 Phase 4 REST endpoints, Decimal-safe JSON, 404/422 error contracts, cross-contract mismatch guards |
| `test_end_to_end_stage6_evaluation.py` | Phase 4 Stage 6 | Full-lifecycle synthetic API evaluation benchmarks: 36m clean payoff, `synthetic_statement_500k_36m.csv` ground truth, authorized vs spurious late fees, duplicates + refunds, all 3 excess modes, `0.01`/`0.02` tolerance boundaries, and multi-contract isolation |
| `test_auth_api.py` | Authentication | Registration, login, lockout, roles, admin user management, last-admin guard (17 tests) |

### 2.1 Floating-Rate Extension Tests (115)

| Test Module | Tests | Scope Verified |
|---|---|---|
| `test_floating_rate_engine.py` | 18 | Year fractions and 30/360 month-end rules; benchmark effective-date and missing-history behaviour; hand-derived first-period interest for ACT/365, ACT/360, 30/360; rounding modes incl. an exact half; flat benchmark reproduces the fixed-rate result (EMI 16,133.59, interest 80,809.42); quarterly resets, reference lag, mid-period split, `EXTEND_TENURE`; reproducible fingerprints; balance and principal conservation |
| `test_floating_api.py` | 8 | Benchmark CSV import (source references mandatory, whole-file rejection, idempotent re-import, conflicts never overwrite), history timeline, stateless floating calculation, numeric JSON amounts refused |
| `test_rate_verification_api.py` | 30 | Rate-terms draft/confirm gate and versioning; persisted ledger; interest verification (clean, delayed reduction, wrong spread, no postings, overlapping explanations); fault attribution API; verified-vs-estimated impact; 12-section report, reproducible hash, HTML escaping, document-aware missing evidence; confirm-time validation (invalid terms cannot be confirmed), API error paths (missing history, off-cycle reset under `EQUAL_MONTHLY`), reset verification (followed / still at previous rate / off-schedule change) |
| `test_fault_attribution.py` | 12 | Injected synthetic faults identified (delayed transmission, spread, day count, rounding, combined); hand-computed first period; redundant combinations dropped; indistinguishable fits reported; fitted parameter refused on two periods; unexplained data reported as unexplained; a single late reset identified only when the reset check suspects it |
| `test_documents.py` | 23 | Extraction with exact quote/page/clause provenance, nothing proposed when absent, conflicts flagged, user-value validation, text/PDF reading (hand-built PDF), bad-file refusals, upload-review-apply workflow, end-to-end path from a letter to a confirmed ledger |
| `test_floating_reconciliation.py` | 12 | Payment/fee comparison: clean, missing, partial (interest first), duplicate, unexpected fee unsupported vs document-supported, interest rows excluded, lender-reported balance, as-of handling, persistence, report integration |
| `test_floating_authorization.py` | 6 | Every business endpoint (walked from the live OpenAPI description) rejects anonymous callers with 401; viewers get 403 on all floating-rate writes and can read; analysts and admins pass the role check; signed-out and deactivated users are refused; uploaded documents are never served anonymously |
| `test_schema_upgrade.py` | 5 | Fresh database gets 25 tables; older 16-table database is upgraded with data intact; missing nullable column added; missing required column stops startup with a clear message; foreign keys enforced and contract deletion cascades |
| `test_floating_e2e.py` | 1 | One integrated scenario with sign-in enforced: document review → confirmed terms → ledger → synthetic lender statement with injected faults → interest and reset verification → payments → attribution → impact → report (consistency, reproducible hash, cited rows exist) → the original fixed-rate workflow in the same database → empty `PRAGMA foreign_key_check` |

All extension tests use **synthetic data labelled as such**. Expected values are derived by hand or from stated scenarios. They establish arithmetic correctness and that injected faults are identified; they do **not** establish accuracy on real lender data, performance, or security.

### 2.2 Frontend Tests

Vitest (`npm test` in `frontend/`): **27 tests** (decimal helpers, route table, floating-rate form conversion, and the chart-data helpers). There are no React component tests. `scripts/e2e_floating_ui.cjs` is an optional Playwright script (Playwright is not a project dependency) that drives the full floating-rate workflow through the browser against a disposable backend; it is documented in `scripts/README.md`.

## 3. Synthetic Fixture Provenance

- `data/synthetic/synthetic_fixed_rate_loan_001.json` (`SYNTHETIC_GROUND_TRUTH`, `is_real_bank_record: false`) defines `SYNTH-FIXED-INR-500K-36M` (INR 500,000, 10% p.a., 36 months, monthly) for controlled evaluation—never real customer data or Home Credit ground truth.
- `data/synthetic/synthetic_statement_500k_36m.csv` pairs with `SYNTH-FIXED-INR-500K-36M` and intentionally injects valid EMIs, an in-file duplicate row, a partial payment, an invalid calendar date, a malformed amount, a linked reversal, and an unconfigured administrative fee.
