/**
 * TypeScript mirror of the backend Pydantic v2 schemas (backend/app/schemas/*).
 * All monetary / rate values are `string` (exact Decimal encoding) — never `number`.
 */

export type DecimalStr = string
export type IsoDate = string // YYYY-MM-DD
export type IsoDateTime = string

// ---- Enums (values taken from backend domain modules) ---------------------------------
export type DayCountConvention = 'ACT_365' | 'ACT_360' | 'THIRTY_360' | 'EQUAL_MONTHLY'
export type RoundingMode = 'ROUND_HALF_UP' | 'ROUND_HALF_EVEN' | 'ROUND_DOWN' | 'ROUND_UP'
export type PaymentAllocationOrder =
  | 'FEES_INTEREST_PRINCIPAL'
  | 'INTEREST_FEES_PRINCIPAL'
  | 'INTEREST_PRINCIPAL_FEES'
  | 'PRINCIPAL_FIRST'
export type PaymentFrequency = 'MONTHLY' | 'BIWEEKLY' | 'WEEKLY' | 'QUARTERLY' | 'ANNUALLY'
export type FeeType =
  | 'PROCESSING_FEE'
  | 'LATE_PAYMENT_FEE'
  | 'BOUNCE_FEE'
  | 'PREPAYMENT_FEE'
  | 'OTHER_FEE'

export type TransactionType =
  | 'PAYMENT'
  | 'PRINCIPAL_ADJUSTMENT'
  | 'INTEREST_CHARGE'
  | 'FEE_CHARGE'
  | 'LATE_FEE'
  | 'REVERSAL'
  | 'REFUND'
  | 'OTHER'
export type ImportStatus =
  | 'COMPLETED'
  | 'COMPLETED_WITH_DUPLICATES'
  | 'PARTIAL_SUCCESS'
  | 'DUPLICATE_BATCH'
  | 'FAILED'

export type ShadowEventType = 'DISBURSEMENT' | 'CONTRACTUAL_FEE' | 'SCHEDULED_EMI'

export type MatchStatus =
  | 'EXACT'
  | 'WITHIN_TOLERANCE'
  | 'LATE'
  | 'PARTIAL'
  | 'AGGREGATE'
  | 'EXCESS'
  | 'MULTI_INSTALMENT'
  | 'REVERSED'
  | 'AMBIGUOUS_REVERSAL'
  | 'MATCHED_REFUND'
  | 'AMBIGUOUS_REFUND'
  | 'MATCHED_FEE'
  | 'INTEREST_CONFIRMED'
  | 'AMBIGUOUS_PRINCIPAL_ADJUSTMENT'
  | 'DUPLICATE_SUSPECTED'
  | 'UNMATCHED_EXPECTED'
  | 'UNMATCHED_POSTED'
  | 'EXCLUDED_BY_SCOPE'
  | 'INFO_INITIAL_BALANCE'
  | 'NOT_YET_DUE'
export type MatchConfidence = 'EXACT' | 'HIGH' | 'MEDIUM' | 'LOW' | 'NONE'

export type ExceptionType =
  | 'MISSING_PAYMENT'
  | 'PARTIAL_PAYMENT'
  | 'EXCESS_PAYMENT'
  | 'LATE_PAYMENT'
  | 'INCORRECT_AMOUNT_OR_DATE'
  | 'DUPLICATE_PAYMENT'
  | 'UNEXPECTED_CHARGE'
  | 'INTEREST_CALCULATION_DIFFERENCE'
  | 'OUTSTANDING_BALANCE_MISMATCH'
  | 'ORPHAN_REVERSAL'
  | 'AMBIGUOUS_REVERSAL'
  | 'UNMATCHED_REFUND'
  | 'AMBIGUOUS_PRINCIPAL_ADJUSTMENT'
  | 'MISSING_CONTRACTUAL_FEE'
export type ExceptionSeverity = 'INFO' | 'LOW' | 'MEDIUM' | 'HIGH'
export type ExceptionConfidence = 'EXACT' | 'HIGH' | 'MEDIUM' | 'LOW' | 'NONE'

export type ReconciliationStatus = 'RECONCILED_CLEAN' | 'RECONCILED_WITH_EXCEPTIONS' | 'FAILED'
export type BalancePointSource =
  | 'INITIAL_DISBURSEMENT'
  | 'SHADOW_ACCRUAL'
  | 'POSTED_TX'
  | 'RESERVE_RELEASE'

