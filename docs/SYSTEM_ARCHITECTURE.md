# System Architecture

## 1. Architectural Principles

1. **Backend-First & Domain Isolation:** Financial calculation, matching, running-balance replay, discrepancy classification, and report assembly reside strictly in `backend/app/services/` and `backend/app/utils/`, completely decoupled from FastAPI HTTP transport in `backend/app/routes/`.
2. **Explicit Policy Binding:** Every calculation and reconciliation run binds explicitly to persisted `CalculationPolicySettings` and `ReconciliationPolicyConfig` snapshots. Day-count, rounding, payment allocation, and excess-payment rules are never hard-coded implicitly.
3. **Decimal-Only Monetary Arithmetic:** All monetary amounts, interest rates, fees, and tolerances use Python `decimal.Decimal` (with 34-digit intermediate calculation contexts where applicable) and lossless `PrecisionDecimal` SQLite storage—never IEEE-754 `float`.
4. **Deterministic & Explainable Pipeline:** Each stage emits immutable, inspectable artifacts: validated contract -> amortisation schedule -> Shadow Ledger -> match pairs -> reconstructed balance timeline -> discrepancies -> explainable audit report -> immutable reviewer decisions.

## 2. Layered Backend Structure

```text
backend/app/
├── main.py                  # FastAPI app factory, lifespan startup/shutdown, exception handlers
├── core/                    # Settings (env vars), calculation policy enums, logging, exceptions
├── database/                # SQLAlchemy 2.x DeclarativeBase, engine, session dependency, PrecisionDecimal,
│                            #   schema.py (additive schema upgrade and drift check run at startup)
├── models/                  # SQLAlchemy 2.x ORM models (contracts, schedules, batches, shadow ledger, reconciliation, audit)
├── schemas/                 # Pydantic v2 request/response DTOs
├── routes/                  # Thin FastAPI routers (contracts, transactions, shadow-ledger, reconciliation, auth, benchmarks,
│                            #   rate-terms, floating-reconciliation, documents, floating report)
├── services/                # Isolated domain services:
│   ├── contract/            #   Loan contract validation & persistence
│   ├── amortization/        #   Expected amortisation schedule computation & persistence
│   ├── transactions/        #   CSV transaction ingestion, normalization & duplicate detection
│   ├── shadow_ledger/       #   Event-by-event expected Shadow Ledger reconstruction
│   ├── matching/            #   Deterministic posted-to-expected matching & reversal/refund pairing
│   ├── reconciliation/      #   Dynamic running-balance reconstruction & run repository
│   ├── discrepancy/         #   Rule-based discrepancy classification & evidence linking
│   ├── audit/               #   Immutable audit logs, reviewer decisions & explainable report service
│   ├── auth/                #   Accounts, scrypt hashing, sessions, roles (see AUTHENTICATION.md)
│   ├── benchmark/           #   Floating-rate extension: benchmark history model, CSV import, effective-date lookup
│   ├── floating/            #   Floating-rate Shadow Ledger engine (day counts, resets, EMI recalculation / tenure extension)
│   ├── rate_terms/          #   Versioned contract rate terms: draft, confirm, conversion to engine inputs
│   ├── rate_verification/   #   Per-period comparison of lender-charged interest with the expected rate
│   ├── attribution/         #   Fault-hypothesis engine (re-calculation under altered assumptions)
│   ├── floating_reconciliation/ # Payments / fees / balance against the floating ledger via the existing matching engine
│   ├── documents/           #   Contract document storage, text extraction, deterministic term proposals with provenance
│   ├── impact/              #   Verified vs estimated financial impact
│   └── audit_report/        #   12-section hashed audit report (JSON / HTML) for the floating-rate workflow
└── utils/                   # Shared pure helpers (Decimal quantization, anchor-preserving date math)
```

## 3. Data & Execution Flow (Fixed-Rate Pipeline, Phases 0–4)

