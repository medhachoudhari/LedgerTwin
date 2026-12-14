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
- Extensions (e.g., floating rates, moratoriums, step-up schedules) are intentionally out of scope for the initial MVP so that core arithmetic and reconciliation determinism remain verifiable.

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
- **Not Blanket RBI Compliance Certification:** While explicit policy transparency aligns with sound auditability principles, LedgerTwin does not claim full or blanket regulatory compliance certification under RBI or other jurisdictions.
- **No Machine Learning in Initial MVP:** All matching, reconciliation, and discrepancy classification rules in the MVP must be deterministic and rule-explainable.
- **No Frontend in Backend Phases:** UI/frontend components (React/HTML/CSS) will be built separately at the final stage.

## 5. Data & Ground-Truth Boundaries

- **Synthetic Datasets:** Controlled synthetic loan contracts and synthetic posted transaction records will be generated with clearly labelled ground-truth discrepancy annotations. Synthetic records must **never** be represented as real bank records.
- **Public Reference Datasets (e.g., Home Credit):** Public datasets such as Home Credit may inform realistic feature distributions or exploratory schema thinking, but Home Credit does **not** provide complete loan contracts or verified reconciliation ground truth and must never be claimed as reconciliation ground truth.