export type DisbursementMode = 'ASSUMED_DISBURSED_ON_CONTRACT_DATE' | 'VERIFY_DISBURSEMENT_POSTING'
export type ProcessingFeeTreatment =
  | 'NOT_IN_STATEMENT_SCOPE'
  | 'BILLED_SEPARATELY'
  | 'DEDUCTED_FROM_DISBURSEMENT'
export type ExcessPaymentHandling =
  | 'HOLD_UNALLOCATED'
  | 'PRINCIPAL_CURTAILMENT'
  | 'ADVANCE_INSTALMENT_RESERVE'
export type AmbiguousReversalPolicy = 'FLAG_AMBIGUOUS_FOR_REVIEW' | 'MATCH_MOST_RECENT_LIFO'
export type PrincipalAdjustmentMode = 'FLAG_FOR_REVIEW'

export type AuditStage =
  | 'INPUT_BINDING'
  | 'REVERSAL_PAIRING'
  | 'TRANSACTION_MATCHING'
  | 'DYNAMIC_BALANCE_REPLAY'
  | 'EXCEPTION_CLASSIFICATION'
  | 'PERSISTENCE'
  | 'REVIEWER_DECISION'
  | 'REPORT_GENERATION'
export type ReviewerDecisionStatus =
  | 'ACKNOWLEDGED'
  | 'EXPLAINED_TIMING_OR_ROUNDING'
  | 'LENDER_ADJUSTMENT_REQUESTED'
  | 'BORROWER_CLARIFICATION_NEEDED'
  | 'ESCALATED_FOR_AUDIT_REVIEW'
  | 'RESOLVED'

// ---- Contracts ------------------------------------------------------------------------
export interface ContractFee {
  fee_code: string
  fee_type: FeeType
  amount: DecimalStr
  currency: string
  description?: string | null
}
export interface ContractPolicySnapshot {
  id: number
  policy_version: string
  currency: string
  day_count_convention: DayCountConvention
  rounding_mode: RoundingMode
  monetary_precision: number
  payment_allocation_order: PaymentAllocationOrder
  grace_period_days: number
  amount_tolerance: DecimalStr
  date_tolerance_days: number
}
export interface Contract {
  contract_id: string
  loan_type: string
  principal_amount: DecimalStr
  annual_interest_rate: DecimalStr
  tenure_months: number
  disbursement_date: IsoDate
  first_payment_date: IsoDate
  payment_frequency: PaymentFrequency
  currency: string
  calculation_policy: ContractPolicySnapshot
  applicable_fees: ContractFee[]
  created_at: IsoDateTime
  updated_at: IsoDateTime
}
export interface ContractCreateRequest {
  contract_id: string
  principal_amount: DecimalStr
  annual_interest_rate: DecimalStr
  tenure_months: number
  disbursement_date: IsoDate
  first_payment_date: IsoDate
  payment_frequency: PaymentFrequency
  currency: string
  day_count_convention: DayCountConvention
  rounding_policy: { rounding_mode: RoundingMode; monetary_precision: number }
  payment_allocation_order: PaymentAllocationOrder
  applicable_fees: ContractFee[]
}

// ---- Transactions ---------------------------------------------------------------------
export interface RowValidationError {
  row_number: number
  field: string
  error_code: string
  message: string
  raw_row: Record<string, string>
}
export interface DuplicateRowNotice {
  row_number: number
  duplicate_kind: string
  fingerprint: string
  existing_transaction_id: string
  message: string
}
export interface IngestionBatch {
  batch_id: string
  contract_id: string
  source_filename: string
  imported_at: IsoDateTime
  total_rows: number
  accepted_rows: number
  rejected_rows: number
  duplicate_rows: number
  import_status: ImportStatus
  row_errors: RowValidationError[]
  duplicate_notices: DuplicateRowNotice[]
}
export interface PostedTransaction {
  transaction_id: string
  contract_id: string
  external_reference?: string | null
  transaction_date: IsoDate
  value_date?: IsoDate | null
  transaction_type: TransactionType
  amount: DecimalStr
  currency: string
  description?: string | null
  source_file: string
  source_row_number: number
  ingestion_batch_id: string
  created_at: IsoDateTime
}
export interface TransactionImportResult {
  batch: IngestionBatch
  empty_rows_skipped: number
  accepted_transactions: PostedTransaction[]
}
export interface TransactionList {
  contract_id: string
  total_count: number
  transactions: PostedTransaction[]
}
export interface ColumnMapping {
  transaction_date?: string
  transaction_type?: string
  amount?: string
  currency?: string
  external_reference?: string
  value_date?: string
  description?: string
}