1. **Contract Validation (`services/contract`) [Implemented — Phase 1]:** Validates principal, nominal annual interest rate, tenure, dates, fees, and explicit calculation policy with zero silent contractual defaults.
2. **Amortisation (`services/amortization`) [Implemented — Phase 1]:** Computes baseline `EQUAL_MONTHLY` EMI schedules (including zero-interest loans) with explicit final-instalment rounding residuals.
3. **Transaction Ingestion (`services/transactions`) [Implemented — Phase 2]:** Parses UTF-8 / UTF-8-SIG CSV files via stdlib `csv.reader` and Pandas (`dtype="string"`), validates `Decimal` amounts and currencies, and blocks in-file/repeated duplicates via SHA-256 `row_fingerprint`.
4. **Shadow Ledger Generation (`services/shadow_ledger`) [Implemented — Phase 3]:** Independently generates `DISBURSEMENT`, unconditional `CONTRACTUAL_FEE`, and `SCHEDULED_EMI` events purely from contractual terms without reading imported statements, preserving SHA-256 snapshot-hashed run history.
5. **Transaction Matching (`services/matching`) [Implemented — Phase 4 Stage 2]:** deterministically links posted transactions to Shadow Ledger events across confidence tiers (`EXACT`, `HIGH`, `MEDIUM`, `LOW`, `NONE`), pairs reversals (`exact` vs `AMBIGUOUS_REVERSAL` / `ORPHAN_REVERSAL`), resolves refunds causally, detects duplicates (`DUPLICATE_SUSPECTED`), and enforces due-date causality on contingent `LATE_FEE` postings.
6. **Dynamic Balance Reconstruction (`services/reconciliation`) [Implemented — Phase 4 Stage 3]:** Replays timeline events chronologically under `ACCRUAL_BEFORE_PAYMENT`, computes dynamic `EQUAL_MONTHLY` period interest against carrying `reconstructed_principal_balance`, tracks `interest_due`, `fee_due`, `unapplied_credit`, `advance_instalment_reserve`, and isolated reversal/refund debits separately, and persists immutable runs.
7. **Discrepancy Classification (`services/discrepancy`) [Implemented — Phase 4 Stage 4]:** Classifies all 14 `ExceptionType`s (`MISSING_PAYMENT`, `PARTIAL_PAYMENT`, `EXCESS_PAYMENT`, `LATE_PAYMENT`, `INCORRECT_AMOUNT_OR_DATE`, `DUPLICATE_PAYMENT`, `UNEXPECTED_CHARGE`, `INTEREST_CALCULATION_DIFFERENCE`, `OUTSTANDING_BALANCE_MISMATCH`, `ORPHAN_REVERSAL`, `AMBIGUOUS_REVERSAL`, `UNMATCHED_REFUND`, `AMBIGUOUS_PRINCIPAL_ADJUSTMENT`, `MISSING_CONTRACTUAL_FEE`) with severities, confidence levels, non-fraud explanations, and balance-point/transaction links.
8. **Audit & Reporting (`services/audit`) [Implemented — Phase 4 Stages 4–5]:** Persists stage execution logs and append-only `REVIEWER_DECISION` dispositions, compiling complete `ExplainableAuditReport` packages via FastAPI `/api/v1/reconciliation/runs/{run_id}/audit-report`.

## 4. Floating-Rate Extension Flow

Added after the fixed-rate pipeline without altering it (details in [FLOATING_RATE_VERIFICATION.md](FLOATING_RATE_VERIFICATION.md)):

1. **Benchmark history** (`services/benchmark`): user-supplied, source-referenced rates with effective dates.
2. **Documents** (`services/documents`): uploaded agreements yield *proposed* terms with quote, page and clause; a person accepts, edits or rejects them.
3. **Rate terms** (`services/rate_terms`): versioned, with gaps listed rather than assumed; **no calculation runs until a complete version is confirmed**.
4. **Floating Shadow Ledger** (`services/floating`): pure and deterministic; takes only terms and benchmark history, never a statement; returns a reproducibility fingerprint.
5. **Interest verification** (`services/rate_verification`) and **payment/fee reconciliation** (`services/floating_reconciliation`, which presents the floating ledger to the existing `matching` engine).
6. **Fault attribution** (`services/attribution`): competing explanations tested by full re-calculation.
7. **Impact and report** (`services/impact`, `services/audit_report`): verified and estimated figures kept apart; hashed, reproducible report.

Design rules kept from the original architecture: services are pure and separate from HTTP; money is `Decimal` only; every result stores its inputs (fingerprints, policy, source rows, quotes) so it can be explained and reproduced. Deterministic calculation is separate from document extraction, and extraction output never reaches a calculation without human acceptance. No machine-learning or LLM component is used.

## 5. Frontend

A React 19 / TypeScript / Vite single-page application in `frontend/` consumes the `/api/v1` API through a same-origin dev proxy (the backend enables no CORS). Pages cover the fixed-rate workflow, authentication, settings and the **Floating-Rate Verification** page (`/floating-rate`, eight steps as tabs, with charts, a per-instalment calculation trace and a reset-verification table). See `frontend/README.md`.

## 6. Current Boundary

Implemented and tested on synthetic data: everything above. Not implemented: OCR, parsing of reset notices, contingent-fee generation from contract rules, a lender-balance-aware replay, server-side PDF/Excel export, per-user data ownership, encryption at rest, document deletion, and the advanced future modules listed in `FLOATING_RATE_VERIFICATION.md`.
