# Development Roadmap

LedgerTwin is built incrementally with strict verification and audit checkpoints after each stage.

## Phase 0 — Project Foundation (Completed)
- Modular backend-first directory structure with domain services separated from FastAPI routes
- Environment configuration (`.env.example`, Pydantic v2 `Settings`) and explicit `CalculationPolicySettings`
- SQLAlchemy 2.x + SQLite database setup and health check endpoints (`/health`, `/api/v1/health`)
- Baseline Pytest suite (startup, health, DB connectivity, config validation)

## Phase 1 — Contract Validation & Fixed-Rate Amortisation Engine (Completed)
- Implemented `CalculationPolicyRecord`, `LoanContractRecord`, `ContractFeeRecord`, `AmortizationScheduleRunRecord`, and `ExpectedScheduleItemRecord`
- Implemented `ContractValidationService` and `AmortizationService` using `Decimal` arithmetic (`EQUAL_MONTHLY` + zero-interest) and explicit rejection of unimplemented conventions
- Implemented contract and amortisation REST endpoints (`/api/v1/contracts/...`)

## Phase 2 — Transaction Ingestion Module (Completed & Audited)
- Implemented `TransactionIngestionService` (CSV parsing via `csv.reader` + Pandas `dtype="string"`, strict `Decimal` coercion, configurable mapping, SHA-256 `row_fingerprint` duplicate prevention, ingestion batch tracking)
- Created labelled synthetic transaction CSV fixture (`synthetic_statement_500k_36m.csv`) and REST endpoints

## Phase 3 — Independent Shadow Ledger Generation (Completed & Audited)
- Implemented `ShadowLedgerService` reconstructing `DISBURSEMENT`, unconditional `CONTRACTUAL_FEE`, and `SCHEDULED_EMI` events independent of imported statements
- Persisted immutable SHA-256 snapshot-hashed runs and REST endpoints (`/api/v1/contracts/{id}/shadow-ledger/...`)

## Phase 4 — Reconciliation Engine, Discrepancies, Audit & APIs (Completed — Stages 1–6)
- **Stage 1 (Foundation):** Added `ReconciliationPolicyConfig` (enforcing `HOLD_UNALLOCATED` default), Phase 4 domain models, SQLAlchemy ORM tables (`reconciliation_runs`, `transaction_matches`, `reconciliation_exceptions`, `reconciliation_balance_points`, `audit_logs`), and repositories.
- **Stage 2 (Matching):** Implemented `TransactionMatchingService` with confidence levels (`EXACT`, `HIGH`, `MEDIUM`, `LOW`, `NONE`), reversal pairing, causal refund resolution, duplicate flagging, and due-date-aware `LATE_FEE` authorization.
- **Stage 3 (Dynamic Balance Reconstruction):** Implemented chronological `EQUAL_MONTHLY` balance replay tracking principal, interest, fees, unapplied credit, advance reserves, and unreconciled debits separately.
- **Stage 4 (Discrepancy Classification & Audit Reporting):** Implemented `DiscrepancyClassificationService` (14 exception categories, zero auto-fraud labels, full provenance linking) and `AuditReportService` (history preservation, policy snapshots, append-only `ReviewerDecision`s).
- **Stage 5 (REST APIs & Schemas):** Added Pydantic v2 DTOs and `/api/v1` endpoints for running reconciliations, inspecting matches/unmatched/exceptions/timelines, retrieving audit reports, and recording reviewer decisions.
- **Stage 6 (Integration, E2E Evaluation & Documentation):** Verified full lifecycle across synthetic benchmarks, resolved edge-case defects, and finalized backend documentation.

## Phase 5 — Separate Frontend Stage (Next)
- Develop standalone React frontend separately against the documented Phase 4 `/api/v1` REST APIs.