// ---- Shadow ledger --------------------------------------------------------------------
export interface ShadowLedgerEvent {
  event_id: string
  contract_id: string
  event_sequence: number
  event_date: IsoDate
  event_type: ShadowEventType
  expected_amount: DecimalStr
  principal_component?: DecimalStr | null
  interest_component?: DecimalStr | null
  opening_principal_balance: DecimalStr
  closing_principal_balance: DecimalStr
  rounding_adjustment: DecimalStr
  currency: string
  policy_version: string
  schedule_reference: string
  instalment_number?: number | null
  fee_code?: string | null
  description: string
  created_at: IsoDateTime
}
export interface ShadowLedgerRunSummary {
  run_id: string
  contract_id: string
  generated_at: IsoDateTime
  calculation_policy_id: number
  policy_version: string
  schedule_run_id?: number | null
  contract_snapshot: Record<string, unknown>
  contract_snapshot_hash: string
  total_events: number
  emi_amount: DecimalStr
  total_expected_principal: DecimalStr
  total_expected_interest: DecimalStr
  total_expected_fees: DecimalStr
  total_expected_payable: DecimalStr
  final_instalment_adjustment: DecimalStr
  generation_status: string
  is_latest: boolean
}
export interface ShadowLedger extends ShadowLedgerRunSummary {
  events: ShadowLedgerEvent[]
}
export interface ShadowLedgerRunList {
  contract_id: string
  total_runs: number
  runs: ShadowLedgerRunSummary[]
}

// ---- Reconciliation -------------------------------------------------------------------
export interface ReconcileRequest {
  as_of_date: IsoDate
  shadow_ledger_run_id?: string | null
  ingestion_batch_id?: string | null
  disbursement_mode: DisbursementMode
  processing_fee_treatment: ProcessingFeeTreatment
  excess_payment_handling: ExcessPaymentHandling
  ambiguous_reversal_policy: AmbiguousReversalPolicy
  principal_adjustment_mode: PrincipalAdjustmentMode
  grace_period_days?: number | null
  amount_tolerance?: DecimalStr | null
  date_tolerance_days?: number | null
}
export interface TransactionMatch {
  match_id: string
  shadow_event_uid?: string | null
  posted_transaction_uid?: string | null
  match_status: MatchStatus
  confidence_level: MatchConfidence
  matched_amount: DecimalStr
  difference_amount: DecimalStr
  difference_days?: number | null
  allocated_principal: DecimalStr
  allocated_interest: DecimalStr
  allocated_fees: DecimalStr
  notes: string
}
export interface BalancePoint {
  sequence_number: number
  event_date: IsoDate
  source_kind: BalancePointSource
  source_reference: string
  expected_principal_balance: DecimalStr
  reconstructed_principal_balance: DecimalStr
  interest_due: DecimalStr
  fee_due: DecimalStr
  unapplied_credit: DecimalStr
  advance_instalment_reserve: DecimalStr
  unreconciled_reversal_debit: DecimalStr
  unreconciled_refund_debit: DecimalStr
}

/** Shape of `evidence` as observed from the backend discrepancy classifier. All keys optional. */
export interface ExceptionEvidence {
  confidence_level?: string
  match_id?: string
  match_status?: string
  policy_version?: string
  balance_point_references?: BalancePoint[]
  shadow_event?: {
    event_id?: string
    event_date?: string
    event_type?: string
    expected_amount?: string
    expected_closing_balance?: string
    schedule_reference?: string
  } | null
  posted_transaction?: {
    transaction_id?: string
    transaction_date?: string
    value_date?: string | null
    transaction_type?: string
    amount?: string
    currency?: string
    external_reference?: string | null
    ingestion_batch_id?: string
    source_file?: string
    source_row_number?: number
  } | null
  [key: string]: unknown
}
export interface ReconciliationException {
  exception_id: string
  exception_type: ExceptionType
  severity: ExceptionSeverity
  confidence_level?: ExceptionConfidence | null
  shadow_event_uid?: string | null
  posted_transaction_uid?: string | null
  expected_amount?: DecimalStr | null
  actual_amount?: DecimalStr | null
  difference_amount?: DecimalStr | null
  expected_date?: IsoDate | null
  actual_date?: IsoDate | null
  difference_days?: number | null
  explanation: string
  evidence: ExceptionEvidence
}
export interface AuditLogEntry {
  audit_id: string
  stage: AuditStage
  message: string
  details: Record<string, unknown>
  created_at: IsoDateTime
}
export interface ReconciliationRunSummary {
  run_id: string
  contract_id: string
  shadow_ledger_run_id: string
  calculation_policy_id: number
  policy_version: string
  ingestion_batch_id?: string | null
  as_of_date: IsoDate
  disbursement_mode: DisbursementMode
  processing_fee_treatment: ProcessingFeeTreatment
  excess_payment_handling: ExcessPaymentHandling
  ambiguous_reversal_policy: AmbiguousReversalPolicy
  principal_adjustment_mode: PrincipalAdjustmentMode
  status: ReconciliationStatus
  total_expected_events: number
  total_posted_transactions: number
  matched_count: number
  unmatched_expected_count: number
  unmatched_posted_count: number
  exception_count: number
  expected_closing_balance: DecimalStr
  reconstructed_closing_balance: DecimalStr
  balance_difference: DecimalStr
  policy_snapshot: Record<string, unknown>
  is_latest: boolean
  started_at: IsoDateTime
  completed_at: IsoDateTime
}
export interface ReconciliationRun extends ReconciliationRunSummary {
  matches: TransactionMatch[]
  exceptions: ReconciliationException[]
  balance_points: BalancePoint[]
  audit_logs: AuditLogEntry[]
}
export interface ReconciliationRunList {
  contract_id: string
  total_runs: number
  runs: ReconciliationRunSummary[]
}
export interface BalanceTimeline {
  run_id: string
  contract_id: string
  total_points: number
  balance_points: BalancePoint[]
}

