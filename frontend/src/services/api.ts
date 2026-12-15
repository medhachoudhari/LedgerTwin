/**
 * Central API service layer. Every function maps 1:1 to a real FastAPI route in
 * backend/app/routes/*. No endpoint is invented here.
 */
import type {
  AuditReport,
  AuthConfig,
  Role,
  User,
  UserList,
  BalanceTimeline,
  ColumnMapping,
  Contract,
  ContractCreateRequest,
  Health,
  IngestionBatch,
  MatchConfidence,
  MatchStatus,
  ReconcileRequest,
  ReconciliationRun,
  ReconciliationRunList,
  ReviewerDecision,
  ReviewerDecisionCreate,
  ReviewerDecisionList,
  ShadowLedger,
  ShadowLedgerRunList,
  TransactionImportResult,
  TransactionList,
  TransactionType,
} from '../types/api'
import { API_PREFIX, request } from './http'

type Sig = { signal?: AbortSignal }
const v1 = (p: string) => `${API_PREFIX}${p}`
const enc = encodeURIComponent

export const authApi = {
  config: (o: Sig = {}) => request<AuthConfig>(v1('/auth/config'), o),
  me: (o: Sig = {}) => request<User>(v1('/auth/me'), o),
  login: (body: { email: string; password: string; remember_me: boolean }, o: Sig = {}) =>
    request<User>(v1('/auth/login'), { ...o, json: body }),
  register: (body: { email: string; full_name: string; password: string }, o: Sig = {}) =>
    request<User>(v1('/auth/register'), { ...o, json: body }),
  logout: (o: Sig = {}) => request<void>(v1('/auth/logout'), { ...o, method: 'POST' }),
  changePassword: (body: { current_password: string; new_password: string }, o: Sig = {}) =>
    request<void>(v1('/auth/change-password'), { ...o, json: body }),
  listUsers: (o: Sig = {}) => request<UserList>(v1('/auth/users'), o),
  resetUserPassword: (id: number, new_password: string, o: Sig = {}) =>
    request<void>(v1(`/auth/users/${id}/reset-password`), { ...o, json: { new_password } }),
  updateUser: (id: number, body: { role?: Role; is_active?: boolean }, o: Sig = {}) =>
    request<User>(v1(`/auth/users/${id}`), { ...o, method: 'PATCH', json: body }),
}

export const api = {
  health: (o: Sig = {}) => request<Health>(v1('/health'), o),

  // Contracts
  createContract: (body: ContractCreateRequest, o: Sig = {}) =>
    request<Contract>(v1('/contracts'), { ...o, json: body }),
  getContract: (id: string, o: Sig = {}) => request<Contract>(v1(`/contracts/${enc(id)}`), o),

  // Transactions
  importTransactions: (
    contractId: string,
    args: { file: File; columnMapping?: ColumnMapping; dateFormat?: string; strictMode?: boolean },
    o: Sig = {},
  ) => {
    const form = new FormData()
    form.append('file', args.file)
    if (args.columnMapping && Object.keys(args.columnMapping).length) {
      form.append('column_mapping', JSON.stringify(args.columnMapping))
    }
    if (args.dateFormat) form.append('date_format', args.dateFormat)
    form.append('strict_mode', String(!!args.strictMode))
    return request<TransactionImportResult>(v1(`/contracts/${enc(contractId)}/transactions/import`), {
      ...o,
      form,
    })
  },
  listTransactions: (
    contractId: string,
    q: { transaction_type?: TransactionType; batch_id?: string; from_date?: string; to_date?: string } = {},
    o: Sig = {},
  ) => request<TransactionList>(v1(`/contracts/${enc(contractId)}/transactions`), { ...o, query: q }),
  getBatch: (batchId: string, o: Sig = {}) =>
    request<IngestionBatch>(v1(`/ingestion-batches/${enc(batchId)}`), o),

  // Shadow ledger
  generateShadowLedger: (contractId: string, o: Sig = {}) =>
    request<ShadowLedger>(v1(`/contracts/${enc(contractId)}/shadow-ledger/generate`), {
      ...o,
      method: 'POST',
    }),
  getLatestShadowLedger: (contractId: string, o: Sig = {}) =>
    request<ShadowLedger>(v1(`/contracts/${enc(contractId)}/shadow-ledger`), o),
  listShadowLedgerRuns: (contractId: string, o: Sig = {}) =>
    request<ShadowLedgerRunList>(v1(`/contracts/${enc(contractId)}/shadow-ledger/runs`), o),
  getShadowLedgerRun: (runId: string, o: Sig = {}) =>
    request<ShadowLedger>(v1(`/shadow-ledger/runs/${enc(runId)}`), o),

  // Reconciliation
  reconcile: (contractId: string, body: ReconcileRequest, o: Sig = {}) =>
    request<ReconciliationRun>(v1(`/contracts/${enc(contractId)}/reconcile`), { ...o, json: body }),
  getLatestReconciliation: (contractId: string, o: Sig = {}) =>
    request<ReconciliationRun>(v1(`/contracts/${enc(contractId)}/reconciliation`), o),
  listReconciliationRuns: (contractId: string, o: Sig = {}) =>
    request<ReconciliationRunList>(v1(`/contracts/${enc(contractId)}/reconciliation/runs`), o),
  getReconciliationRun: (runId: string, o: Sig = {}) =>
    request<ReconciliationRun>(v1(`/reconciliation/runs/${enc(runId)}`), o),
  listMatches: (
    runId: string,
    q: { match_status?: MatchStatus; confidence_level?: MatchConfidence } = {},
    o: Sig = {},
  ) => request(v1(`/reconciliation/runs/${enc(runId)}/matches`), { ...o, query: q }),
  getBalanceTimeline: (runId: string, o: Sig = {}) =>
    request<BalanceTimeline>(v1(`/reconciliation/runs/${enc(runId)}/balance-timeline`), o),

  // Audit
  getAuditReport: (runId: string, recordAuditEvent = false, o: Sig = {}) =>
    request<AuditReport>(v1(`/reconciliation/runs/${enc(runId)}/audit-report`), {
      ...o,
      query: { record_audit_event: recordAuditEvent ? true : undefined },
    }),
  listReviewerDecisions: (runId: string, o: Sig = {}) =>
    request<ReviewerDecisionList>(v1(`/reconciliation/runs/${enc(runId)}/reviewer-decisions`), o),
  recordReviewerDecision: (runId: string, body: ReviewerDecisionCreate, o: Sig = {}) =>
    request<ReviewerDecision>(v1(`/reconciliation/runs/${enc(runId)}/reviewer-decisions`), {
      ...o,
      json: body,
    }),
}
