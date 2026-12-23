# Financial Calculation Policy

## 1. Why an Explicit Calculation Policy?

Two lenders can compute slightly different interest amounts or closing balances on the exact same loan principal, interest rate, and tenure depending on underlying conventions. **LedgerTwin never silently assumes universal conventions.** Every contract registration, Shadow Ledger generation, and reconciliation run binds explicitly to a declared policy snapshot (`policy_version = "1.0.0"`).

> **Important Limitation:** LedgerTwin does **not** claim to reproduce every lender's proprietary scheduling, broken-period, or daily-penal interest method. It implements explicit, documented mathematical rules so any deviation from a specific lender's conventions is transparent and inspectable.

## 2. Supported Initial Loan Product

- **Fixed-Rate Amortising Loan (`fixed_rate_amortising_loan`)**
  - Fixed nominal annual interest rate expressed as a `Decimal` fraction (`0 <= annual_interest_rate <= 1`, e.g., `Decimal("0.10")` for 10.00% p.a.)
  - Monthly repayment frequency (`MONTHLY`)
  - Explicit `principal_amount` (`> 0`), `disbursement_date`, `first_payment_date` (`> disbursement_date`), `tenure_months` (`1..600`), `currency`, and explicit calculation policy

## 3. Policy Settings Matrix

System defaults in `backend/app/core/config.py` provide baseline tolerance/application settings. **Contract creation (`POST /api/v1/contracts`) never silently substitutes defaults for missing contractual terms**, and **`POST /api/v1/contracts/{id}/reconcile` enforces safe non-destructive defaults (`HOLD_UNALLOCATED`) whenever advance-payment treatment is unspecified**.

| Setting | Domain / Policy Field | Implemented Status | Allowed Values / Constraints |
|---|---|---|---|
| Currency | `currency` | Implemented (required) | 3-letter ISO-style alphabetic code |
| Day-Count Convention | `day_count_convention` | `EQUAL_MONTHLY` implemented; `ACT_365`, `ACT_360`, `THIRTY_360` explicitly rejected | `EQUAL_MONTHLY`, `ACT_365`, `ACT_360`, `THIRTY_360` |
| Rounding Mode | `rounding_policy.rounding_mode` | Implemented (required) | `ROUND_HALF_UP`, `ROUND_HALF_EVEN`, `ROUND_DOWN`, `ROUND_UP` |
| Monetary Precision | `rounding_policy.monetary_precision` | Implemented (required) | Integer `0..6` |
| Payment Allocation Order | `payment_allocation_order` | Implemented across Phases 1–4 | `FEES_INTEREST_PRINCIPAL`, `INTEREST_FEES_PRINCIPAL`, `INTEREST_PRINCIPAL_FEES`, `PRINCIPAL_FIRST` |
| Grace Period Days | `grace_period_days` | Applied in matching & discrepancy classification | Integer `0..365` |
| Amount Tolerance | `amount_tolerance` | Applied in matching, replay & exceptions | `Decimal >= 0` |
| Date Tolerance Days | `date_tolerance_days` | Applied in matching & early-payment deferral | Integer `0..365` |
| Disbursement Mode | `disbursement_mode` | Implemented (Phase 4) | `ASSUMED_DISBURSED_ON_CONTRACT_DATE`, `VERIFY_DISBURSEMENT_POSTING` |
| Processing Fee Treatment | `processing_fee_treatment` | Implemented (Phase 4) | `NOT_IN_STATEMENT_SCOPE`, `BILLED_SEPARATELY`, `DEDUCTED_FROM_DISBURSEMENT` |
| Excess Payment Handling | `excess_payment_handling` | Implemented (Phase 4); defaults to `HOLD_UNALLOCATED` | `HOLD_UNALLOCATED`, `PRINCIPAL_CURTAILMENT`, `ADVANCE_INSTALMENT_RESERVE` |
| Ambiguous Reversal Policy | `ambiguous_reversal_policy` | Implemented (Phase 4) | `FLAG_AMBIGUOUS_FOR_REVIEW`, `MATCH_MOST_RECENT_LIFO` |
| Principal Adjustment Mode | `principal_adjustment_mode` | Implemented (Phase 4) | `FLAG_FOR_REVIEW` |

## 4. Phase 1–3 Expected Baseline Rules (`EQUAL_MONTHLY`)

