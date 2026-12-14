# LedgerTwin — Phase 4: Reconciliation Engine Design

> **Status:** Design Specification Only (Not Yet Implemented)  
> **Scope Disclaimer:** LedgerTwin is an independent verification prototype. Identified discrepancies represent arithmetic, timing, or posting exceptions requiring analytical investigation—**not** fraud determinations, statutory audit opinions, or blanket RBI compliance certifications.

---

## 1. Existing Architecture Findings

Inspection of the completed Phases 0–3 codebase establishes the exact baseline that Phase 4 must build upon without breaking backward compatibility:

| Layer | Existing Implementation | Verified Constraints & Gaps for Phase 4 |
|---|---|---|
| **Core Config & Policy** (`backend/app/core/config.py`) | Defines `DayCountConvention` (`ACT_365`, `ACT_360`, `THIRTY_360`, `EQUAL_MONTHLY`), `RoundingMode`, `PaymentAllocationOrder` (`FEES_INTEREST_PRINCIPAL`, `INTEREST_FEES_PRINCIPAL`, `INTEREST_PRINCIPAL_FEES`, `PRINCIPAL_FIRST`), and `CalculationPolicySettings` (`grace_period_days`, `amount_tolerance`, `date_tolerance_days`). | **[Already supported]** Policy enums and tolerances exist and are persisted per contract in `calculation_policies`. **[Requires modification]** Add explicit reconciliation policy options (`processing_fee_treatment`, `disbursement_reconciliation_mode`, `excess_payment_handling`) without silent guessing. |
| **Contract & Amortisation** (`services/contract/`, `services/amortization/`) | Validates `LoanContract` (`fixed_rate_amortising_loan`), `ContractFee` (`PROCESSING_FEE`, `LATE_PAYMENT_FEE`, `BOUNCE_FEE`, `PREPAYMENT_FEE`, `OTHER_FEE`), and computes exact `Decimal` monthly schedules under `EQUAL_MONTHLY` (`MONTHLY` frequency). | **[Already supported]** Pure `Decimal` EMI, principal/interest split, month-end date anchor, and final-instalment rounding. **[Constraint]** `ACT_365`, `ACT_360`, `THIRTY_360` are explicitly rejected (`UnsupportedConventionError`). `ContractFee` lacks a fee-settlement mode flag. |
| **Transaction Ingestion** (`services/transactions/`, `models/transaction.py`) | Imports UTF-8/UTF-8-SIG CSVs into `posted_transactions` and `ingestion_batches`. Supports `PAYMENT`, `PRINCIPAL_ADJUSTMENT`, `INTEREST_CHARGE`, `FEE_CHARGE`, `LATE_FEE`, `REVERSAL`, `REFUND`, `OTHER`. Deduplicates identical source rows via SHA-256 `row_fingerprint`. | **[Already supported]** Source provenance (`source_file`, `source_row_number`, `ingestion_batch_id`), strict `Decimal` amounts (`> 0`), `transaction_date`, optional `value_date`. **[Gaps]** No `DISBURSEMENT` `TransactionType`, no `debit_credit` direction on `PRINCIPAL_ADJUSTMENT`, and no `reversed_transaction_ref` linkage column. |
| **Shadow Ledger** (`services/shadow_ledger/`, `models/shadow_ledger.py`) | Independently generates immutable, snapshot-hashed runs (`shadow_ledger_runs`, `shadow_ledger_events`) containing `DISBURSEMENT`, unconditional `CONTRACTUAL_FEE` (`PROCESSING_FEE` only), and `SCHEDULED_EMI` events. | **[Already supported]** Event IDs (`SLE-...`), `schedule_reference`, `instalment_number`, `fee_code`, `opening/closing_principal_balance`, `policy_version`, `contract_snapshot_json`. **[Gap]** Baseline balances are static contractual expectations, not dynamically replayed against actual irregular payments. |
| **Phase 4 Service Stubs** | Skeleton classes exist in `services/matching/`, `services/reconciliation/`, `services/discrepancy/`, and `services/audit/` raising `NotImplementedPhaseError`. | **[Requires new implementation]** Full domain logic, repositories, ORM tables, Pydantic v2 schemas, and FastAPI routes. |

---

## 2. End-to-End Reconciliation Workflow

`ReconciliationService` orchestrates a deterministic, reproducible pipeline with zero ML/LLM components:

```text
1. Input Binding & Snapshot Validation
   ├── Load LoanContractRecord + CalculationPolicyRecord
   ├── Load target ShadowLedgerRunRecord (latest or specified run_id)
   └── Load PostedTransactionRecords for contract_id (optionally filtered by as_of_date / batch_id)
        │
        ▼
2. Pre-Matching Normalization (Reversal Pairing)
   └── Link REVERSAL transactions to prior credit transactions (PAYMENT / FEE_CHARGE)
       so reversed cash flows do not falsely settle scheduled EMIs.
        │
        ▼
3. Deterministic Matching (TransactionMatchingService)
   ├── Apply explicit disbursement & processing-fee scope rules
   ├── Match PAYMENTs to SCHEDULED_EMI obligations (exact -> tolerance -> late/partial/multi-row)
   ├── Match FEE_CHARGE / LATE_FEE against CONTRACTUAL_FEE & contract_fees
   └── Match INTEREST_CHARGE / REFUND / PRINCIPAL_ADJUSTMENT or leave UNMATCHED_POSTED
        │
        ▼
4. Dynamic Running-Balance Reconstruction
   └── Replay chronological events (contractual schedule accruals + actual posted cash flows)
       using PaymentAllocationOrder & CalculationPolicy tolerances.
        │
        ▼
5. Exception Classification (DiscrepancyClassificationService)
   └── Classify mismatches into structured, evidence-backed ReconciliationExceptions
       (requiring human/audit investigation — never auto-labelled as fraud).
        │
        ▼
6. Immutable Persistence & Audit Trail (AuditReportService)
   └── Atomically commit ReconciliationRun, TransactionMatches, BalanceTimeline,
       ReconciliationExceptions, and AuditLogs without altering prior runs.
```

---

## 3. Transaction Matching Algorithm

### 3.1 Policy-Driven Matching Parameters (No Arbitrary Thresholds)
All tolerances come directly from the contract's persisted `CalculationPolicyRecord`:
- **`amount_tolerance`** (default `Decimal("0.01")`): Maximum minor rounding difference considered exact/within tolerance.
- **`date_tolerance_days`** (default `0`): Value-date/clearing-lag window before flagging timing variance.
- **`grace_period_days`** (default `0`): Days past `due_date` before a payment is classified as `LATE_PAYMENT`.
- **Effective transaction date:** `posted_tx.value_date or posted_tx.transaction_date` (recorded transparently on every `TransactionMatch`).

### 3.2 Deterministic Confidence Tiers (Mutually Exclusive Rules)

Let `effective_date = posted_tx.value_date or posted_tx.transaction_date`, `difference_days = (effective_date - expected_event.event_date).days`, `difference_amount = posted_tx.amount - expected_event.expected_amount`, `abs_amt_diff = abs(difference_amount)`, and `abs_day_diff = abs(difference_days)`. Tiers are evaluated strictly top-to-bottom so every match falls into exactly one tier:

