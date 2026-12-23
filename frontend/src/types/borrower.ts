import type { DecimalStr } from './api'

export interface EMIBreakdownRequest {
  principal: DecimalStr
  annual_rate_pct: DecimalStr
  tenure_months: number
  months_elapsed: number
  amount_deducted: DecimalStr
  expected_charges?: DecimalStr
}

export interface EMIBreakdownResponse {
  principal: DecimalStr
  annual_rate_pct: DecimalStr
  tenure_months: number
  months_elapsed: number
  expected_emi: DecimalStr
  principal_component: DecimalStr
  interest_component: DecimalStr
  opening_balance: DecimalStr
  closing_balance: DecimalStr
  expected_charges: DecimalStr
  total_expected_deduction: DecimalStr
  amount_deducted: DecimalStr
  variance: DecimalStr
  unexplained_variance: DecimalStr
  status: 'MATCH' | 'OVERCHARGED' | 'UNDERCHARGED'
  plain_language_summary: string
}

export interface KFSCheckRequest {
  principal: DecimalStr
  annual_rate_pct: DecimalStr
  tenure_months: number
  processing_fee: DecimalStr
  other_upfront_fees: DecimalStr
}

export interface KFSCheckResponse {
  principal: DecimalStr
  annual_rate_pct: DecimalStr
  tenure_months: number
  processing_fee: DecimalStr
  other_upfront_fees: DecimalStr
  total_upfront_fees: DecimalStr
  net_disbursed_amount: DecimalStr
  exact_emi: DecimalStr
  rounded_emi: DecimalStr
  monthly_irr_pct: DecimalStr
  nominal_apr_pct: DecimalStr
  apr_spread_over_stated_pct: DecimalStr
  total_interest: DecimalStr
  total_cost_of_credit: DecimalStr
  total_repayable_amount: DecimalStr
  hidden_fee_warning: string | null
  plain_language_summary: string
}

export interface ForeclosureEstimateRequest {
  outstanding_principal: DecimalStr
  annual_rate_pct: DecimalStr
  days_since_last_emi: number
  is_floating_rate_individual: boolean
  stated_foreclosure_fee_pct: DecimalStr
  day_count_basis?: 'ACT_365' | 'ACT_360'
}

export interface ForeclosureEstimateResponse {
  outstanding_principal: DecimalStr
  annual_rate_pct: DecimalStr
  days_since_last_emi: number
  day_count_basis: 'ACT_365' | 'ACT_360'
  is_floating_rate_individual: boolean
  accrued_interest: DecimalStr
  stated_foreclosure_fee_pct: DecimalStr
  stated_foreclosure_fee_amount: DecimalStr
  applicable_foreclosure_fee: DecimalStr
  foreclosure_fee_waived_rbi: boolean
  potential_fee_savings: DecimalStr
  total_legal_payoff: DecimalStr
  rbi_zero_fee_alert: string
  plain_language_summary: string
}