### 4.1 Interest-Rate & EMI Formula
- Monthly periodic rate: $r = \text{annual\_interest\_rate} / 12$.
- Non-zero interest EMI: $\text{EMI} = \frac{P \cdot r \cdot (1+r)^n}{(1+r)^n - 1}$ evaluated in 34-digit `Decimal` local context (`ROUND_HALF_EVEN`), then quantized to `monetary_precision` using `rounding_mode`. Zero-interest loans amortise `P / n` evenly with residual adjustment on the final instalment.
- Final instalment ($k = n$) extinguishes remaining `opening_balance` to `0.00` and records `rounding_adjustment = scheduled_payment - emi`.
- Payment due dates preserve the day-of-month anchor across shorter months and leap years (`add_months_preserving_anchor()`).

## 5. Phase 4 Dynamic Running-Balance Reconciliation Policy

1. **Same-Day Event Ordering (`ACCRUAL_BEFORE_PAYMENT`):** On identical dates, `INITIAL_DISBURSEMENT` executes first, then `SHADOW_ACCRUAL` (`SCHEDULED_EMI` / `CONTRACTUAL_FEE`), then `POSTED_TX`.
2. **Dynamic `EQUAL_MONTHLY` Interest Accrual:** On each scheduled due date $\le$ `as_of_date`, period interest accrues on the live `reconstructed_principal_balance` (`quantize_money(reconstructed_principal * annual_interest_rate / 12)`). LedgerTwin never silently approximates unimplemented daily day-count accruals (`ACT_365`, `ACT_360`, `THIRTY_360`).
3. **No Premature Future Interest Recognition:** Early payments within `date_tolerance_days` wait for due-date accrual before principal reduction; excess cash held under `HOLD_UNALLOCATED` or `ADVANCE_INSTALMENT_RESERVE` never recognizes unearned future interest prior to future due dates.
4. **Waterfall & Separate Liability/Credit Buckets:** Payments clear `fee_due`, `interest_due`, and `principal` strictly in `payment_allocation_order` order. Unallocated surpluses, advance reserves, and orphan/ambiguous reversal or refund debits remain isolated in dedicated balance-point buckets.
5. **Non-Mutation Rules:** Duplicate-suspected payments go to `unapplied_credit` without reducing principal; `INTEREST_CHARGE` rows reconcile against accrued `interest_due` rather than double-accruing; `PRINCIPAL_ADJUSTMENT` rows without statement polarity (`FLAG_FOR_REVIEW`) do not silently mutate reconstructed principal.

## 6. Floating-Rate Calculation Policy (Extension)

The fixed-rate rules above are unchanged. The floating-rate engine (`services/floating/engine.py`) has its own explicit policy; the full statement is in [FLOATING_RATE_VERIFICATION.md](FLOATING_RATE_VERIFICATION.md) §3. In summary:

- Rate in force from a reset date = `benchmark(reset date − reference lag) + spread`; the benchmark is the latest user-supplied point effective on or before the observation date. A missing benchmark point is an error (`BENCHMARK_DATA_MISSING`), never an assumption.
- Interest per instalment = Σ over rate segments of `opening balance × rate × year fraction`, rounded **once** per instalment under the contract's rounding policy. Day counts: `ACT_365`, `ACT_360`, `THIRTY_360` (US bond basis), `EQUAL_MONTHLY` (1/12, cannot split a period).
- Reset effect must be stated: `RECALC_EMI` (EMI re-derived on balance and remaining tenure after a reset) or `EXTEND_TENURE` (EMI fixed, loan runs until cleared, capped at 600 instalments).
- First EMI = annuity on `rate/12` over the tenure; the final instalment clears the balance exactly.
- Terms are never defaulted: reset effect, reference lag, day count and initial-rate basis come from the confirmed contract terms.

## 7. Unsupported Conventions (Explicitly Rejected)

> The list below applies to the **fixed-rate** engine and fixed-rate reconciliation. The floating-rate engine supports the three day counts above. Non-monthly instalment frequencies are unsupported by both.


- **Day-count conventions `ACT_365`, `ACT_360`, and `THIRTY_360`:** Explicitly rejected with `UnsupportedConventionError` (HTTP 422).
- **Non-monthly frequencies (`WEEKLY`, `BIWEEKLY`, `QUARTERLY`, `ANNUALLY`):** Explicitly rejected with `UnsupportedConventionError` (HTTP 422).
- **Broken/stub first periods & variable interest rates:** Not implemented.