| Confidence Tier | Exact Deterministic Predicate | Allowed Match Statuses | Numerical Example (`EMI = 16,133.59`, `tol = 0.01`, `date_tol = 0`, `grace = 3`) |
|---|---|---|---|
| **`EXACT`** | Unique `1:1` expected-to-posted pairing **AND** `expected_event.event_type` aligns directly with `posted_tx.transaction_type` **AND** `difference_days == 0` **AND** `abs_amt_diff == Decimal("0.00")` **AND** no competing open tie. | `EXACT` | `PAYMENT 16,133.59` on `2026-02-01` vs. Inst 1 (`2026-02-01`, `16,133.59`). |
| **`HIGH`** | Unique `1:1` deterministic pairing, **not** `EXACT`, **AND** (`abs_day_diff <= date_tolerance_days` **OR** `0 < difference_days <= grace_period_days`) **AND** `abs_amt_diff <= amount_tolerance`. | `WITHIN_TOLERANCE` | `PAYMENT 16,133.58` on `2026-02-03` vs. Inst 1 (`diff_days = 2 <= grace 3`, `diff_amt = -0.01 <= 0.01`). |
| **`MEDIUM`** | Unambiguous deterministic chronological or reference-backed pairing outside `EXACT`/`HIGH` windows: **(a)** `1:1` `LATE` (`difference_days > grace_period_days`, `abs_amt_diff <= amount_tolerance`); **(b)** `1:1` `PARTIAL` (`0 < posted_amount < remaining_due - amount_tolerance`); **(c)** `N:1` `AGGREGATE` (multiple payments summed to settle 1 EMI within `amount_tolerance`); **(d)** `1:N` `MULTI_INSTALMENT` / `EXCESS` under explicit `excess_payment_handling`; **(e)** `REVERSAL` linked via `external_reference + amount` or unique unreversed exact-amount candidate; **(f)** `REFUND` matched to `unapplied_credit` or referenced overpayment. | `LATE`, `PARTIAL`, `AGGREGATE`, `EXCESS`, `MULTI_INSTALMENT`, `REVERSED`, `MATCHED_REFUND`, `MATCHED_FEE`, `INTEREST_CONFIRMED` | `PAYMENT 10,000.00` on `2026-02-01` (`PARTIAL` on Inst 1), or `PAYMENT 16,133.59` on `2026-02-15` (`LATE`, `14 > 3`). |
| **`LOW`** | Deterministic link exists **only** with structural ambiguity requiring human audit verification: **(a)** `REVERSAL` with blank/non-matching `external_reference` and `> 1` prior identical-amount unreversed candidates; **(b)** `REFUND` matched heuristically by amount without `external_reference` when multiple overpayment sources exist; **(c)** `PRINCIPAL_ADJUSTMENT` without explicit debit/credit direction; **(d)** `DUPLICATE_PAYMENT` candidate matching an already-settled EMI (`remaining_due <= amount_tolerance`). | `AMBIGUOUS_REVERSAL`, `AMBIGUOUS_REFUND`, `AMBIGUOUS_PRINCIPAL_ADJUSTMENT`, `DUPLICATE_SUSPECTED` | `REVERSAL 16,133.59` on `2026-03-05` with blank `external_reference` when both Feb 1 and Mar 1 `16,133.59` payments are unreversed. |
| **`NONE`** | Zero valid pairing found (or excluded from statement scope by explicit policy). | `UNMATCHED_EXPECTED`, `UNMATCHED_POSTED`, `EXCLUDED_BY_SCOPE` | Omitted EMI past grace (`MISSING_PAYMENT`), `ORPHAN_REVERSAL`, `UNEXPECTED_CHARGE`, `UNMATCHED_REFUND`. |

### 3.3 Reliable Reversal Linking & Ambiguous Reversal Handling

`REVERSAL` transactions (`amount > Decimal("0")`) are paired **before** EMI settlement so reversed credits never falsely mark instalments as paid:

1. **Eligible Candidate Pool:** All posted `PAYMENT` (or `FEE_CHARGE` / `LATE_FEE`) rows on the same `contract_id` where `candidate.effective_date <= reversal.effective_date`, `candidate.amount == reversal.amount` (exact `Decimal` equality), and `candidate` has not already been linked to an earlier `REVERSAL`.
2. **Pass 1 — Reference + Amount (`MEDIUM`, Deterministic):** If `reversal.external_reference` is non-blank, filter candidates where `candidate.external_reference == reversal.external_reference`.
   - If `count == 1`: link deterministically (`REVERSED`), reverse the exact bucket allocations (`allocated_fees`, `allocated_interest`, `allocated_principal`) of that candidate, and restore `remaining_due` on the associated EMI/fee.
   - If `count > 1` (rare non-unique reference): escalate to Ambiguous Reversal handling below.
3. **Pass 2 — Unique Unreversed Exact-Amount Candidate (`MEDIUM`, Deterministic):** If Pass 1 yields `0` candidates (e.g., bank generated a separate reversal UTR), filter the eligible pool by `candidate.amount == reversal.amount`.
   - If `count == 1`: link deterministically (`REVERSED`) and back out the candidate's allocations.
   - If `count == 0`: classify as `UNMATCHED_POSTED` (`confidence = NONE`) and emit `ORPHAN_REVERSAL` (`HIGH` severity).
   - If `count > 1`: **Ambiguous Reversal** (`confidence = LOW`).
4. **Ambiguous Reversal Policy (`ambiguous_reversal_policy` — Explicit Run Setting):**
   - **`FLAG_AMBIGUOUS_FOR_REVIEW` (Recommended Default):** Do **not** guess which prior payment bounced. Emit `AMBIGUOUS_REVERSAL` (`HIGH` severity) listing all candidate `transaction_id`s in `evidence_json`, leave prior `PAYMENT` allocations provisionally intact, and record the unlinked reversal in an `unreconciled_reversal_debit` balance bucket so closing balance reconciliation explicitly reflects the unresolved debit.
   - **`MATCH_MOST_RECENT_LIFO`:** Link to the candidate with the latest `(effective_date, source_row_number)` (`confidence = LOW`), reverse that payment's allocations, and emit an `AMBIGUOUS_REVERSAL_LIFO_APPLIED` (`MEDIUM` severity) review notice.

**Worked Example (Reversal Linking & Ambiguity):**
- `TXN-01`: `2026-02-01`, `PAYMENT`, `16,133.59`, `UTR-101` (settles Inst 1).
- `TXN-02`: `2026-03-01`, `PAYMENT`, `16,133.59`, `UTR-102` (settles Inst 2).
- **Case A (Clear Reference):** `TXN-03` arrives on `2026-03-04`: `REVERSAL`, `16,133.59`, `external_reference = "UTR-102"`. Pass 1 uniquely matches `TXN-02` (`REVERSED`, `MEDIUM`). Inst 2 returns to `remaining_due = 16,133.59` (`MISSING_PAYMENT` if past grace).
- **Case B (Ambiguous Reference):** `TXN-03` arrives on `2026-03-04`: `REVERSAL`, `16,133.59`, `external_reference = "REV-999"`. Pass 1 finds 0; Pass 2 finds 2 candidates (`TXN-01`, `TXN-02`). Under `FLAG_AMBIGUOUS_FOR_REVIEW`, Phase 4 emits `AMBIGUOUS_REVERSAL` (`confidence = LOW`, candidates `[TXN-01, TXN-02]`) and isolates `16,133.59` in `unreconciled_reversal_debit`.

