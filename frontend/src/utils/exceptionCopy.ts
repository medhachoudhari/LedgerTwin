import type { ExceptionType } from '../types/api'

/** Neutral, plain-language meaning of each backend discrepancy category. Never alleges fraud. */
export const TYPE_HELP: Record<ExceptionType, { label: string; meaning: string }> = {
  MISSING_PAYMENT: { label: 'Missing payment', meaning: 'An instalment was due under the contract but no matching payment appears in the lender statement.' },
  PARTIAL_PAYMENT: { label: 'Partial payment', meaning: 'A payment was posted but for less than the amount due (beyond tolerance).' },
  EXCESS_PAYMENT: { label: 'Excess payment', meaning: 'A payment exceeded the amount due. It is handled per the excess-payment policy chosen for the run.' },
  LATE_PAYMENT: { label: 'Late payment', meaning: 'A payment arrived after the due date plus the grace period.' },
  INCORRECT_AMOUNT_OR_DATE: { label: 'Incorrect amount or date', meaning: 'A posted item resembles an expected one but its amount or date falls outside tolerance.' },
  DUPLICATE_PAYMENT: { label: 'Duplicate payment', meaning: 'Two or more identical-looking postings were found. The extra one is held as unapplied credit, never silently applied to principal.' },
  UNEXPECTED_CHARGE: { label: 'Unexpected charge', meaning: 'A fee or charge was posted that the contract does not authorise.' },
  INTEREST_CALCULATION_DIFFERENCE: { label: 'Interest calculation difference', meaning: 'Interest charged on the statement differs from interest accrued under the contract’s calculation policy.' },
  OUTSTANDING_BALANCE_MISMATCH: { label: 'Outstanding balance mismatch', meaning: 'The principal reconstructed from lender activity differs from the Shadow Ledger’s expected principal.' },
  ORPHAN_REVERSAL: { label: 'Orphan reversal', meaning: 'A reversal was posted with no identifiable original transaction to reverse.' },
  AMBIGUOUS_REVERSAL: { label: 'Ambiguous reversal', meaning: 'A reversal could match more than one original transaction, so it needs a human decision.' },
  UNMATCHED_REFUND: { label: 'Unmatched refund', meaning: 'A refund was posted that could not be linked to a causing transaction.' },
  AMBIGUOUS_PRINCIPAL_ADJUSTMENT: { label: 'Ambiguous principal adjustment', meaning: 'A principal adjustment has no debit/credit direction in the statement, so it was not applied automatically.' },
  MISSING_CONTRACTUAL_FEE: { label: 'Missing contractual fee', meaning: 'A fee the contract requires does not appear in the statement.' },
}

export const typeLabel = (t: string) => TYPE_HELP[t as ExceptionType]?.label ?? t

export const NEUTRAL_NOTICE =
  'Discrepancies are analytical variances that need human review. LedgerTwin does not conclude that any variance is an error, misconduct or fraud.'
