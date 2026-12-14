# LedgerTwin

**An Independent Loan-Ledger Reconstruction and Explainable Reconciliation System**

LedgerTwin is a student-level FinTech and audit analytics verification prototype. It independently reconstructs the expected repayment schedule and running balance of a loan (**Shadow Ledger**) directly from explicit contractual parameters and calculation-policy settings, reconstructs the dynamic actual loan ledger from posted transaction statements, and classifies financial discrepancies with full audit provenance.

> **Scope Disclaimer:** LedgerTwin is an **independent verification prototype**. It is **not** a loan management system (LMS), a fraud detector, a statutory audit opinion, or a blanket/full RBI compliance certification. Classified discrepancies represent analytical variances requiring human review.

---

## Core Capabilities (Phases 0–4 Backend Complete)

Given explicit contractual terms and CSV transaction statements, LedgerTwin deterministically detects, reconstructs, and explains:

- **Missing payments** (`MISSING_PAYMENT`, `MISSING_CONTRACTUAL_FEE`)
- **Duplicate payments** (`DUPLICATE_PAYMENT` — isolated in `unapplied_credit`, never silently posted to principal)
- **Late payments & grace-window timing shifts** (`LATE_PAYMENT`, `INCORRECT_AMOUNT_OR_DATE`)
- **Partial & excess payments** (`PARTIAL_PAYMENT`, `EXCESS_PAYMENT` enforcing `HOLD_UNALLOCATED` default unless policy specifies `PRINCIPAL_CURTAILMENT` or `ADVANCE_INSTALMENT_RESERVE`)
- **Unexpected fees & charges** (`UNEXPECTED_CHARGE`)
- **Interest calculation differences** (`INTEREST_CALCULATION_DIFFERENCE` via dynamic `EQUAL_MONTHLY` replay)
- **Reversals, refunds & ambiguous adjustments** (`ORPHAN_REVERSAL`, `AMBIGUOUS_REVERSAL`, `UNMATCHED_REFUND`, `AMBIGUOUS_PRINCIPAL_ADJUSTMENT`)
- **Outstanding balance mismatches** (`OUTSTANDING_BALANCE_MISMATCH` comparing reconstructed closing principal against Shadow Ledger baseline)

**Supported Initial Loan Product:** Fixed-rate monthly amortising loan (`fixed_rate_amortising_loan`) under explicit `EQUAL_MONTHLY` interest convention.

---

## Technology Stack

- **Python 3.12**
- **FastAPI** (REST API & versioned error contracts)
- **SQLAlchemy 2.x** + **SQLite** (relational persistence with `PrecisionDecimal` and foreign-key enforcement)
- **Pandas** + Python stdlib `csv` (CSV parsing with `dtype="string"` and strict `Decimal` coercion)
- **Python `decimal.Decimal`** (strict arbitrary-precision decimal arithmetic; binary `float` rejected)
- **Pydantic v2** & **pydantic-settings**
- **Pytest** (120 passing unit, integration, API, and end-to-end evaluation tests)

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

### Known Limitations & Deferred Work
- **Frontend UI (Phase 5):** Standalone React frontend is deferred to the next stage.
- **Unsupported Loan Conventions:** `ACT_365`, `ACT_360`, `THIRTY_360`, broken/odd-first-period interest, non-monthly frequencies, floating/step-rate loans, and automatic debit/credit polarity on `PRINCIPAL_ADJUSTMENT` CSV rows remain unsupported and are explicitly rejected or flagged for manual review.
- **Scope:** Zero ML, OCR, LLM extraction, automated fraud scoring, or statutory audit certification.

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

# 5. Run the full test suite from backend/ (120 tests)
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
- [Development Roadmap](docs/DEVELOPMENT_ROADMAP.md)
- [Testing Strategy](docs/TESTING_STRATEGY.md)