### 3.4 Scenario Matching Matrix

| Scenario | Matching Rule & Outcome | Status & Classification Tag |
|---|---|---|
| **Expected EMI vs. Actual `PAYMENT`** | Match chronologically against earliest unpaid `SCHEDULED_EMI` within `[due_date - date_tolerance_days, due_date + grace_period_days]` where `abs(amount - expected_amount) <= amount_tolerance`. | `EXACT` / `WITHIN_TOLERANCE` **[Requires new implementation]** |
| **Partial Payment vs. Expected EMI** | If `0 < payment_amount < remaining_due - amount_tolerance`, apply payment to the oldest open `SCHEDULED_EMI` (`PARTIAL`), leave `remaining_due > 0`, and emit `PARTIAL_PAYMENT` exception. | `PARTIAL` + `PARTIAL_PAYMENT` **[Requires new implementation]** |
| **Multiple Payments vs. One EMI** | Subsequent `PAYMENT` rows continue reducing `remaining_due` of the same open `SCHEDULED_EMI` (`N:1` match rows with `AGGREGATE` status once cumulative amount settles the instalment within `amount_tolerance`). | `PARTIAL` -> `AGGREGATE` **[Requires new implementation]** |
| **One Payment Covering Multiple Instalments** | Separated strictly by due-date status: **(a)** Overdue/currently due instalments (`due_date <= effective_date`) settle FIFO (`ALLOCATE_DUE_INSTALMENTS`); **(b)** Surplus above `due_date <= effective_date` **never** auto-settles future unaccrued instalments by default. Controlled by explicit `excess_payment_handling` (`HOLD_UNALLOCATED` default, `PRINCIPAL_CURTAILMENT`, or `ADVANCE_INSTALMENT_RESERVE`). | `EXCESS`, `MULTI_INSTALMENT`, or `UNALLOCATED_ADVANCE_CREDIT` **[Requires modification + new implementation]** |
| **Late Payment** | `effective_date > due_date + grace_period_days`. Paired to earliest unpaid `SCHEDULED_EMI` (`LATE`), `difference_days = (effective_date - due_date).days`, emitting `LATE_PAYMENT` exception. | `LATE` + `LATE_PAYMENT` **[Requires new implementation]** |
| **Missing Payment** | After all payments are processed, any `SCHEDULED_EMI` with `due_date + grace_period_days < as_of_date` and `remaining_due > amount_tolerance` becomes `UNMATCHED_EXPECTED` (or `SHORTFALL` if partially paid) and emits `MISSING_PAYMENT`. Instalments with `due_date > as_of_date` are `NOT_YET_DUE`. | `UNMATCHED_EXPECTED` + `MISSING_PAYMENT` **[Requires new implementation]** |
| **Duplicate Payment** | Phase 2 rejects identical source rows; Phase 4 catches **distinctly referenced** duplicate postings (e.g., two `PAYMENT` rows with different `external_reference`s or dates within `date_tolerance_days` / billing window matching an already-settled EMI where no arrears remain). | `UNMATCHED_POSTED` (or `DUPLICATE_SUSPECTED`) + `DUPLICATE_PAYMENT` **[Requires new implementation]** |
| **Unexpected Lender Charges** | `FEE_CHARGE` / `LATE_FEE` rows are checked against (a) `CONTRACTUAL_FEE` (`PROCESSING_FEE`) on `ShadowLedger`, and (b) authorized contingent fees in `contract.applicable_fees` (`LATE_PAYMENT_FEE`, `BOUNCE_FEE` only when a triggering late/reversal event occurred). Unauthorized or mispriced charges emit `UNEXPECTED_CHARGE`. | `MATCHED_FEE` or `UNEXPECTED_CHARGE` **[Requires new implementation]** |
| **Reversed Transactions (`REVERSAL`)** | Paired prior to EMI matching per Section 3.3 (`external_reference + amount`, then unique unreversed exact-amount candidate). Multiple candidates follow `ambiguous_reversal_policy` (`AMBIGUOUS_REVERSAL`); 0 candidates emit `ORPHAN_REVERSAL`. | `REVERSED`, `AMBIGUOUS_REVERSAL`, or `ORPHAN_REVERSAL` **[Requires modification + new implementation]** |
| **Refunds (`REFUND`)** | Handled across three distinct cases per Section 4.D.2: (1) against `unapplied_credit`, (2) against an allocated overpayment/duplicate `PAYMENT`, or (3) unidentified original transaction (`UNMATCHED_REFUND`). | `MATCHED_REFUND` or `UNMATCHED_REFUND` **[Requires new implementation]** |
| **Principal Adjustments (`PRINCIPAL_ADJUSTMENT`)** | Matched against explicit contract adjustments if present; otherwise flagged as `UNMATCHED_POSTED` + `AMBIGUOUS_PRINCIPAL_ADJUSTMENT` because direction (debit vs. credit) is absent in current schema. | **[Cannot be supported without additional transaction information]** |
| **Interest Charges (`INTEREST_CHARGE`)** | Compare periodic `INTEREST_CHARGE` against `SCHEDULED_EMI.interest_component` for that month. Within `amount_tolerance` -> `INTEREST_CONFIRMED` (informational, non-cash-duplicate); outside tolerance -> `INTEREST_CALCULATION_DIFFERENCE`. | `INTEREST_CONFIRMED` or `INTEREST_CALCULATION_DIFFERENCE` **[Requires new implementation]** |

---

## 4. Transaction Accounting & Payment Allocation Rules

### A. Disbursement (`DISBURSEMENT`)
- **Finding:** Phase 2 `TransactionType` does not include `DISBURSEMENT`, and repayment-only lender CSVs typically omit the initial disbursement row.
- **Rule (Explicit `disbursement_reconciliation_mode` on `ReconciliationRun`):**
  1. `ASSUMED_DISBURSED_ON_CONTRACT_DATE` (**recommended default**): `ShadowEventType.DISBURSEMENT` initializes the reconstructed `principal_outstanding = contract.principal_amount` on `disbursement_date` and is marked `INFO_INITIAL_BALANCE` without requiring a posted transaction row—**preventing false `MISSING_PAYMENT` exceptions**.
  2. `VERIFY_DISBURSEMENT_POSTING`: Requires matching a posted `OTHER` or `PRINCIPAL_ADJUSTMENT` (or future `TransactionType.DISBURSEMENT` if Phase 2 enum is extended) on `disbursement_date ± date_tolerance_days`; missing/amount delta emits `DISBURSEMENT_MISMATCH`.

