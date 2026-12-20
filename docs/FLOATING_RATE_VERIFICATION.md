# Floating-Rate Loan Verification (Extension)

This document describes the extension that evolves LedgerTwin from a fixed-rate reconciliation prototype into a **contract-grounded, benchmark-linked loan verification instrument**: it rebuilds what a floating-rate loan should look like from the contract terms and a user-supplied benchmark history, compares that with the lender's statement, tests several competing explanations for any difference, and produces an evidence-backed report.

> **What it is not.** It is not a loan management system, a calculator for borrowers' decisions, a credit-scoring or approval system, a chatbot, or an automatic fraud detector. Every result is an analytical possibility to put to the lender. Nothing here is legal advice, and the tests use **synthetic data only**; no accuracy on real lender data has been established.

The fixed-rate engine described in the other documents is unchanged and still passes all of its original tests. The extension is additive: new tables, services, routes and a new frontend page.

## 1. Status Against the Requested Modules

| Module | Status | What exists | What does not |
|---|---|---|---|
| 1. Loan contract understanding | **Partial** | Upload of loan agreements, KFS, sanction letters (text-layer PDF or `.txt`); deterministic extraction of benchmark, spread, day count, reset frequency/date, reset effect, plus loan amount, tenure, EMI and named charges; exact quote, page and clause per proposal; accept / edit / reject before use; missing terms listed, never assumed | No OCR (scanned PDFs are not read); English pattern matching only; no LLM extraction; no multi-document conflict resolution beyond flagging |
| 2. Independent Shadow Ledger | **Implemented** | Decimal-only floating-rate reconstruction; ACT/365, ACT/360, 30/360 (US bond basis), equal-monthly; resets with lag, mid-period splitting; EMI recalculated or tenure extended; reproducible fingerprint; never reads the statement | Only fixed-frequency resets from an explicit first date; other 30/360 variants; daily rounding |
| 3. RBI repo-rate tracking | **Partial** | Effective-dated benchmark history from a source-referenced CSV, with a rate chart and change timeline; spread; **reset verification** (for each contractual reset up to the as-of date: benchmark point, expected change, whether the charged rate followed it); detection of rate changes that fall outside the reset schedule; observations of possible delayed, missed or incorrect transmission | **No benchmark data is bundled** (none could be verified in this environment); the user must supply every rate with a source |
| 4. Actual vs expected reconciliation | **Implemented (scope below)** | CSV import and normalisation (existing); payment, fee, duplicate, missing, partial, late, reversal and refund matching against the floating ledger; interest verified per period; balance comparison; three-way classification; source rows preserved | Balance is derived from matched payments, not a lender balance, unless the user supplies one; no re-accrual of interest on a shortfall; contingent fees are not generated from rules |
| 5. Fault attribution | **Implemented (bounded)** | 15 fixed single hypotheses, plus one "this reset was applied late" hypothesis for each reset the reset verification suspects, and their pairwise combinations, each a full re-calculation; fit statuses with residuals, no invented confidence; overlap handled by joint recalculation; indistinguishable fits reported | Fixed catalogue (plus the data-driven late-reset candidates); one late reset at a time; payment posting, duplicates and unexpected charges are handled by the payment reconciliation, not attributed to interest |
| 6. Evidence-aware investigation | **Partial** | Missing-evidence list generated from the results; evidence that would separate competing explanations; each finding linked to statement rows, benchmark source references and document quotes | Reset notices are stored but **not parsed or compared**; missing notices are detected only as "none uploaded" |
| 7. Financial impact | **Implemented** | Verified month-wise and cumulative statement-vs-expected difference; estimated scenarios (observed periods, outstanding principal, whole-loan interest); comparison table | Principal effect is an estimate; no lender balance in the statement |
| 8. Explainable audit report | **Implemented** | 12-section report as JSON and printable HTML, stored with a SHA-256 hash, reproducible from stored runs | No server-generated PDF/Excel |

