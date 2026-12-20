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

## Phase 5 — Frontend and Authentication (Completed)
- React / TypeScript / Vite application consuming the `/api/v1` API; landing page, dark redesign, real registration and sign-in with roles (see `docs/AUTHENTICATION.md` and `frontend/README.md`).

## Phase 6 — Floating-Rate Verification Extension (Milestones 1–8 Completed; see `docs/FLOATING_RATE_VERIFICATION.md`)
- **M1:** benchmark history (source-referenced CSV) and the independent floating-rate Shadow Ledger engine (ACT/365, ACT/360, 30/360, resets, EMI recalculation or tenure extension).
- **M2:** versioned contract rate terms with a confirm-before-calculate gate; persisted floating ledger; per-period interest verification.
- **M3:** fault-hypothesis engine (competing explanations by full re-calculation, no invented confidence).
- **M4:** verified-vs-estimated financial impact and the hashed 12-section audit report (JSON / HTML).
- **M5:** frontend for the floating-rate workflow.
- **M6:** contract document upload and deterministic term proposals with page/clause/quote provenance and human acceptance.
- **M7:** payment, fee and balance comparison against the floating ledger with three-way classification.
- **M8 (completion pass):** audit of M1–M7 against the requirements; confirm-time validation of rate terms; explicit reset verification and off-schedule rate-change detection; data-driven late-reset hypotheses; additive schema upgrade at startup; benchmark, interest-rate and impact charts, per-instalment calculation trace, terms version history and persisted report view in the UI; authorization tests over every business endpoint; schema, referential-integrity and integrated end-to-end tests; an optional browser end-to-end script.

### Remaining / candidate work
- OCR and non-English documents; parsing and checking of reset notices.
- Contingent-fee generation from contract rules; lender-balance-aware replay that re-accrues interest on shortfalls.
- Validation on real (anonymised) lender data; load and security testing; frontend component and end-to-end tests.
- Per-user data ownership, encryption at rest, document deletion policy, server-side PDF/Excel export.
- Advanced modules: KFS hidden-charge audit, MCLR-to-EBLR comparison, balance-transfer analysis, prepayment optimisation, closure verification, Ombudsman packet.