// ---- Audit ----------------------------------------------------------------------------
export interface ReviewerDecision {
  decision_id: string
  reconciliation_run_id: string
  reviewer_id: string
  decision_status: ReviewerDecisionStatus
  rationale: string
  exception_id?: string | null
  evidence_notes: Record<string, unknown>
  created_at: IsoDateTime
}
export interface ReviewerDecisionCreate {
  reviewer_id: string
  decision_status: ReviewerDecisionStatus
  rationale: string
  exception_id?: string | null
  evidence_notes?: Record<string, unknown>
}
export interface ReviewerDecisionList {
  run_id: string
  total_decisions: number
  decisions: ReviewerDecision[]
}
export interface AuditSummaryBalances {
  expected_closing_balance: DecimalStr
  reconstructed_closing_balance: DecimalStr
  balance_difference: DecimalStr
  interest_due: DecimalStr
  fee_due: DecimalStr
  unapplied_credit: DecimalStr
  advance_instalment_reserve: DecimalStr
  unreconciled_reversal_debit: DecimalStr
  unreconciled_refund_debit: DecimalStr
}
export interface CalculationHistoryEntry {
  run_id: string
  shadow_ledger_run_id: string
  as_of_date: IsoDate
  status: ReconciliationStatus
  policy_version: string
  excess_payment_handling: string
  exception_count: number
  balance_difference: DecimalStr
  is_latest: boolean
  completed_at: IsoDateTime
}
export interface AuditReport {
  report_id: string
  generated_at: IsoDateTime
  reconciliation_run_id: string
  contract_id: string
  shadow_ledger_run_id: string
  ingestion_batch_id?: string | null
  as_of_date: IsoDate
  status: string
  is_latest_run: boolean
  policy_version: string
  contract_calculation_policy: Record<string, unknown>
  reconciliation_policy_snapshot: Record<string, unknown>
  shadow_ledger_summary: Record<string, unknown>
  counts: Record<string, number>
  summary_balances: AuditSummaryBalances
  exception_breakdown_by_type: Record<string, number>
  exception_breakdown_by_severity: Record<string, number>
  discrepancies: Array<Record<string, unknown>>
  balance_timeline: Array<Record<string, unknown>>
  calculation_history: CalculationHistoryEntry[] | Array<Record<string, unknown>>
  audit_trail: AuditLogEntry[]
  reviewer_decisions: ReviewerDecision[]
  methodology_notice: string
}

export interface Health {
  status: 'ok' | 'degraded'
  app_name: string
  app_env: string
  version: string
  database_connected: boolean
  supported_initial_loan_type: string
}

// ---- Error contract -------------------------------------------------------------------
export interface FieldIssue {
  loc: string
  msg: string
}

// ---- Authentication ---------------------------------------------------------------------
export type Role = 'viewer' | 'analyst' | 'admin'
export interface User {
  id: number
  email: string
  full_name: string
  role: Role
  is_active: boolean
  created_at: IsoDateTime
  last_login_at?: IsoDateTime | null
}
export interface AuthConfig {
  auth_enforced: boolean
  registration_enabled: boolean
  min_password_length: number
}
export interface UserList {
  total: number
  users: User[]
}