### B. Processing Fees (`PROCESSING_FEE`)
- **Finding:** Phase 3 treats `PROCESSING_FEE` as an uncapitalized, separately billed obligation, whereas lenders vary widely.
- **Rule (Explicit `processing_fee_treatment` setting on `ReconciliationRun` — never silently assumed):**
  1. `BILLED_SEPARATELY`: Expects a posted `FEE_CHARGE` matching `PROCESSING_FEE.amount` within `amount_tolerance`. Missing row emits `MISSING_CONTRACTUAL_FEE` (low/medium review).
  2. `DEDUCTED_FROM_DISBURSEMENT`: Expects net disbursement `principal_amount - sum(processing_fees)` when disbursement verification is enabled; does **not** expect a separate `FEE_CHARGE` row in `posted_transactions`.
  3. `NOT_IN_STATEMENT_SCOPE`: Marks `CONTRACTUAL_FEE` (`PROCESSING_FEE`) as `EXCLUDED_BY_STATEMENT_SCOPE` so repayment-only statements do not generate false fee exceptions.

### C. Payment Allocation (`PaymentAllocationOrder`), Advance-Payment Safeguards & Worked Examples

When a `PAYMENT` of amount $A$ is applied on `effective_date`, Phase 4 allocates $A$ deterministically across open **currently due or overdue** liability buckets (`fee_due`, accrued `interest_due`, `principal_due` where `due_date <= effective_date`) in the contract's persisted `PaymentAllocationOrder`:
- `FEES_INTEREST_PRINCIPAL`: `fee_due` -> `interest_due` -> `principal_due` -> excess handling
- `INTEREST_FEES_PRINCIPAL`: `interest_due` -> `fee_due` -> `principal_due` -> excess handling
- `INTEREST_PRINCIPAL_FEES`: `interest_due` -> `principal_due` -> `fee_due` -> excess handling
- `PRINCIPAL_FIRST`: `principal_due` -> `interest_due` -> `fee_due` -> excess handling

#### Advance-Payment & Future Instalment Accounting Rules (Explicit Safeguard)
1. **Contractual Permission Status (`LoanContract`):** The current Phase 1 `LoanContract` schema does **not** carry an advance-instalment or prepayment-permission field (`applicable_fees` may define `PREPAYMENT_FEE`, which is contingent, not an allocation rule). LedgerTwin therefore **never assumes** the contract authorizes automatic settlement of future instalments (`due_date > effective_date`).
2. **Future Interest Before Accrual Date:** Under `EQUAL_MONTHLY`, interest for instalment $k$ accrues **only** on `due_date_k`. Unaccrued future interest (`due_date > effective_date`) is **never recognized as earned** when cash arrives early.
3. **Advance EMI vs. Principal Prepayment Distinction:** Neither `LoanContract` nor `PostedTransaction` (`TransactionType.PAYMENT`) currently distinguishes an advance EMI reserve from a principal curtailment. The system **cannot** infer that distinction from the transaction row alone; it must be supplied explicitly via `excess_payment_handling` on `ReconciliationRun` (or a future contract field).
4. **Mandatory Default When Unspecified (`HOLD_UNALLOCATED`):** If advance-payment treatment is not specified by the contract or run policy, Phase 4 settles **only** obligations with `due_date <= effective_date`, places the surplus in `unapplied_credit`, does **not** settle future instalments or reduce principal beyond due instalments, and emits an explicit `EXCESS_PAYMENT` (`UNALLOCATED_ADVANCE_CREDIT` review state) exception.
5. **Explicit `excess_payment_handling` Modes:**
   - **`HOLD_UNALLOCATED` (Mandatory Default When Unspecified):** Settle obligations with `due_date <= effective_date`; hold remaining cash in `unapplied_credit` and emit `EXCESS_PAYMENT` (`UNALLOCATED_ADVANCE_CREDIT`) for audit review.
   - **`PRINCIPAL_CURTAILMENT` (Explicit Opt-In Only):** Clear `fee_due` and accrued `interest_due` (`<= effective_date`), then apply **all** surplus directly to reduce `principal_outstanding`. No future interest is recognized early; subsequent `EQUAL_MONTHLY` interest accrues on the lower principal.
   - **`ADVANCE_INSTALMENT_RESERVE` (Explicit Opt-In Only):** Settle obligations with `due_date <= effective_date`, then hold surplus in a dedicated **`advance_instalment_reserve`** liability/prepaid bucket (zero premature interest recognition on `effective_date`). On each subsequent future `due_date_k`, monthly interest accrues normally first, and reserved cash is drawn down at `due_date_k` to settle `Inst k` at its scheduled EMI.

#### Worked Example 1 — One Payment Covering Multiple Due/Overdue Instalments (No Future Instalments)
Contract: `SYNTH-FIXED-INR-500K-36M` (`P = 500,000.00`, `10%` p.a., `EQUAL_MONTHLY`, `EMI = 16,133.59`, `FEES_INTEREST_PRINCIPAL`).
- `2026-02-01` (Inst 1 due): Borrower misses payment (`principal_outstanding = 500,000.00`, `interest_due = 4,166.67`, `Inst 1 remaining = 16,133.59`).
- `2026-03-01` (Inst 2 due): Monthly interest accrues on actual `500,000.00` = `4,166.67` (vs. static `4,066.94`, `+99.73` delta). Both `Inst 1` and `Inst 2` have `due_date <= 2026-03-01` (neither is a future instalment).
- `2026-03-01`: Borrower makes **one lump-sum `PAYMENT` of `32,267.18`** (`= 2 * 16,133.59`):
  1. **Match 1 (`TXN -> Inst 1`, `LATE`, `MEDIUM`, `difference_days = 28`):** Allocates `16,133.59` -> settles `Inst 1` (`4,166.67` interest + `11,966.92` principal; emits `LATE_PAYMENT` exception for Inst 1).
  2. **Match 2 (`TXN -> Inst 2`, `MULTI_INSTALMENT`, `MEDIUM`, `difference_days = 0`):** Allocates remaining `16,133.59` -> pays `4,166.67` accrued Inst 2 interest + `11,966.92` principal.
  3. **Post-payment state:** `principal_outstanding = 500,000.00 - 11,966.92 - 11,966.92 = 476,066.16` (vs. static `475,966.43`, leaving a `+99.73` balance variance directly explained by the 1-month delay in Inst 1 principal reduction).

#### Worked Example 2 — Single Excess Payment (`35,000.00` on `2026-02-01`, When Inst 2 & Inst 3 Are Future Due Dates)
On `2026-02-01`, only Inst 1 (`due_date = 2026-02-01`, `16,133.59` = `4,166.67` interest + `11,966.92` principal) is due; Inst 2 (`2026-03-01`) and Inst 3 (`2026-04-01`) are **future instalments** with **unaccrued interest**.
- **Mode A — `HOLD_UNALLOCATED` (Mandatory Default When Advance Treatment Is Unspecified):**
  - Inst 1 (`4,166.67` accrued interest + `11,966.92` principal = `16,133.59`) is settled (`principal_outstanding = 488,033.08`, `interest_due = 0.00`).
  - Surplus `18,866.41` is **not** applied to future Inst 2 or Inst 3 on `2026-02-01`; it is held in `unapplied_credit = 18,866.41` with an `EXCESS_PAYMENT` (`UNALLOCATED_ADVANCE_CREDIT`) review state. Zero future interest is recognized early.
