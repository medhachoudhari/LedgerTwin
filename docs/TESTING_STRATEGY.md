# Testing Strategy

## 1. Principles

- **Automated Verification via Pytest:** Every stage closes with a full regression pass across `backend/tests/`.
- **Isolated Test Databases:** Tests use temporary SQLite databases via Pytest fixtures (`tmp_path`) so development databases remain clean.
- **Independent Mathematical Verification:** Financial outputs are verified against exact rational arithmetic (`fractions.Fraction`), worked hand-checked examples in `docs/PHASE4_RECONCILIATION_DESIGN.md`, and accounting invariants (`sum(principal) == P`, `closing_balance_n == 0.00`), without weakening assertions or omitting Decimal checks.
- **Float-Free API Serialization Check:** Phase 4 API and report tests assert recursively that HTTP JSON responses never contain IEEE-754 `float` values.

## 2. Implemented Test Coverage (Phases 0–4 — 120 Tests)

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

## 3. Synthetic Fixture Provenance

- `data/synthetic/synthetic_fixed_rate_loan_001.json` (`SYNTHETIC_GROUND_TRUTH`, `is_real_bank_record: false`) defines `SYNTH-FIXED-INR-500K-36M` (INR 500,000, 10% p.a., 36 months, monthly) for controlled evaluation—never real customer data or Home Credit ground truth.
- `data/synthetic/synthetic_statement_500k_36m.csv` pairs with `SYNTH-FIXED-INR-500K-36M` and intentionally injects valid EMIs, an in-file duplicate row, a partial payment, an invalid calendar date, a malformed amount, a linked reversal, and an unconfigured administrative fee.
