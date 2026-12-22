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
import type {
  Attribution, BenchmarkHistory, PaymentReconciliation, DocType, DocumentDetail, DocumentMeta, DocumentText, RateTermsFromDocuments, BenchmarkImportResult, BenchmarkSummary, FloatingLedger, FloatingReport, Impact,
  RateTerms, RateTermsRequest, RateTermsVersions, RateVerification,
} from '../types/floating'
import type {
  EMIBreakdownRequest,
  EMIBreakdownResponse,
  ForeclosureEstimateRequest,
  ForeclosureEstimateResponse,
  KFSCheckRequest,
  KFSCheckResponse,
} from '../types/borrower'
import type {
  CoLendingReconcileRequest,
  CoLendingReconcileResponse,
  FaultDebugRequest,
  FaultDebugResponse,
  RuleClauseCreateRequest,
  RulePackApproveRequest,
  RulePackCreateRequest,
  RulePackResponse,
  RuleVerifyResponse,
} from '../types/rules'
import type {
  ENachWebhookPayload,
  SimulateBatchRequest,
  SimulateBatchResponse,
  WebhookEventListResponse,
  WebhookIngestResponse,
} from '../types/webhooks'
import { API_PREFIX, downloadFile, request } from './http'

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

export const floatingApi = {
  listBenchmarks: (o: Sig = {}) => request<{ benchmarks: BenchmarkSummary[] }>(v1('/benchmarks'), o),
  benchmarkHistory: (name: string, o: Sig = {}) => request<BenchmarkHistory>(v1(`/benchmarks/${enc(name)}/history`), o),
  importBenchmarks: (file: File, o: Sig = {}) => {
    const form = new FormData()
    form.append('file', file)
    return request<BenchmarkImportResult>(v1('/benchmarks/import'), { ...o, form })
  },
  getTerms: (id: string, o: Sig = {}) => request<RateTerms>(v1(`/contracts/${enc(id)}/rate-terms`), o),
  saveTerms: (id: string, body: RateTermsRequest, o: Sig = {}) =>
    request<RateTerms>(v1(`/contracts/${enc(id)}/rate-terms`), { ...o, method: 'PUT', json: body }),
  termsVersions: (id: string, o: Sig = {}) => request<RateTermsVersions>(v1(`/contracts/${enc(id)}/rate-terms/versions`), o),
  latestReport: (id: string, o: Sig = {}) => request<FloatingReport>(v1(`/contracts/${enc(id)}/floating-audit-report`), o),
  confirmTerms: (id: string, o: Sig = {}) => request<RateTerms>(v1(`/contracts/${enc(id)}/rate-terms/confirm`), { ...o, method: 'POST' }),
  generateLedger: (id: string, o: Sig = {}) =>
    request<FloatingLedger>(v1(`/contracts/${enc(id)}/floating-ledger/generate`), { ...o, method: 'POST' }),
  latestLedger: (id: string, o: Sig = {}) => request<FloatingLedger>(v1(`/contracts/${enc(id)}/floating-ledger`), o),
  verify: (id: string, body: { as_of_date: string; amount_tolerance: string; rate_tolerance_bps: string; charge_window_days: number }, o: Sig = {}) =>
    request<RateVerification>(v1(`/contracts/${enc(id)}/rate-verification`), { ...o, json: body }),
  latestVerification: (id: string, o: Sig = {}) => request<RateVerification>(v1(`/contracts/${enc(id)}/rate-verification`), o),
  reconcilePayments: (id: string, body: { as_of_date: string; lender_reported_outstanding?: string }, o: Sig = {}) =>
    request<PaymentReconciliation>(v1(`/contracts/${enc(id)}/floating-reconciliation`), { ...o, json: body }),
  latestPayments: (id: string, o: Sig = {}) => request<PaymentReconciliation>(v1(`/contracts/${enc(id)}/floating-reconciliation`), o),
  attribute: (id: string, o: Sig = {}) => request<Attribution>(v1(`/contracts/${enc(id)}/fault-attribution`), { ...o, json: {} }),
  latestAttribution: (id: string, o: Sig = {}) => request<Attribution>(v1(`/contracts/${enc(id)}/fault-attribution`), o),
  impact: (id: string, o: Sig = {}) => request<Impact>(v1(`/contracts/${enc(id)}/financial-impact`), o),
  generateReport: (id: string, o: Sig = {}) => request<FloatingReport>(v1(`/contracts/${enc(id)}/floating-audit-report`), { ...o, method: 'POST' }),
  listDocuments: (id: string, o: Sig = {}) => request<{ documents: DocumentMeta[] }>(v1(`/contracts/${enc(id)}/documents`), o),
  uploadDocument: (id: string, file: File, docType: DocType, o: Sig = {}) => {
    const form = new FormData()
    form.append('file', file)
    form.append('doc_type', docType)
    return request<DocumentDetail>(v1(`/contracts/${enc(id)}/documents`), { ...o, form })
  },
  getDocument: (docId: string, o: Sig = {}) => request<DocumentDetail>(v1(`/documents/${enc(docId)}`), o),
  documentText: (docId: string, o: Sig = {}) => request<DocumentText>(v1(`/documents/${enc(docId)}/text`), o),
  documentFilePath: (docId: string) => v1(`/documents/${enc(docId)}/file`),
  decide: (extractionId: string, body: { action: 'ACCEPT' | 'REJECT'; value?: string }, o: Sig = {}) =>
    request<{ decision: string; value: string }>(v1(`/documents/extractions/${enc(extractionId)}/decision`), { ...o, json: body }),
  applyDocuments: (id: string, o: Sig = {}) =>
    request<RateTermsFromDocuments>(v1(`/contracts/${enc(id)}/rate-terms/from-documents`), { ...o, method: 'POST' }),
  reportPath: (id: string) => v1(`/contracts/${enc(id)}/floating-audit-report`),
}