- **Mode B — `PRINCIPAL_CURTAILMENT` (Explicit Prepayment Opt-In):**
  - Pays `4,166.67` accrued Inst 1 interest, then applies all remaining `30,833.33` directly to `principal_outstanding` -> `500,000.00 - 30,833.33 = 469,166.67`.
  - Zero future interest is recognized on `2026-02-01`. On `2026-03-01`, monthly interest accrues dynamically on `469,166.67` (`= 3,909.72`, saving `157.22` vs. static `4,066.94`).
- **Mode C — `ADVANCE_INSTALMENT_RESERVE` (Explicit Advance-EMI Opt-In Only):**
  - On `2026-02-01`: `16,133.59` settles due Inst 1 (`principal_outstanding = 488,033.08`); remaining `18,866.41` is placed in `advance_instalment_reserve = 18,866.41` (NOT recognized as earned future interest on `2026-02-01`).
  - On `2026-03-01` (Inst 2 due date): Inst 2 accrues `4,066.94` interest (`488,033.08 * 0.10 / 12`), then `16,133.59` is drawn from `advance_instalment_reserve` to settle Inst 2 (`4,066.94` int + `12,066.65` prin -> `principal_outstanding = 475,966.43`, `advance_instalment_reserve = 2,732.82`).
  - On `2026-04-01` (Inst 3 due date): Inst 3 accrues `3,966.39` interest (`475,966.43 * 0.10 / 12`), and remaining `2,732.82` is drawn from `advance_instalment_reserve` toward Inst 3 (`PARTIAL` settlement, leaving `13,400.77` due on Inst 3).

### D. Reversals (`REVERSAL`) and Refunds (`REFUND`)

#### 1. `REVERSAL` Accounting Direction & Balance Impact
- **Direction:** Balance-increasing **debit** (cancels a prior credit posting).
- **Linked `REVERSAL`:** Restores the exact `allocated_fees`, `allocated_interest`, and `allocated_principal` from its matched `TransactionMatchRecord` back into `fee_due`, `interest_due`, and `principal_outstanding`, and re-opens `remaining_due` on the affected `SCHEDULED_EMI`(s).
- **Ambiguous / Orphan `REVERSAL`:** Under `FLAG_AMBIGUOUS_FOR_REVIEW`, increases `unreconciled_reversal_debit` by `reversal.amount` and emits `AMBIGUOUS_REVERSAL` or `ORPHAN_REVERSAL` without corrupting prior EMI allocations.

#### 2. Separate `REFUND` Handling (Three Distinct Cases)
`REFUND` (`amount > Decimal("0")`) is cash paid **back to the borrower**. Phase 4 handles three distinct cases explicitly:

| Case | Condition | Accounting & Matching Action | Worked Example |
|---|---|---|---|
| **Case 1: Refund of `unapplied_credit` (Excess Pool)** | `unapplied_credit >= refund.amount` (and/or `external_reference` matches excess payment). | Pair `REFUND` against `unapplied_credit` (`MATCHED_REFUND`, `MEDIUM`/`HIGH`). Reduce `unapplied_credit -= refund.amount`. Principal, interest, and fee buckets remain **unchanged**. | Inst 1 (`16,133.59`) paid with `20,000.00` under `HOLD_UNALLOCATED` -> `unapplied_credit = 3,866.41`. Bank posts `REFUND 3,866.41` -> `unapplied_credit` drops to `0.00`; `principal_outstanding` stays `488,033.08`. |
| **Case 2: Refund of Allocated Payment / Overpayment** | `unapplied_credit < refund.amount`, **AND** `refund.external_reference` (or unique unrefunded duplicate/overpayment match) identifies a prior allocated `PAYMENT` whose surplus/duplicate portion `>= refund.amount`. | Link `REFUND` to that `PAYMENT` (`MATCHED_REFUND`, `MEDIUM`/`LOW` if heuristic). Reverse up to `refund.amount` from that payment's allocated buckets (or duplicate-payment pool), restoring `principal_outstanding` / `interest_due` / `fee_due` by the refunded principal/interest/fee share. | Borrower pays `20,000.00` under `PRINCIPAL_CURTAILMENT` (`4,166.67` int + `15,833.33` prin, `principal_outstanding = 484,166.67`). Bank later posts `REFUND 3,866.41` referencing the original UTR -> reverses `3,866.41` principal curtailment, restoring `principal_outstanding = 488,033.08`. |
| **Case 3: Unidentified Original Transaction / Over-Refund** | `unapplied_credit == 0` and no identifiable excess/duplicate `PAYMENT` exists (or `refund.amount > available_refundable_credit`). | Do **not** invent negative principal or silently write off cash. Emit `UNMATCHED_REFUND` (`confidence = NONE` or `LOW` if partially covered, `MEDIUM`/`HIGH` severity) and record any excess portion in `unreconciled_refund_debit` for audit review (`OUTSTANDING_BALANCE_MISMATCH`). | `unapplied_credit = 0.00`, all payments were exact `16,133.59`, and a standalone `REFUND 2,500.00` appears -> `UNMATCHED_REFUND` (`unreconciled_refund_debit = 2,500.00`). |

### E. Principal Adjustments (`PRINCIPAL_ADJUSTMENT`)
- **Critical Schema Finding:** Phase 2 `PostedTransaction` requires `amount > Decimal("0")` and stores **no** `debit_credit` / `adjustment_direction` field.
- **Rule:** Without an explicit direction indicator, Phase 4 **cannot** guess whether a `PRINCIPAL_ADJUSTMENT` is a principal write-off/waiver (`CREDIT`, reducing principal) or a principal capitalization/correction (`DEBIT`, increasing principal).
  - **[Cannot be supported without additional transaction information]** for automatic balance mutation unless either:
    1. An explicit optional `adjustment_direction` (`DEBIT` / `CREDIT`) is added to Phase 2 CSV/ORM schema, **or**
    2. `ReconciliationRun` receives an explicit `principal_adjustment_mode = "FLAG_FOR_REVIEW"` (default: halts automatic balance mutation on that row and emits `AMBIGUOUS_PRINCIPAL_ADJUSTMENT`).

---

## 5. Dynamic Balance Reconstruction Methodology (Strictly `EQUAL_MONTHLY`)

Rather than comparing only static Phase 3 closing balances, Phase 4 replays a chronological ledger simulation from `disbursement_date` through `as_of_date` **strictly under `DayCountConvention.EQUAL_MONTHLY` (`annual_interest_rate / 12`)**:

1. **Initialize State (`disbursement_date`):**
   - `principal_outstanding = contract.principal_amount`
   - `interest_due = Decimal("0.00")`, `fee_due = processing_fees if BILLED_SEPARATELY else Decimal("0.00")`, `unapplied_credit = Decimal("0.00")`
2. **Sort Timeline Events Chronologically:**
   - Merge Shadow Ledger scheduled monthly due dates (`SCHEDULED_EMI.event_date`) and actual posted transactions (`effective_date`), ordering same-day scheduled accruals before payments (explicit `same_day_order = ACCRUAL_BEFORE_PAYMENT`).
