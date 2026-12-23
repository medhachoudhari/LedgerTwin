import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    status: 'authenticated',
    user: { id: 1, email: 'auditor@ledgertwin.in', full_name: 'Medha Auditor', role: 'analyst', is_active: true },
    config: null,
    canWrite: true,
    isAdmin: false,
    sessionExpired: false,
    login: async () => {
      throw new Error('unused')
    },
    register: async () => {
      throw new Error('unused')
    },
    logout: async () => undefined,
    refreshUser: async () => undefined,
    clearExpiredNotice: () => undefined,
  }),
}))

vi.mock('../context/ToastContext', () => ({
  useToast: () => ({
    push: vi.fn(),
    success: vi.fn(),
    error: vi.fn(),
    warn: vi.fn(),
  }),
}))

import { borrowerApi, colendingApi, evidencePackApi, faultDebugApi, rulesApi, webhooksApi } from './api'
import RuleWorkbench from '../pages/RuleWorkbench'
import CoLending from '../pages/CoLending'
import BorrowerMode from '../pages/BorrowerMode'
import { FaultDebuggerPanel } from '../components/reconciliation/FaultDebuggerPanel'
import { LiveFeedSandboxPanel } from '../components/reconciliation/LiveFeedSandboxPanel'

describe('Phase 1 API client helpers', () => {
  const origFetch = globalThis.fetch
  const origDoc = globalThis.document
  const origUrl = globalThis.URL

  afterEach(() => {
    globalThis.fetch = origFetch
    globalThis.document = origDoc
    globalThis.URL = origUrl
    vi.restoreAllMocks()
  })

  it('calls rulesApi endpoints with expected URLs, methods, and payloads', async () => {
    const calls: Array<{ url: string; method?: string; body?: string }> = []
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ url: String(input), method: init?.method, body: init?.body as string | undefined })
      return new Response(JSON.stringify({ pack_id: 'RP-1', status: 'VERIFIED', clauses: [] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    }) as typeof fetch

    await rulesApi.createPack({ name: 'Test Pack', version: '1.0.0' })
    await rulesApi.addClause('RP-1', {
      source_file: 'doc.pdf',
      page: 1,
      clause_text: 'Clause prose',
      effective_date: '2026-01-01',
      priority: 100,
      rounding_mode: 'ROUND_HALF_UP',
      day_count_convention: 'ACT_365',
      rule_ast: { rate_pct: '10.00' },
      is_ai_suggested: true,
      is_ambiguous: false,
    })
    await rulesApi.verifyPack('RP-1')
    await rulesApi.approvePack('RP-1', { reviewer_id: 'auditor@ledgertwin.in' })

    expect(calls.map((c) => [c.method, c.url])).toEqual([
      ['POST', '/api/v1/rules/packs'],
      ['POST', '/api/v1/rules/packs/RP-1/clauses'],
      ['POST', '/api/v1/rules/packs/RP-1/verify'],
      ['POST', '/api/v1/rules/packs/RP-1/approve'],
    ])
  })

  it('calls colendingApi, faultDebugApi, and borrowerApi endpoints accurately', async () => {
    const calls: Array<{ url: string; method?: string }> = []
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ url: String(input), method: init?.method })
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    }) as typeof fetch

    await colendingApi.reconcile({
      loan_id: 'CLM-1',
      principal_amount: '1000000.00',
      tenure_months: 12,
      bank_share_pct: '80',
      nbfc_share_pct: '20',
      bank_rate_pct: '10.00',
      nbfc_rate_pct: '16.00',
      servicing_fee_pct: '1.00',
      funding_lag_days: 10,
      sma_npa_sync_lag_business_days: 1,
      disbursement_date: '2026-01-01',
      first_payment_date: '2026-02-01',
    })
    await faultDebugApi.debugLoan('LN-100', {})
    await borrowerApi.kfsCheck({
      principal: '20000.00',
      annual_rate_pct: '15',
      tenure_months: 24,
      processing_fee: '400.00',
      other_upfront_fees: '0.00',
    })

    expect(calls).toEqual([
      { url: '/api/v1/colending/reconcile', method: 'POST' },
      { url: '/api/v1/reconcile/LN-100/fault-debug', method: 'POST' },
      { url: '/api/v1/borrower/kfs-check', method: 'POST' },
    ])
  })

  it('downloads MCA Rule 11(g) Evidence Pack ZIP via POST', async () => {
    const clickMock = vi.fn()
    const createdAnchor = { href: '', download: '', click: clickMock }
    globalThis.document = { createElement: vi.fn(() => createdAnchor) } as unknown as Document
    globalThis.URL = {
      createObjectURL: vi.fn(() => 'blob:mock-zip'),
      revokeObjectURL: vi.fn(),
    } as unknown as typeof URL

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      expect(String(input)).toBe('/api/v1/reports/LN-ZIP-1/evidence-pack')
      expect(init?.method).toBe('POST')
      return new Response(new Blob(['PK\x03\x04'], { type: 'application/zip' }), {
        status: 200,
        headers: { 'Content-Type': 'application/zip' },
      })
    }) as typeof fetch

    const ok = await evidencePackApi.download('LN-ZIP-1')
    expect(ok).toBe(true)
    expect(createdAnchor.download).toBe('LN-ZIP-1_evidence_pack.zip')
    expect(clickMock).toHaveBeenCalledTimes(1)
  })

  it('calls webhooksApi endpoints accurately', async () => {
    const calls: Array<{ url: string; method?: string }> = []
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ url: String(input), method: init?.method })
      return new Response(JSON.stringify({ events: [], results: [] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    }) as typeof fetch

    await webhooksApi.listEvents('LN-W-1')
    await webhooksApi.simulateBatch({ loan_id: 'LN-W-1', provider: 'razorpay_enach' })
    await webhooksApi.ingestSandbox({
      loan_id: 'LN-W-1',
      provider: 'razorpay_enach',
      event_type: 'EMI_DEBIT_SUCCESS',
      correlation_id: 'C1',
      reference_id: 'R1',
      event_date: '2026-02-01',
      amount: '16133.59',
    })

    expect(calls).toEqual([
      { url: '/api/v1/webhooks/events?loan_id=LN-W-1', method: 'GET' },
      { url: '/api/v1/webhooks/simulate-batch', method: 'POST' },
      { url: '/api/v1/webhooks/enach-sandbox', method: 'POST' },
    ])
  })
})

