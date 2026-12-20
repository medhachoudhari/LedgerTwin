# LedgerTwin

**An Independent Loan-Ledger Reconstruction and Explainable Reconciliation System**
*(extended with Contract-Grounded Floating-Rate Loan Verification and Explainable Discrepancy Attribution)*

LedgerTwin is a student-level FinTech and audit analytics verification prototype. It independently reconstructs the expected repayment schedule and running balance of a loan (**Shadow Ledger**) directly from explicit contractual parameters and calculation-policy settings, reconstructs the dynamic actual loan ledger from posted transaction statements, and classifies financial discrepancies with full audit provenance.

> **Scope Disclaimer:** LedgerTwin is an **independent verification prototype**. It is **not** a loan management system (LMS), a fraud detector, a statutory audit opinion, or a blanket/full RBI compliance certification. Classified discrepancies represent analytical variances requiring human review.

---

## Core Capabilities (Fixed-Rate Phases 0–4, Frontend, Floating-Rate Extension)

Given explicit contractual terms and CSV transaction statements, LedgerTwin deterministically detects, reconstructs, and explains:

- **Missing payments** (`MISSING_PAYMENT`, `MISSING_CONTRACTUAL_FEE`)
- **Duplicate payments** (`DUPLICATE_PAYMENT` — isolated in `unapplied_credit`, never silently posted to principal)
- **Late payments & grace-window timing shifts** (`LATE_PAYMENT`, `INCORRECT_AMOUNT_OR_DATE`)
- **Partial & excess payments** (`PARTIAL_PAYMENT`, `EXCESS_PAYMENT` enforcing `HOLD_UNALLOCATED` default unless policy specifies `PRINCIPAL_CURTAILMENT` or `ADVANCE_INSTALMENT_RESERVE`)
- **Unexpected fees & charges** (`UNEXPECTED_CHARGE`)
- **Interest calculation differences** (`INTEREST_CALCULATION_DIFFERENCE` via dynamic `EQUAL_MONTHLY` replay)
- **Reversals, refunds & ambiguous adjustments** (`ORPHAN_REVERSAL`, `AMBIGUOUS_REVERSAL`, `UNMATCHED_REFUND`, `AMBIGUOUS_PRINCIPAL_ADJUSTMENT`)
- **Outstanding balance mismatches** (`OUTSTANDING_BALANCE_MISMATCH` comparing reconstructed closing principal against Shadow Ledger baseline)

**Supported loan products:** fixed-rate monthly amortising loans (`EQUAL_MONTHLY`), and benchmark-linked (floating-rate) monthly amortising loans, which support `ACT_365`, `ACT_360`, `THIRTY_360` and `EQUAL_MONTHLY` interest with periodic resets.

### Floating-Rate Verification (extension)

For a benchmark-linked loan, LedgerTwin independently rebuilds what the contract and a **user-supplied, source-referenced benchmark history** support, and compares it with the lender's statement:

- **Contract documents:** upload a loan agreement, sanction letter or KFS (text-layer PDF or `.txt`); candidate terms are proposed with exact quote, page and clause, and used only after a person accepts them. Missing terms are listed, never assumed, and calculations run only on confirmed terms.
- **Independent floating-rate Shadow Ledger:** Decimal arithmetic, resets with reference lag, mid-period rate splits, EMI recalculation or tenure extension; never reads the statement; reproducible fingerprint.
- **Verification:** interest per period against expected, a reset-by-reset check of whether the charged rate followed each contractual reset, possible delayed or missed rate transmission, and payments, fees, duplicates and balance with a three-way classification (contractually explained / requires clarification / unsupported by available evidence).
- **Fault attribution:** competing explanations (delayed transmission, wrong spread or reset date, day count, rounding, balance offset, and combinations) each tested by full re-calculation, reported as fits with residuals, never as accusations or invented confidence scores.
- **Impact and report:** verified differences kept separate from estimated scenarios; a hashed 12-section audit report (JSON / printable HTML) with missing evidence and recommended questions for the lender.

See [docs/FLOATING_RATE_VERIFICATION.md](docs/FLOATING_RATE_VERIFICATION.md). **No benchmark or RBI data is bundled**, all tests use synthetic data, and results are possibilities to clarify with the lender, not legal advice.

---

## Technology Stack

- **Python 3.12**
- **FastAPI** (REST API & versioned error contracts)
- **SQLAlchemy 2.x** + **SQLite** (relational persistence with `PrecisionDecimal` and foreign-key enforcement)
- **Pandas** + Python stdlib `csv` (CSV parsing with `dtype="string"` and strict `Decimal` coercion)
- **Python `decimal.Decimal`** (strict arbitrary-precision decimal arithmetic; binary `float` rejected)
- **Pydantic v2** & **pydantic-settings**
- **pypdf** (reads text-layer PDF contract documents)
- **Pytest** (252 passing unit, integration, API, authorization and end-to-end tests) and **Vitest** (27 frontend unit tests)
- **Frontend:** React 19, TypeScript, Vite, Tailwind (see `frontend/README.md`)

---

## Architecture Summary (Phases 0–4 Implemented)