3. **Interest Reconstruction Rules for Late & Partial Payments (No Unsupported Daily Accrual):**
   - **Rule 3.1 — Monthly Scheduled Accrual Only:** On each scheduled monthly due date `due_date_k`, monthly interest accrues on the **actual reconstructed `principal_outstanding`** immediately prior to `due_date_k`:
     `dynamic_interest_k = quantize_money(principal_outstanding * (annual_interest_rate / Decimal("12")))`
   - **Rule 3.2 — Partial Payment Interest Impact:** Because a partial payment reduces `principal_outstanding` by less than the contractual `principal_component`, `principal_outstanding` stays higher going into month `k + 1`, causing `dynamic_interest_{k+1} > shadow_interest_{k+1}` cleanly under `EQUAL_MONTHLY`.
   - **Rule 3.3 — Late Payment Interest Impact (Two Sub-Cases):**
     - *Sub-case A (Late within same billing period, `due_date_k < effective_date < due_date_{k+1}`):* Under `EQUAL_MONTHLY`, month `k`'s interest accrued on `due_date_k`. Once paid before `due_date_{k+1}`, `principal_outstanding` matches the schedule before `due_date_{k+1}` accrues, so `dynamic_interest_{k+1}` equals static `shadow_interest_{k+1}`—zero daily penal interest is fabricated. Lateness is captured by `LATE_PAYMENT` (`difference_days`) and contractual `LATE_PAYMENT_FEE` validation.
     - *Sub-case B (Late payment crosses `due_date_{k+1}`, `effective_date > due_date_{k+1}`):* On `due_date_{k+1}`, `principal_outstanding` has **not** yet been reduced, so `dynamic_interest_{k+1}` accrues on the unreduced balance (`dynamic_interest_{k+1} > shadow_interest_{k+1}`), explaining higher interest purely via `EQUAL_MONTHLY` without daily approximations.
   - **Rule 3.4 — Lender Daily Interest Charges:** If a lender statement posts an `INTEREST_CHARGE` derived from daily/broken-period (`ACT_365` / `ACT_360`) late interest, Phase 4 compares it against `dynamic_interest_k`, records `INTEREST_CALCULATION_DIFFERENCE`, and notes explicitly that daily accrual conventions are not implemented in Phase 4 (`EQUAL_MONTHLY` only).

   **Worked Numerical Examples (`SYNTH-FIXED-INR-500K-36M`, `r = 0.10 / 12`, `EMI = 16,133.59`, `Inst 1 static interest = 4,166.67`, `Inst 2 static interest = 4,066.94`):**
   - **Partial Payment (`10,000.00` on `2026-02-01`):**
     - `FEES_INTEREST_PRINCIPAL` pays `4,166.67` interest + `5,833.33` principal -> `principal_outstanding = 494,166.67` (vs. static `488,033.08`).
     - On `2026-03-01`, `dynamic_interest_2 = quantize(494,166.67 * 0.10 / 12) = 4,118.06` (`+51.12` above static `4,066.94`), explained deterministically without daily interest math.
   - **Late Payment Within Same Month (`16,133.59` paid `2026-02-15`):**
     - `2026-02-01`: `interest_due = 4,166.67`; `2026-02-15`: payment clears `4,166.67` int + `11,966.92` prin -> `principal_outstanding = 488,033.08`.
     - `2026-03-01`: `dynamic_interest_2 = quantize(488,033.08 * 0.10 / 12) = 4,066.94` (`0.00` interest delta); `LATE_PAYMENT` exception records `difference_days = 14`.
   - **Late Payment Crossing Next Due Date (`16,133.59` paid `2026-03-05`):**
     - `2026-03-01`: `principal_outstanding` is still `500,000.00` -> `dynamic_interest_2 = quantize(500,000.00 * 0.10 / 12) = 4,166.67` (`+99.73` above static `4,066.94`, cumulative `interest_due = 8,333.34`).
     - `2026-03-05`: `16,133.59` pays `8,333.34` interest + `7,800.25` principal -> `principal_outstanding = 492,199.75`.
4. **On Each Posted Transaction (`effective_date`):**
   - `PAYMENT`: Allocate across `fee_due`, `interest_due`, `principal_outstanding` per `PaymentAllocationOrder` and `excess_payment_handling`.
   - `REVERSAL`: Restore linked payment's allocations (or track in `unreconciled_reversal_debit` if ambiguous/orphan).
   - `FEE_CHARGE` / `LATE_FEE`: Increase `fee_due` (if authorized) or flag `UNEXPECTED_CHARGE`.
   - `REFUND`: Reduce `unapplied_credit` (or matched overpayment allocation); flag any excess/unidentified refund as `UNMATCHED_REFUND`.
   - `INTEREST_CHARGE`: Compare against accrued `interest_due` (informational check; do **not** double-charge on top of `EQUAL_MONTHLY` accruals).
5. **Scope & Convention Safeguard:**
   - **Already supported:** `EQUAL_MONTHLY` (`annual_rate / 12`), `quantize_money()`, `PaymentAllocationOrder`.
   - **Requires new implementation:** Stateful timeline simulator and `BalanceTimelinePoint` snapshot model.
   - **Explicitly NOT approximated:** Daily broken-period or daily late-interest accruals under `ACT_365` / `ACT_360` / `THIRTY_360` remain rejected until a dedicated daily-accrual phase is implemented.

---

## 6. Proposed Database Schema (SQLAlchemy 2.x + `PrecisionDecimal`)

Reuses `loan_contracts`, `calculation_policies`, `shadow_ledger_runs`, `shadow_ledger_events`, `posted_transactions`, and `ingestion_batches` via Foreign Keys without duplicating source data.

### 6.1 `reconciliation_runs` (`ReconciliationRunRecord`)
- `id` (PK), `run_id` (`String(64)`, unique, indexed)
- `loan_contract_id` (FK -> `loan_contracts.id`, `CASCADE`), `contract_id` (`String(64)`, indexed)
- `shadow_ledger_run_id` (FK -> `shadow_ledger_runs.id`, `CASCADE`)
- `calculation_policy_id` (FK -> `calculation_policies.id`, `RESTRICT`), `policy_version` (`String(32)`)
- `ingestion_batch_id` (`String(64)`, nullable — set when scoped to a single batch)
- `as_of_date` (`Date`), `disbursement_mode` (`String(40)`), `processing_fee_treatment` (`String(40)`), `excess_payment_handling` (`String(40)`), `ambiguous_reversal_policy` (`String(40)`)
- `status` (`String(32)`: `RECONCILED_CLEAN`, `RECONCILED_WITH_EXCEPTIONS`, `FAILED`)
- `total_expected_events`, `total_posted_transactions`, `matched_count`, `unmatched_expected_count`, `unmatched_posted_count`, `exception_count` (`Integer`)
- `expected_closing_balance`, `reconstructed_closing_balance`, `balance_difference` (`PrecisionDecimal(18, 6)`)
- `policy_snapshot_json` (`Text` — captures tolerances + run flags for historical reproducibility)
- `is_latest` (`Boolean`), `started_at`, `completed_at` (`DateTime(timezone=True)`)