describe('Phase 1 UI views render cleanly', () => {
  it('renders RuleWorkbench with Create Pack and prose-locked clause controls', () => {
    const html = renderToStaticMarkup(createElement(RuleWorkbench))
    expect(html).toContain('Rule Workbench &amp; ActuVerify')
    expect(html).toContain('Create Rule Pack')
    expect(html).toContain('Attach Prose-Locked Clause')
  })

  it('renders CoLending with 10L 80:20 demo button and form controls', () => {
    const html = renderToStaticMarkup(createElement(CoLending))
    expect(html).toContain('Quad-Twin Co-Lending')
    expect(html).toContain('Load ₹10L 80:20 Demo')
    expect(html).toContain('Reconcile Quad-Twin Ledgers')
  })

  it('renders FaultDebuggerPanel with Run Fault Debugger action', () => {
    const html = renderToStaticMarkup(createElement(FaultDebuggerPanel, { loanId: 'LN-DEMO-1', currency: 'INR' }))
    expect(html).toContain('7-Fault Causal Debugger')
    expect(html).toContain('Run Fault Debugger')
  })

  it('renders BorrowerMode with all 4 borrower cards', () => {
    const html = renderToStaticMarkup(createElement(BorrowerMode))
    expect(html).toContain('Monthly Cut Checker')
    expect(html).toContain('Before-You-Take-a-Loan (KFS)')
    expect(html).toContain('Early Closing Calculator')
    expect(html).toContain('Loan Document Checklist')
  })

  it('renders LiveFeedSandboxPanel with Simulate EMI & Bounce Batch action', () => {
    const html = renderToStaticMarkup(createElement(LiveFeedSandboxPanel, { loanId: 'LN-SANDBOX-1', currency: 'INR' }))
    expect(html).toContain('Live Feed Sandbox')
    expect(html).toContain('Simulate EMI &amp; Bounce Batch')
  })
})