- **Phase 0 (Foundation):** Environment-backed `Settings`, structured logging, SQLite setup (`PRAGMA foreign_keys=ON`), `PrecisionDecimal`, `/health` and `/api/v1/health`.
- **Phase 1 (Contract & Amortisation Engine):** Validated `LoanContract`, explicit `CalculationPolicySettings`, and pure `AmortizationService` supporting `EQUAL_MONTHLY` level-EMI amortisation, separate zero-interest loans, anchor-preserving monthly due dates, and explicit rejection of `ACT_365` / `ACT_360` / `THIRTY_360` and non-monthly frequencies.
- **Phase 2 (CSV Transaction Ingestion):** `TransactionIngestionService` supporting UTF-8 / UTF-8-SIG files, configurable column mappings, row-numbered validation, upload size/row caps, and SHA-256 `row_fingerprint` duplicate prevention across batches.
- **Phase 3 (Independent Shadow Ledger Generation):** `ShadowLedgerService` generating expected `DISBURSEMENT`, unconditional `CONTRACTUAL_FEE`, and `SCHEDULED_EMI` events independently of lender statements, persisted as immutable SHA-256 snapshot-hashed runs.
- **Phase 4 (Matching, Dynamic Reconstruction, Discrepancy Classification, Audit & APIs):**
  - `TransactionMatchingService`: Confidence-tiered deterministic matching (`EXACT`, `HIGH`, `MEDIUM`, `LOW`, `NONE`), reversal pairing, refund resolution, and duplicate detection.
  - `ReconciliationService`: Chronological `EQUAL_MONTHLY` running-balance replay (`ACCRUAL_BEFORE_PAYMENT`), tracking `principal_outstanding`, `interest_due`, `fee_due`, `unapplied_credit`, `advance_instalment_reserve`, `unreconciled_reversal_debit`, and `unreconciled_refund_debit` separately without recognizing unearned future interest early.
  - `DiscrepancyClassificationService`: Classifies all 14 `ExceptionType`s with `ExceptionSeverity`, `ExceptionConfidence`, neutral explanations, and balance-point/transaction provenance.
  - `AuditReportService`: Compiles `ExplainableAuditReport` preserving calculation history, policy snapshots, evidence, and append-only `ReviewerDecision` logs across `/api/v1/contracts/{contract_id}/reconcile` and `/api/v1/reconciliation/runs/{run_id}/...`.

- **Phase 5 (Frontend & Authentication):** React single-page application and role-based sign-in (`docs/AUTHENTICATION.md`).
- **Phase 6 (Floating-rate extension):** benchmark history, document upload with term proposals, confirmed rate terms, floating Shadow Ledger, interest and payment verification, fault attribution, impact analysis and audit report (`docs/FLOATING_RATE_VERIFICATION.md`). 59 API endpoints and 25 tables in total.

### Known Limitations & Deferred Work
- **Fixed-rate engine:** `ACT_365`, `ACT_360`, `THIRTY_360`, broken/odd-first-period interest, non-monthly frequencies, step-rate loans, and automatic debit/credit polarity on `PRINCIPAL_ADJUSTMENT` CSV rows are unsupported there and are rejected or flagged for manual review. (The floating-rate engine supports the three day counts.)
- **Floating-rate extension:** no OCR (scanned documents are not read); extraction is English pattern matching; reset notices are stored but not parsed; contingent fees are not generated from contract rules; the balance comparison is derived from matched payments unless the user supplies the lender's figure; no benchmark data is bundled.
- **Data protection:** uploaded documents are stored unencrypted, any signed-in user can read them (no per-user ownership), and there is no delete endpoint.
- **Validation:** tested on synthetic data only; no real-lender accuracy, performance or security assessment.
- **Scope:** no machine learning, LLM extraction, automated fraud scoring or statutory audit certification.

---

## Quick Start (Windows PowerShell)

```powershell
# 1. Create and activate a project-local virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install backend dependencies
pip install -r backend\requirements.txt

# 3. Copy environment template
Copy-Item .env.example .env

# 4. Run the FastAPI server from backend/
Set-Location backend
..\.venv\Scripts\uvicorn.exe app.main:app --reload

# 5. Run the full test suite from backend/ (252 tests)
..\.venv\Scripts\python.exe -m pytest
```

---

## Documentation Index

- [API Documentation](docs/API_DOCUMENTATION.md)
- [Project Scope](docs/PROJECT_SCOPE.md)
- [System Architecture](docs/SYSTEM_ARCHITECTURE.md)
- [Financial Calculation Policy](docs/FINANCIAL_CALCULATION_POLICY.md)
- [Database Design](docs/DATABASE_DESIGN.md)
- [Phase 4 Reconciliation Design](docs/PHASE4_RECONCILIATION_DESIGN.md)
- [Authentication](docs/AUTHENTICATION.md)
- [Floating-Rate Verification (extension)](docs/FLOATING_RATE_VERIFICATION.md)
- [Development Roadmap](docs/DEVELOPMENT_ROADMAP.md)
- [Testing Strategy](docs/TESTING_STRATEGY.md)
