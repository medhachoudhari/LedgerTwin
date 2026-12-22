import type { DayCountConvention, DecimalStr, IsoDate, IsoDateTime, RoundingMode } from './api'

// ---- Catala-Style Rule Workbench & ActuVerify Z3 ----
export interface RulePackCreateRequest {
  name: string
  contract_id?: string | null
  version?: string
}

export interface RuleClauseCreateRequest {
  source_file: string
  page: number
  clause_text: string
  effective_date: IsoDate
  end_date?: IsoDate | null
  priority: number
  rounding_mode: RoundingMode
  day_count_convention: DayCountConvention
  cap_or_floor?: Record<string, unknown> | string | null
  exception_condition?: Record<string, unknown> | string | null
  rule_ast: Record<string, unknown>
  is_ai_suggested: boolean
  is_ambiguous: boolean
}

export interface RulePackApproveRequest {
  reviewer_id: string
  notes?: string | null
}

export interface RuleClauseResponse {
  clause_uid: string
  source_file: string
  page: number
  clause_text: string
  clause_sha256: string
  effective_date: IsoDate
  end_date: IsoDate | null
  priority: number
  rounding_mode: RoundingMode
  day_count_convention: DayCountConvention
  cap_or_floor: unknown
  exception_condition: unknown
  rule_ast: Record<string, unknown>
  status: string
  is_ai_suggested: boolean
  is_ambiguous: boolean
  reviewed_by: string | null
  reviewed_at: IsoDateTime | null
}

export interface RulePackResponse {
  pack_id: string
  name: string
  contract_id: string | null
  version: string
  status: string
  verification_status: string | null
  created_by: string
  approved_by: string | null
  approved_at: IsoDateTime | null
  clauses: RuleClauseResponse[]
}

export interface RuleVerificationFinding {
  property: 'GAP_DETECTION' | 'CONFLICT_DETECTION' | 'REGULATORY_INVARIANTS'
  code: 'GAP_FOUND' | 'CONFLICT_FOUND' | 'INVARIANT_VIOLATION'
  message: string
  clause_ids: string[]
  counterexample: Record<string, unknown>
}

export interface RuleVerifyResponse {
  pack_id: string
  status: 'VERIFIED' | 'GAP_FOUND' | 'CONFLICT_FOUND' | 'INVARIANT_VIOLATION'
  logic: string
  properties_checked: string[]
  findings: RuleVerificationFinding[]
  pack_status: string
}

// ---- Quad-Twin Co-Lending ----
export interface CoLendingReconcileRequest {
  loan_id: string
  principal_amount: DecimalStr
  tenure_months: number
  bank_share_pct: DecimalStr
  nbfc_share_pct: DecimalStr
  bank_rate_pct: DecimalStr
  nbfc_rate_pct: DecimalStr
  servicing_fee_pct: DecimalStr
  funding_lag_days: number
  sma_npa_sync_lag_business_days: number
  disbursement_date: IsoDate
  first_payment_date: IsoDate
}

export interface CoLendingSchedulePeriod {
  instalment_number: number
  due_date: IsoDate
  borrower_emi: DecimalStr
  borrower_interest: DecimalStr
  borrower_principal: DecimalStr
  bank_interest: DecimalStr
  nbfc_interest: DecimalStr
  rounding_delta: DecimalStr
}

export interface CoLendingReconcileResponse {
  run_id: string
  loan_id: string
  borrower_contractual_twin: {
    principal_amount: DecimalStr
    blended_annual_rate_pct: DecimalStr
    emi_amount: DecimalStr
    month_1_interest: DecimalStr
    month_1_principal: DecimalStr
    total_interest: DecimalStr
    total_payable: DecimalStr
  }
  originator_nbfc_twin: {
    retained_share_pct: DecimalStr
    retention_minimum_10pct_compliant: boolean
    retained_principal: DecimalStr
    nbfc_rate_pct: DecimalStr
    month_1_interest: DecimalStr
    effective_interest_share_pct: DecimalStr
    total_interest_over_tenure: DecimalStr
    servicing_fee_pct: DecimalStr
    month_1_servicing_fee: DecimalStr
  }
  partner_bank_twin: {
    funded_share_pct: DecimalStr
    funded_principal: DecimalStr
    bank_rate_pct: DecimalStr
    month_1_interest: DecimalStr
    effective_interest_share_pct: DecimalStr
    total_interest_over_tenure: DecimalStr
    funding_lag_days: number
    funding_window_15d_compliant: boolean
    sma_npa_sync_lag_business_days: number
    next_working_day_sma_npa_compliant: boolean
  }
  ind_as_109_summary_twin: {
    month_1_borrower_interest: DecimalStr
    month_1_bank_plus_nbfc_interest: DecimalStr
    month_1_rounding_delta: DecimalStr
    total_tenure_borrower_interest: DecimalStr
    total_tenure_partner_sum_interest: DecimalStr
    total_tenure_rounding_delta: DecimalStr
    eir_eis_allocation_note: string
    naive_split_comparison: {
      naive_bank_interest: DecimalStr
      naive_nbfc_interest: DecimalStr
      bank_overstatement_if_naive: DecimalStr
      nbfc_understatement_if_naive: DecimalStr
      warning: string
    }
  }
  schedule_preview: CoLendingSchedulePeriod[]
}

// ---- Counterfactual Causal Fault Debugger ----
export interface FaultDebugRequest {
  as_of_date?: IsoDate
  tolerance?: DecimalStr
  sanction_date?: IsoDate
  partial_month_days?: number
  benchmark_rate_cut_bps?: DecimalStr
  reset_delay_months?: number
}

export interface FaultHypothesisResponse {
  rank: number
  fault_code: string
  fault_name: string
  fit_status: 'EXACT_MATCH' | 'PARTIAL_FIT' | 'NO_FIT'
  explained_variance: DecimalStr
  residual_variance: DecimalStr
  plain_language_evidence: string
}

export interface FaultDebugResponse {
  loan_id: string
  observed_variance: DecimalStr
  expected_baseline_total: DecimalStr
  observed_statement_total: DecimalStr
  top_hypothesis: FaultHypothesisResponse | null
  hypotheses: FaultHypothesisResponse[]
}