### 6.2 `transaction_matches` (`TransactionMatchRecord`)
- `id` (PK), `match_id` (`String(64)`, unique)
- `reconciliation_run_id` (FK -> `reconciliation_runs.id`, `CASCADE`, indexed)
- `shadow_event_id` (FK -> `shadow_ledger_events.id`, `CASCADE`, nullable)
- `posted_transaction_id` (FK -> `posted_transactions.id`, `CASCADE`, nullable)
- `match_status` (`String(32)`), `confidence_level` (`String(16)`)
- `matched_amount`, `difference_amount` (`PrecisionDecimal(18, 6)`)
- `difference_days` (`Integer`, nullable)
- `allocated_principal`, `allocated_interest`, `allocated_fees` (`PrecisionDecimal(18, 6)`)
- `notes` (`String(500)`)

### 6.3 `reconciliation_exceptions` (`ReconciliationExceptionRecord`)
- `id` (PK), `exception_id` (`String(64)`, unique)
- `reconciliation_run_id` (FK -> `reconciliation_runs.id`, `CASCADE`, indexed)
- `exception_type` (`String(48)`), `severity` (`String(16)`)
- `shadow_event_id` (FK -> `shadow_ledger_events.id`, `CASCADE`, nullable)
- `posted_transaction_id` (FK -> `posted_transactions.id`, `CASCADE`, nullable)
- `expected_amount`, `actual_amount`, `difference_amount` (`PrecisionDecimal(18, 6)`, nullable)
- `expected_date`, `actual_date` (`Date`, nullable), `difference_days` (`Integer`, nullable)
- `explanation` (`Text`), `evidence_json` (`Text` — source file, row number, schedule reference, policy version)

### 6.4 `reconciliation_balance_points` & `audit_logs`
- **`reconciliation_balance_points`**: `reconciliation_run_id` FK, `sequence_number`, `event_date`, `source_kind` (`SHADOW_ACCRUAL` | `POSTED_TX`), `expected_principal_balance`, `reconstructed_principal_balance`, `interest_due`, `fee_due`, `unapplied_credit`.
- **`audit_logs`**: `audit_id`, `reconciliation_run_id` FK, `stage`, `message`, `details_json`, `created_at` (immutable execution log).

---

## 7. Proposed API Endpoints (`/api/v1`)

| Method & Path | Purpose | Status Codes |
|---|---|---|
| `POST /api/v1/contracts/{contract_id}/reconcile` | Trigger a new immutable reconciliation run with explicit `as_of_date`, `shadow_ledger_run_id` (optional, defaults to latest), `ingestion_batch_id` (optional), `disbursement_mode`, `processing_fee_treatment`, `excess_payment_handling` | `201`, `404`, `422` |
| `GET /api/v1/contracts/{contract_id}/reconciliation` | Retrieve latest reconciliation run summary for `contract_id` | `200`, `404` |
| `GET /api/v1/contracts/{contract_id}/reconciliation/runs` | List all historical reconciliation runs for `contract_id` (newest-first) | `200`, `404` |
| `GET /api/v1/reconciliation/runs/{run_id}` | Retrieve full summary of a specific historical or latest run | `200`, `404` |
| `GET /api/v1/reconciliation/runs/{run_id}/matches` | List `TransactionMatch` records (filterable by `match_status`, `confidence_level`) | `200`, `404` |
| `GET /api/v1/reconciliation/runs/{run_id}/unmatched` | Return `UNMATCHED_EXPECTED` and `UNMATCHED_POSTED` items | `200`, `404` |
| `GET /api/v1/reconciliation/runs/{run_id}/exceptions` | Return `ReconciliationException` list (filterable by `exception_type`, `severity`) | `200`, `404` |
| `GET /api/v1/reconciliation/runs/{run_id}/balance-timeline` | Return dynamic reconstructed balance progression vs. Shadow Ledger | `200`, `404` |

---

## 8. Exception Classification Proposal

All exceptions are framed as **investigative audit findings** with quantitative `Decimal` deltas and provenance evidence—never fraud allegations:

| Exception Type | Deterministic Trigger Condition | Default Severity |
|---|---|---|
| `MISSING_PAYMENT` | `SCHEDULED_EMI` with `due_date + grace_period_days < as_of_date` has `remaining_due == expected_amount` | `HIGH` |
| `PARTIAL_PAYMENT` | Matched `PAYMENT` total `< expected_amount - amount_tolerance` (`remaining_due > amount_tolerance`) | `MEDIUM` |
| `EXCESS_PAYMENT` | `PAYMENT` surplus `> amount_tolerance` beyond due obligations (`due_date <= effective_date`) held in `unapplied_credit` (`UNALLOCATED_ADVANCE_CREDIT` review state when advance treatment is unspecified) | `LOW` |
| `LATE_PAYMENT` | Matched `PAYMENT` has `effective_date > due_date + grace_period_days` | `MEDIUM` |
| `INCORRECT_AMOUNT_OR_DATE` | 1-to-1 matched item with timing outside `date_tolerance_days` (within grace) or amount delta `> amount_tolerance` not explained by partial/excess rules | `LOW` / `MEDIUM` |
| `DUPLICATE_PAYMENT` | Distinct posted `PAYMENT` within same cycle/tolerance targeting an already-settled EMI (`remaining_due <= amount_tolerance`) | `HIGH` |
| `UNEXPECTED_CHARGE` | `FEE_CHARGE` or `LATE_FEE` lacking matching contractual authorization in `contract_fees` or missing triggering event | `HIGH` |
| `INTEREST_CALCULATION_DIFFERENCE` | Posted `INTEREST_CHARGE` or dynamic reconstructed interest diverges from Shadow Ledger interest beyond `amount_tolerance` | `MEDIUM` |
| `OUTSTANDING_BALANCE_MISMATCH` | `abs(reconstructed_closing_balance - expected_closing_balance) > amount_tolerance` as of `as_of_date` | `HIGH` |
| `ORPHAN_REVERSAL` | `REVERSAL` has no matching prior posted credit transaction | `HIGH` |
| `AMBIGUOUS_REVERSAL` | `REVERSAL` lacks unique reference and matches `> 1` prior identical-amount unreversed transactions | `HIGH` |
| `UNMATCHED_REFUND` | `REFUND` exceeds `unapplied_credit` + refundable overpayment or has no identifiable original transaction | `MEDIUM` |
| `AMBIGUOUS_PRINCIPAL_ADJUSTMENT` | `PRINCIPAL_ADJUSTMENT` lacks explicit debit/credit direction | `MEDIUM` |
| `MISSING_CONTRACTUAL_FEE` | `PROCESSING_FEE` expected under `BILLED_SEPARATELY` has no posted `FEE_CHARGE` | `LOW` |

---

## 9. Testing Strategy (Synthetic Ground-Truth Scenarios)

All 16 scenarios will be tested with deterministic synthetic contracts & CSVs using exact `Decimal` assertions (zero `float`):

