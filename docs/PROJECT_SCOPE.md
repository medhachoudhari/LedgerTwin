# Project Scope

## 1. Purpose and Research Objective

**LedgerTwin** is an independent loan-ledger reconstruction and explainable reconciliation system developed as a student-level FinTech and audit analytics project.

Rather than trusting posted loan-servicing ledgers at face value, LedgerTwin:
1. Reads explicit loan contract parameters and an explicit **Calculation Policy**.
2. Independently computes the expected contractual schedule and running balances (**Shadow Ledger**).
3. Ingests posted transaction records.
4. Matches posted records against expected obligations and reconciles cash flows, interest accruals, fees, and balances.
5. Classifies discrepancies deterministically and emits human-readable, traceable explanations.

## 2. Supported Initial Product

- **Initial supported loan type:** **Fixed-rate amortising loan** (constant nominal annual interest rate, scheduled periodic instalments, explicit start/disbursement date, tenure, and explicit calculation policy).
- **Floating-rate extension (implemented after the MVP):** benchmark-linked amortising loans with periodic resets, verified against user-supplied, source-referenced benchmark history. Scope is the repo-linked home-loan shape (external benchmark + spread, fixed reset frequency, EMI recalculated or tenure extended). See [FLOATING_RATE_VERIFICATION.md](FLOATING_RATE_VERIFICATION.md).
- Still out of scope: moratoriums, step-up schedules, balloon structures, non-monthly instalments, daily-rest and other lender-specific rounding methods, and the advanced future modules (KFS hidden-charge audit, MCLR-to-EBLR comparison, balance-transfer analysis, prepayment optimisation, closure verification, Ombudsman packet).

## 3. Target Discrepancy Taxonomy

LedgerTwin is designed to identify and explain eight core discrepancy classes:
1. Missing payments
2. Duplicate payments
3. Late payments
4. Partial and excess payments
5. Incorrect payment amounts or dates
6. Unexpected charges
7. Interest calculation differences
8. Outstanding balance mismatches

## 4. Explicit Non-Goals & Disclaimers

- **Not a Loan Management System (LMS):** LedgerTwin does not originate loans, disburse funds, process payments, or mutate core banking records.
- **Not a Fraud Detector:** Discrepancies indicate arithmetic, timing, or posting variances relative to contractual terms — not criminal intent.
- **Not a Statutory Audit Opinion:** Outputs support analytical review and student research; they do not constitute a formal statutory audit sign-off.
- **No bundled regulatory or benchmark data:** LedgerTwin contains no RBI rates, circulars or clauses; benchmark rates are supplied by the user with a source reference, and reports quote only those references.
- **Not Blanket RBI Compliance Certification:** While explicit policy transparency aligns with sound auditability principles, LedgerTwin does not claim full or blanket regulatory compliance certification under RBI or other jurisdictions.
- **No Machine Learning or LLM components:** all matching, reconciliation, extraction and attribution rules are deterministic and rule-explainable. Document extraction is pattern matching whose output needs human acceptance.
- **Not a borrower-advice or approval tool:** not an EMI calculator, credit-scoring or loan-approval system, and it never concludes that a lender erred; outputs are possibilities to clarify. Not legal advice.
- **Frontend:** a React frontend now exists (see `frontend/README.md`); the backend remains the source of every calculation.

## 5. Data & Ground-Truth Boundaries

- **Synthetic Datasets:** Controlled synthetic loan contracts and synthetic posted transaction records will be generated with clearly labelled ground-truth discrepancy annotations. Synthetic records must **never** be represented as real bank records.
- **Public Reference Datasets (e.g., Home Credit):** Public datasets such as Home Credit may inform realistic feature distributions or exploratory schema thinking, but Home Credit does **not** provide complete loan contracts or verified reconciliation ground truth and must never be claimed as reconciliation ground truth.
