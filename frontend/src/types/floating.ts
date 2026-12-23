/** Types mirroring the floating-rate API responses (backend/app/routes/{floating,rate_terms,floating_report}.py). */

export type DayCount = 'ACT_365' | 'ACT_360' | 'THIRTY_360' | 'EQUAL_MONTHLY'
export type ResetEffect = 'RECALC_EMI' | 'EXTEND_TENURE'
export type InitialRateBasis = 'STATED_RATE' | 'BENCHMARK_AT_DISBURSEMENT'

export interface BenchmarkSummary { benchmark_name: string; points: number; first_effective_date: string; last_effective_date: string }
export interface BenchmarkPoint {
  effective_date: string; rate_percent: string; source_reference: string; notes: string | null
  import_batch_id: string; source_filename: string; source_row_number: number; imported_at: string
}
export interface BenchmarkHistory {
  benchmark_name: string; total_points: number; points: BenchmarkPoint[]
  changes: Array<{ effective_date: string; from_rate_percent: string; to_rate_percent: string; change_percent_points: string }>
}
export interface BenchmarkImportResult { batch_id: string; source_filename: string; total_rows: number; inserted: number; duplicates_skipped: number }

export interface TermSource { document: string; clause?: string; quote?: string; page?: number; document_id?: string }
export interface RateTerms {
  version: number; status: 'DRAFT' | 'CONFIRMED'; is_latest: boolean
  benchmark_name: string | null; spread: string | null; day_count: DayCount | null
  reset_frequency_months: number | null; first_reset_date: string | null; reference_lag_days: number | null
  reset_effect: ResetEffect | null; initial_rate_basis: InitialRateBasis | null; initial_rate: string | null
  term_sources: Record<string, TermSource>; missing_terms: string[]; ready_to_confirm: boolean
  created_by: string | null; created_at: string; confirmed_by: string | null; confirmed_at: string | null
}
export interface RateTermsRequest {
  benchmark_name?: string; spread?: string; day_count?: DayCount; reset_frequency_months?: number; first_reset_date?: string
  reference_lag_days?: number; reset_effect?: ResetEffect; initial_rate_basis?: InitialRateBasis; initial_rate?: string
  term_sources: Record<string, TermSource>
}

export interface RateSegment {
  start: string; end: string; annual_rate: string; rate_basis: 'INITIAL_RATE' | 'BENCHMARK_PLUS_SPREAD'; reset_date: string | null
  benchmark_observation_date: string | null; benchmark_effective_date: string | null; benchmark_rate_percent: string | null
  benchmark_source_reference: string | null; year_fraction: string; raw_interest: string
}
export interface FloatingLedgerRow {
  instalment_number: number; period_start: string; due_date: string; opening_balance: string; rate_at_period_start: string
  interest_component: string; scheduled_payment: string; principal_component: string; closing_balance: string; emi_recalculated: boolean
  segments: RateSegment[]
}
export interface FloatingLedger {
  run_id?: string; calculation_fingerprint: string; cleared: boolean; instalments: number; total_interest: string; total_paid: string
  assumptions: string[]; benchmark_points_used: Array<{ effective_date: string; rate_percent: string; source_reference: string }>
  rows: FloatingLedgerRow[]
}

export interface ResetCheck {
  reset_date: string; benchmark_observation_date: string | null; benchmark_effective_date: string | null; benchmark_rate_percent: string | null
  benchmark_source_reference: string | null; previous_annual_rate: string | null; expected_new_annual_rate: string
  expected_change_bps: string | null; first_period_checked: number | null; implied_annual_rate_in_that_period: string | null
  status: 'FOLLOWED_EXPECTED_RATE' | 'STILL_AT_PREVIOUS_RATE' | 'NEITHER_RATE' | 'NO_STATEMENT_DATA' | 'NO_CHANGE_EXPECTED'
}
export interface OffScheduleChange { from_instalment: number; to_instalment: number; from_implied_annual_rate: string; to_implied_annual_rate: string; change_bps: string; statement: string }
export interface VerificationPeriod {
  instalment_number: number; due_date: string; expected_opening_balance: string; expected_annual_rate: string
  expected_interest: string; charged_interest: string | null; difference: string | null; implied_annual_rate: string | null
  rate_difference_bps: string | null; status: string; classification: 'CONTRACTUALLY_EXPLAINED' | 'REQUIRES_CLARIFICATION'
  evidence_rows: Array<{ transaction_id: string; source_file: string; source_row_number: number; amount: string }>
}
export interface RateObservation { kind: string; statement: string; verified_interest_difference_in_those_periods: string }
export interface RateVerification {
  run_id: string; as_of_date: string; assumptions: string[]; periods: VerificationPeriod[]; rate_observations: RateObservation[]
  reset_checks: ResetCheck[]; rate_changes_outside_reset_schedule: OffScheduleChange[]
  totals: { periods_checked: number; periods_with_interest_postings: number; periods_without_interest_postings: number
    expected_interest_where_posted: string; charged_interest_where_posted: string; verified_statement_difference: string }
  warnings: string[]
}