Advanced future modules (KFS hidden-charge and bundled-insurance audit, MCLR-to-EBLR comparison, balance-transfer cost, prepayment optimisation, closure verification, Ombudsman packet) are **not implemented**. The architecture leaves room for them: each is a new service reading the same stored runs and documents.

## 2. End-to-End Workflow

1. **Benchmark history**: `POST /api/v1/benchmarks/import`.
2. **Documents** (optional but recommended): `POST /api/v1/contracts/{id}/documents`, review proposals, `POST /api/v1/documents/extractions/{eid}/decision`, then `POST /api/v1/contracts/{id}/rate-terms/from-documents`.
3. **Rate terms**: `PUT /api/v1/contracts/{id}/rate-terms` (new DRAFT version), `POST .../rate-terms/confirm` once every term is present.
4. **Shadow Ledger**: `POST /api/v1/contracts/{id}/floating-ledger/generate`.
5. **Statement import**: existing `POST /api/v1/contracts/{id}/transactions/import`.
6. **Interest verification**: `POST .../rate-verification`.
7. **Payments and fees**: `POST .../floating-reconciliation`.
8. **Explanations**: `POST .../fault-attribution`.
9. **Impact and report**: `GET .../financial-impact`, `POST .../floating-audit-report`, `GET .../floating-audit-report?format=html|json`.

The frontend page **Floating-Rate Verification** (`/floating-rate`) walks the same eight steps as tabs.

A contract is created with the usual `POST /api/v1/contracts`. For a floating loan its `annual_interest_rate` field is informational (the rate stated at sanction) and is **not used** by the floating engine; the calculation uses the confirmed rate terms.

## 3. Calculation Policy