1. **Exact payment:** 36/36 exact payments matching 500k/10%/36m Shadow Ledger -> `RECONCILED_CLEAN`, `balance_difference == 0.00`, 0 exceptions.
2. **Partial payment:** `10000.00` vs `16133.59` -> `PARTIAL_PAYMENT` (`difference_amount = -6133.59`), remaining balance carries forward and increases subsequent dynamic interest.
3. **Late payment:** Payment 10 days after `due_date` (with `grace_period_days = 3`) -> `LATE` match + `LATE_PAYMENT` (`difference_days = 10`).
4. **Missing payment:** Omitted instalment past `due_date + grace_period_days` -> `UNMATCHED_EXPECTED` + `MISSING_PAYMENT`.
5. **Duplicate payment:** Two distinct `external_reference` payments (`UTR-A`, `UTR-B`) on same due date -> first settles EMI, second triggers `DUPLICATE_PAYMENT`.
6. **Excess payment:** `35000.00` vs `16133.59` on `2026-02-01` tested under `HOLD_UNALLOCATED` (mandatory default leaving `18866.41` in `unapplied_credit`), `PRINCIPAL_CURTAILMENT`, and `ADVANCE_INSTALMENT_RESERVE`.
7. **Unexpected fee:** `FEE_CHARGE` not in `contract_fees` (or `LATE_FEE` when no payment was late) -> `UNEXPECTED_CHARGE`.
8. **Processing fee treatment:** Same contract tested under `BILLED_SEPARATELY`, `DEDUCTED_FROM_DISBURSEMENT`, and `NOT_IN_STATEMENT_SCOPE`.
9. **Reversed payment:** `PAYMENT` followed by `REVERSAL` (`16133.59`) -> payment backed out, EMI reverts to unpaid/`MISSING_PAYMENT`, balance restored.
10. **Refund:** Excess payment followed by matching `REFUND` -> `unapplied_credit` cleared; over-refund emits `UNMATCHED_REFUND`.
11. **Principal adjustment:** `PRINCIPAL_ADJUSTMENT` without direction -> flagged cleanly as `AMBIGUOUS_PRINCIPAL_ADJUSTMENT` without silent balance mutation.
12. **Multiple payments for one instalment:** `8000.00` + `8133.59` for one `16133.59` EMI -> 2 matches (`PARTIAL` + `AGGREGATE`), `remaining_due == 0.00`.
13. **One payment allocated across instalments:** Lump-sum `32267.18` on `2026-03-01` settling overdue Inst 1 + current Inst 2, and `35000.00` on `2026-02-01` released via `advance_instalment_reserve` on future due dates without premature interest recognition.
14. **Historical reconciliation reproducibility:** Re-running after new CSV batch preserves old `ReconciliationRun` and matches/exceptions unchanged.
15. **Cross-contract isolation:** Contract A reconciliation never reads Contract B's shadow events, batches, or matches.
16. **Decimal precision & rounding:** Multi-month `0.01` rounding tolerance boundaries verified (`amount_tolerance = 0.01` passes `0.01` delta, flags `0.02`).

---

## 10. Known Limitations, Unresolved Decisions & Feature Classification Matrix

### Feature Support Classification
- **[Already supported by existing code]:** `LoanContract`, `CalculationPolicyRecord` tolerances, `AmortizationService` (`EQUAL_MONTHLY`), `ShadowLedgerRunRecord`/`ShadowLedgerEventRecord`, `PostedTransactionRecord` provenance, `quantize_money()`.
- **[Requires modification]:**
  - `CalculationPolicySettings` / `ReconciliationRun` options: add explicit `disbursement_mode`, `processing_fee_treatment`, `excess_payment_handling`, and `ambiguous_reversal_policy`.
  - `backend/app/models/__init__.py` & `loan_contract.py`: register Phase 4 ORM models and cascade relationships.
  - Phase 2 `TransactionType` (optional future enhancement): consider adding `DISBURSEMENT` if statement imports ever include disbursement rows explicitly.
- **[Requires new implementation]:**
  - `TransactionMatchingService`, `ReconciliationService`, `DiscrepancyClassificationService`, `AuditReportService`.
  - Dynamic running-balance timeline simulator (`EQUAL_MONTHLY`).
  - Phase 4 ORM models, repositories, Pydantic v2 schemas, FastAPI routes, and synthetic benchmark tests.
- **[Cannot be supported without additional transaction information]:**
  - Automatic sign/direction attribution of `PRINCIPAL_ADJUSTMENT` (requires explicit `debit_credit` / `adjustment_direction` column on statements).
  - Automatic linking of `REVERSAL` to a specific `FEE_CHARGE` vs `PAYMENT` when `external_reference` is blank and identical amounts exist.
  - Daily broken-period or daily compounding penal interest (`ACT_365` / `ACT_360` / `THIRTY_360`), which cannot be computed without implementing explicit day-count accrual engines.
  - Automatic distinction between advance EMI reserve and principal prepayment when `excess_payment_handling` is unspecified on the contract (defaults to `HOLD_UNALLOCATED` review state).

---

## 11. Step-by-Step Implementation Sequence

1. **Step 4.1 — Policy Options & ORM Models:** Define reconciliation policy enums, Phase 4 ORM tables (`reconciliation_runs`, `transaction_matches`, `reconciliation_exceptions`, `reconciliation_balance_points`, `audit_logs`), and update `models/__init__.py`.
2. **Step 4.2 — Matching & Reversal Engine (`services/matching/`):** Implement pure, DB-independent reversal pairing and policy-driven event matching.
3. **Step 4.3 — Dynamic Balance & Reconciliation Orchestrator (`services/reconciliation/`):** Implement chronological Decimal timeline replay, `PaymentAllocationOrder` waterfall, and `ReconciliationService`.
4. **Step 4.4 — Exception Classification & Audit Service (`services/discrepancy/`, `services/audit/`):** Implement deterministic exception rules, evidence builders, and `AuditReportService`.
5. **Step 4.5 — Repositories, Schemas & FastAPI Routes:** Add persistence repositories, Pydantic v2 DTOs, and `/api/v1/...` routes.
6. **Step 4.6 — Synthetic Benchmark Suite & Docs:** Add all 16 Pytest scenarios, verify full Phase 0–4 regression pass, and update docs.

---

## 12. Risks & Safeguards

| Risk | Safeguard |
|---|---|
| **False discrepancies on repayment-only statements** | Explicit `disbursement_mode` and `processing_fee_treatment` options prevent missing disbursement/fee false positives. |
| **Interest double-counting (`SCHEDULED_EMI` + `INTEREST_CHARGE`)** | `INTEREST_CHARGE` rows are reconciled against accrued `interest_due` rather than added on top of `EQUAL_MONTHLY` accruals. |
| **Silent approximation of daily late-payment interest** | Phase 4 strictly enforces `EQUAL_MONTHLY` and surfaces timing (`difference_days`) + contractual `LATE_PAYMENT_FEE` checks instead of inventing `ACT_365` daily interest. |
| **Overwriting historical audit evidence** | Immutable `ReconciliationRunRecord` snapshots + `is_latest` flag + `ON DELETE RESTRICT` on `calculation_policies`. |
| **Misinterpreting exceptions as fraud or compliance certification** | All schemas, explanations, and docs explicitly label exceptions as analytical variances requiring review, with zero fraud-scoring or RBI certification claims. |
