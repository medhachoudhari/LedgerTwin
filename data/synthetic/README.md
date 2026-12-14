# Synthetic Data Directory

Synthetic loan contracts and synthetic posted transaction statements with clearly
labelled provenance live here.

> **Important:** Synthetic datasets generated for LedgerTwin are **not** real bank
> records and must never be represented as actual customer or bank data.

## Files

- `synthetic_fixed_rate_loan_001.json` (Phase 1): Synthetic fixed-rate amortising loan contract (`INR 500,000.00`, `10%` p.a., `36` months, `MONTHLY`, `EQUAL_MONTHLY`).
- `synthetic_statement_500k_36m.csv` (Phase 2): Synthetic lender transaction statement CSV paired with `SYNTH-FIXED-INR-500K-36M` containing valid EMI payments, a partial payment, an in-file duplicate source row, an invalid calendar date (`2026-02-30`), a malformed amount (`16133.xx`), a reversal, and a fee charge.