All arithmetic is `decimal.Decimal` with a 34-digit working context and explicit rounding (`monetary_precision`, `rounding_mode` from the contract's policy).

- **Rate in force.** From each reset date the annual rate is `benchmark(reset date − reference lag) + spread`, where the benchmark is the latest history point effective on or before the observation date (a change applies from its own effective date). Before the first reset, the contract's stated initial rate applies if declared; otherwise the benchmark at disbursement plus spread. If no benchmark point exists on or before the needed date, the calculation **fails with `BENCHMARK_DATA_MISSING`**; no rate is assumed.
- **Reset dates.** `first_reset_date` advanced by `reset_frequency_months`, anchor-day preserving.
- **Interest per instalment.** For each rate segment of the period: `opening balance × annual rate × year fraction`; segments are split at any reset inside the period; the sum is rounded once per instalment. Year fractions: ACT/365 (days/365), ACT/360, 30/360 US bond basis, or 1/12 for `EQUAL_MONTHLY` (which cannot split a period and refuses to).
- **Instalments.** The first EMI is the annuity on `rate/12` over the tenure. `RECALC_EMI` recomputes it on the outstanding balance and remaining instalments at the first instalment after a reset. `EXTEND_TENURE` keeps the EMI and runs until the balance clears (cap 600 instalments). The final instalment clears the balance exactly.
- **Reproducibility.** Every ledger carries a SHA-256 fingerprint of the terms and the benchmark points used; identical inputs give an identical fingerprint and rows.
- **Independence.** The engine accepts only contract terms and a benchmark history. It has no parameter or code path that reads a statement.

**Terms must be usable before they can be confirmed.** Confirming runs the same structural checks as the engine (dates, ranges, a non-blank benchmark, and for `EQUAL_MONTHLY` that every reset falls on an instalment date), so terms the engine would reject are refused with `RATE_TERMS_INVALID` (or `UNSUPPORTED_CONVENTION`) instead of failing later at generation.

Contract terms are never defaulted: reset effect, reference lag, day count and the initial-rate basis must be stated by the user. A term missing from a document is reported as "not found", not guessed.

## 4. Benchmark History

CSV columns: `benchmark_name, effective_date (YYYY-MM-DD), rate_percent, source_reference` (optional `notes`). A header-only template is in `data/benchmark_rates_template.csv`.

- Every row needs a `source_reference`; unsourced rows are rejected.
- A file with any invalid row is rejected whole. A row repeating a stored rate is skipped; a different rate for a stored date is a conflict and is never overwritten.
- File name, row number and the original rate text are stored per point.
- LedgerTwin does not contain, fetch or assert RBI circulars or rates. The report quotes only the source references the user supplied.

## 5. Contract Documents and Extraction

- **Accepted:** text-layer PDF and UTF-8 `.txt`, up to 10 MB / 200 pages. Encrypted or unreadable PDFs are refused with a reason; a PDF with no text layer is stored and flagged `NO_TEXT_LAYER`.
- **Extraction** is regular-expression pattern matching (`services/documents/extraction.py`), not interpretation. Each proposal stores the matched quote, page, character span, nearest numbered clause and surrounding context. Disagreeing values are flagged. Dates written `dd/mm/yyyy` are read as DD/MM/YYYY and noted.
- **Nothing is used until a person accepts it.** Accept may carry a corrected value (validated). `from-documents` turns accepted rate-term proposals into a **DRAFT** version, with document, page, clause and quote filled in as the term source; it must still be confirmed. Loan amount and tenure are compared with the contract record and never applied.
- **Reset notices and `OTHER` documents are stored as evidence only.**
- **Protection limits:** documents are kept in the SQLite database **unencrypted**, any signed-in user can read them (no per-user ownership), and there is no delete endpoint because reports cite them. `pypdf` parses uploaded PDFs; untrusted-PDF parsing carries the usual library risk and has not been security reviewed.

## 6. Interest Verification

Per instalment period, posted `INTEREST_CHARGE` rows (date in `(period start, due date + window]`, window 0–10 days) are compared with expected interest: status (within tolerance / above / below / no interest posted), implied rate, difference in basis points, and the statement rows and benchmark evidence. The implied rate uses the **expected** opening balance, because the statement has no balance column.

Observations (`POSSIBLE_DELAYED_REDUCTION_TRANSMISSION`, `POSSIBLE_DELAYED_INCREASE_TRANSMISSION`, `POSSIBLE_RATE_ABOVE/BELOW_EXPECTED`) are possibilities. The only **verified** figure is statement interest minus contract-based expected interest, for periods that have posted interest.

**Reset verification.** `reset_checks` lists each contractual reset on or before the as-of date with the benchmark point used (effective date, observation date, source reference), the previous and expected rate, the implied rate in the first full period after the reset, and a status: `FOLLOWED_EXPECTED_RATE`, `STILL_AT_PREVIOUS_RATE`, `NEITHER_RATE`, `NO_STATEMENT_DATA` or `NO_CHANGE_EXPECTED`. `rate_changes_outside_reset_schedule` lists consecutive periods whose implied rate moved although the contract implies no change. Both are observations, not findings.

## 7. Fault Attribution

Each hypothesis re-runs the whole loan under one altered assumption and compares predicted interest per instalment with the statement. Single hypotheses (reset-specific ones are generated only for resets that the reset verification flags `STILL_AT_PREVIOUS_RATE` or `NEITHER_RATE`): that reset applied at the next instalment date instead; previous benchmark value used (delayed transmission); reductions not passed on; reset schedule one month earlier or one or two months later; rate applied from the benchmark change date; rate applied back to period start; three alternative day counts; three alternative rounding modes; a fitted spread; a fitted constant balance offset. Pairs from different families are evaluated jointly.

- **Statuses:** `FITS_ALL_OBSERVED_PERIODS`, `PARTIAL` (explains at least half and more than the contract expectation), `DOES_NOT_FIT`, `INSUFFICIENT_EVIDENCE`. No confidence percentages are produced.
- **Safeguards:** fitted parameters need at least three observed periods; combinations appear only if they beat each of their parts; hypotheses identical to the contract on this loan are omitted; equal fits are listed as indistinguishable with the evidence that would separate them; combined effects come from one joint recalculation and the difference from a naive sum is reported.
- **Not tested here:** incorrect payment posting, duplicate transactions, unexpected charges, balance errors beyond a constant offset (see §8).

## 8. Payment and Fee Reconciliation

The floating ledger is presented to the existing matching engine (oldest instalment first; partial, late, aggregate, multi-instalment, duplicate, reversal, refund, contractual fee). Interest rows are excluded (handled in §6). Each row is classified **contractually explained**, **requires clarification** or **unsupported by available evidence** (a charge with no recorded contractual fee and no proposal in any uploaded document; it does not mean the charge is wrong). A balance block shows the expected outstanding principal, a figure derived from matched payments, and, if supplied, the lender-reported balance.

## 9. Impact and Report

Impact separates **verified** differences from **estimated** scenarios (each labelled "holds only if this explanation is true"). The report has 12 sections: loan summary; contractual terms and sources; expected Shadow Ledger; actual statement rows; reconciliation results; discrepancies; fault hypotheses; supporting calculations; financial impact; missing evidence; references as supplied by the user; recommended questions for the lender. It is stored with its SHA-256 hash, can be regenerated identically from the same runs, and carries a not-legal-advice disclaimer. HTML output escapes all content.

## 10. Schema Creation and Upgrade

The project does not use Alembic. `init_db` calls `ensure_schema` (`backend/app/database/schema.py`) at startup: it creates missing tables, adds missing **nullable** columns to existing tables with `ALTER TABLE ... ADD COLUMN`, and **refuses to start** with an explicit message if an existing table lacks a NOT NULL column that cannot be back-filled. Nothing is dropped, renamed or retyped. `schema_drift` reports differences between a database and the models. Tested: a fresh database, an older 16-table database that gains the nine new tables with its data intact, an added column, a blocked required column, and foreign-key enforcement with cascading delete.

## 11. Data Model Additions

Nine tables (25 in total): `benchmark_rates`, `contract_rate_terms` (versioned, DRAFT/CONFIRMED), `floating_ledger_runs`, `rate_verification_runs`, `attribution_runs`, `payment_reconciliation_runs`, `floating_audit_reports`, `contract_documents`, `document_extractions`. Runs and reports are append-only by application design (new runs flip an `is_latest` flag; nothing is overwritten). See `DATABASE_DESIGN.md`.

## 12. Frontend, Verification and Known Limits

- **Frontend:** the page includes a benchmark rate chart, interest and rate charts (expected vs charged, expected vs implied), a cumulative-impact chart, a per-instalment calculation trace (segments, benchmark points, sources), a reset-verification table, terms version history, and a report view that reloads the latest stored report. Charts are for orientation; exact decimal strings are in the tables and tooltips.
- **Tests (fresh run):** 252 backend tests pass (137 before this extension, 115 added); 27 frontend unit tests pass; the type check and production build are clean. Added backend tests cover the engine, benchmark API, rate terms and confirm-time validation, interest and reset verification, attribution, impact and report, documents, payment reconciliation, authentication and role enforcement over every business endpoint, schema upgrade and referential integrity, and an integrated end-to-end scenario with sign-in enforced.
- **Browser end-to-end:** `scripts/e2e_floating_ui.cjs` (optional; needs Playwright and a disposable database) drives the whole workflow through the UI on a synthetic loan: benchmark upload, document review, terms confirmation, ledger and calculation trace, verification and reset check, payments, explanations, impact chart, report generation, download and reload, a read-only user, and a 390 px layout check. It passed on the final code.
- **What the tests show:** arithmetic against hand-derived values, that injected synthetic faults are identified, and that unsupported cases are refused or reported. **They do not show accuracy on real lender data**, performance at scale, or security.
- **Still missing:** OCR and non-English documents; parsing of reset notices; contingent-fee generation from contract rules; a lender-balance-aware replay; server-side PDF/Excel export; per-user data ownership; encryption at rest; document deletion; frontend component and end-to-end tests in the repository.