export const borrowerApi = {
  emiBreakdown: (body: EMIBreakdownRequest, o: Sig = {}) =>
    request<EMIBreakdownResponse>(v1('/borrower/emi-breakdown'), { ...o, json: body }),
  kfsCheck: (body: KFSCheckRequest, o: Sig = {}) =>
    request<KFSCheckResponse>(v1('/borrower/kfs-check'), { ...o, json: body }),
  foreclosureEstimate: (body: ForeclosureEstimateRequest, o: Sig = {}) =>
    request<ForeclosureEstimateResponse>(v1('/borrower/foreclosure-estimate'), { ...o, json: body }),
}

export const rulesApi = {
  createPack: (body: RulePackCreateRequest, o: Sig = {}) =>
    request<RulePackResponse>(v1('/rules/packs'), { ...o, json: body }),
  addClause: (packId: string, body: RuleClauseCreateRequest, o: Sig = {}) =>
    request<RulePackResponse>(v1(`/rules/packs/${enc(packId)}/clauses`), { ...o, json: body }),
  verifyPack: (packId: string, o: Sig = {}) =>
    request<RuleVerifyResponse>(v1(`/rules/packs/${enc(packId)}/verify`), { ...o, method: 'POST' }),
  approvePack: (packId: string, body: RulePackApproveRequest, o: Sig = {}) =>
    request<RulePackResponse>(v1(`/rules/packs/${enc(packId)}/approve`), { ...o, json: body }),
}

export const colendingApi = {
  reconcile: (body: CoLendingReconcileRequest, o: Sig = {}) =>
    request<CoLendingReconcileResponse>(v1('/colending/reconcile'), { ...o, json: body }),
}

export const faultDebugApi = {
  debugLoan: (loanId: string, body: FaultDebugRequest = {}, o: Sig = {}) =>
    request<FaultDebugResponse>(v1(`/reconcile/${enc(loanId)}/fault-debug`), { ...o, json: body }),
}

export const evidencePackApi = {
  download: async (loanId: string, o: Sig = {}): Promise<boolean> => {
    await downloadFile(v1(`/reports/${enc(loanId)}/evidence-pack`), `${loanId}_evidence_pack.zip`, undefined, {
      method: 'POST',
      signal: o.signal,
    })
    return true
  },
}

export const webhooksApi = {
  ingestSandbox: (body: ENachWebhookPayload, o: Sig = {}) =>
    request<WebhookIngestResponse>(v1('/webhooks/enach-sandbox'), { ...o, json: body }),
  listEvents: (loanId?: string, o: Sig = {}) =>
    request<WebhookEventListResponse>(v1('/webhooks/events'), { ...o, query: { loan_id: loanId } }),
  simulateBatch: (body: SimulateBatchRequest, o: Sig = {}) =>
    request<SimulateBatchResponse>(v1('/webhooks/simulate-batch'), { ...o, json: body }),
}