export interface Hypothesis {
  hypothesis_id: string
  status: 'FITS_ALL_OBSERVED_PERIODS' | 'PARTIAL' | 'DOES_NOT_FIT' | 'INSUFFICIENT_EVIDENCE'
  assumptions: string[]; fitted_parameters: Record<string, string>; periods_explained: number; periods_observed: number
  max_absolute_residual: string; why: string; indistinguishable_from: string[]; evidence_needed_to_distinguish: string[]
  estimated_impact: { observed_periods_total_effect: string; whole_loan_total_interest_effect: string | null }
}
export interface Attribution {
  run_id: string; disclaimer: string; notes: string[]; warnings: string[]
  conclusion: { status: string; statement: string }; hypotheses: Hypothesis[]
}

export interface Impact {
  verified: { basis: string; periods_compared: number; net_difference: string; total_charged_above_expected: string
    total_charged_below_expected: string; not_verifiable_from_statement: string[]
    month_wise: Array<{ instalment_number: number; due_date: string; expected_interest: string; charged_interest: string; difference: string; cumulative_difference: string }> }
  estimated_scenarios: Array<{ hypothesis_id: string; status: string; assumptions: string[]; basis: string
    observed_periods_effect_vs_contract: string; whole_loan_interest_effect: string | null; estimated_outstanding_principal_effect: string | null
    month_wise: Array<{ instalment_number: number; due_date: string; estimated_effect: string; cumulative_estimated_effect: string }> }>
  scenario_note: string
}

export interface FloatingReport {
  report_id: string; generated_at: string; content_sha256: string; disclaimer: string; generated_by?: string | null
  sections: Array<{ number: number; title: string }>
}
export interface RateTermsVersions { contract_id: string; total: number; versions: RateTerms[] }

export type DocType = 'LOAN_AGREEMENT' | 'KEY_FACT_STATEMENT' | 'SANCTION_LETTER' | 'RESET_NOTICE' | 'OTHER'
export interface DocumentMeta {
  document_id: string; doc_type: DocType; filename: string; size_bytes: number; sha256: string; page_count: number
  text_status: 'TEXT_EXTRACTED' | 'NO_TEXT_LAYER'
  extraction_method?: 'text_layer' | 'ocr'
  ocr_confidence?: string | null
  ocr_status?: string
  review_status?: string
  uploaded_by: string | null; uploaded_at: string; proposed_terms: number; parsing: string
}
export interface Proposal {
  extraction_id: string; term: string; label: string; value: string; normalized: string; page: number; clause: string | null
  quote: string; context: string; char_start: number; char_end: number; note: string | null; applies_to_rate_terms: boolean
  review_status?: string
  conflicts_with_other_values: boolean; matches_contract_record: boolean | null
  decision: 'PENDING' | 'ACCEPTED' | 'REJECTED'; user_value: string | null; decided_by: string | null; decided_at: string | null
}
export interface DocumentDetail extends DocumentMeta {
  proposals: Proposal[]; conflicts: Record<string, string[]>; not_found_in_this_document: string[]; disclaimer: string
}
export interface DocumentText { document_id: string; pages: Array<{ page: number; text: string }> }
export type RateTermsFromDocuments = RateTerms & { applied_from_documents: Array<{ term: string; value: string; extraction_id: string }> }

export type Classification = 'CONTRACTUALLY_EXPLAINED' | 'REQUIRES_CLARIFICATION' | 'UNSUPPORTED_BY_EVIDENCE'
export interface PaymentItem {
  match_id: string; match_status: string; confidence: string; classification: Classification; reason: string
  document_references: Array<{ document: string; page: number; clause: string | null; quote: string; value: string }>
  question_for_lender: string | null; instalment_number: number | null; expected_date: string | null; expected_amount: string | null
  matched_amount: string; difference_amount: string; allocated_principal: string; allocated_interest: string; allocated_fees: string
  statement_row: { transaction_id: string; date: string; type: string; amount: string; source_file: string; source_row_number: number; external_reference: string | null } | null
}
export interface PaymentReconciliation {
  run_id: string; as_of_date: string; interest_rows_excluded: number; interest_note: string; assumptions: string[]
  summary: { total_rows_compared: number; by_classification: Record<Classification, number>; unmatched_expected: number
    duplicate_suspected: number; informational: { not_yet_due: number; excluded_by_scope: number; initial_balance: number } }
  items: PaymentItem[]
  balance: { expected_outstanding_principal_at_as_of: string; principal_implied_by_matched_payments: string; implied_minus_expected: string
    scheduled_payments_due_to_date: string; payments_posted_to_date: string; unapplied_credit: string; basis: string
    lender_reported_outstanding: string | null; lender_reported_minus_expected: string | null; lender_balance_note: string | null }
}
