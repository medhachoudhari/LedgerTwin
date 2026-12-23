import { useState } from 'react'
import { Play } from 'lucide-react'
import { Badge, Button, Input, Panel, SkeletonRows, Stat, Tabs } from '../common/ui'
import { DataTable } from '../common/DataTable'
import { Money } from '../common/Money'
import { useAsync } from '../../hooks/useAsync'
import { useMutation } from '../../hooks/useMutation'
import { useAuth } from '../../context/AuthContext'
import { useToast } from '../../context/ToastContext'
import { floatingApi } from '../../services/api'
import { describeError } from '../../services/http'
import { formatDate, humanize } from '../../utils/format'
import type { Classification, PaymentItem } from '../../types/floating'
import { Caveat, StepState } from './shared'

const CLASS_TEXT: Record<Classification, string> = {
  CONTRACTUALLY_EXPLAINED: 'Contractually explained', REQUIRES_CLARIFICATION: 'Requires clarification', UNSUPPORTED_BY_EVIDENCE: 'Unsupported by available evidence',
}
const CLASS_TONE = { CONTRACTUALLY_EXPLAINED: 'ok', REQUIRES_CLARIFICATION: 'warn', UNSUPPORTED_BY_EVIDENCE: 'crit' } as const
type Filter = Classification | 'ALL'

export function PaymentsPanel({ contractId, version, onChanged }: { contractId: string; version: number; onChanged: () => void }) {
  const { canWrite } = useAuth()
  const toast = useToast()
  const [asOf, setAsOf] = useState('')
  const [lender, setLender] = useState('')
  const [filter, setFilter] = useState<Filter>('ALL')
  const res = useAsync((signal) => floatingApi.latestPayments(contractId, { signal }), [contractId, version])
  const run = useMutation((signal) => floatingApi.reconcilePayments(contractId, { as_of_date: asOf, ...(lender.trim() ? { lender_reported_outstanding: lender.trim() } : {}) }, { signal }))
  const onRun = async () => {
    const r = await run.run()
    if (r) { res.setData(r); toast.success('Payments and fees compared', `${r.items.length} item(s)`); onChanged() }
  }
  const d = res.data
  const rows = (d?.items ?? []).filter((i) => filter === 'ALL' || i.classification === filter)
  const cls = d?.summary.by_classification

  return (
    <div className="space-y-5">
      <Panel title="Compare payments, fees and balance" eyebrow="Step 5">
        <div className="space-y-4">
          <Caveat>
            Payments are matched to instalments of the floating-rate Shadow Ledger by the same deterministic engine used for fixed-rate loans (oldest instalment
            first). Interest rows are excluded here because the rate verification handles them. A row marked <strong>unsupported</strong> means no contractual evidence
            for it is on file, <strong>not</strong> that it is wrong.
          </Caveat>
          <div className="grid gap-3 sm:grid-cols-3">
            <Input label="As-of date" type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} required />
            <Input label="Lender-reported outstanding principal (optional)" inputMode="decimal" value={lender} onChange={(e) => setLender(e.target.value)} hint="Compared with the expected balance" />
          </div>
          <Button variant="primary" icon={<Play className="h-4 w-4" />} loading={run.pending} disabled={!asOf || !canWrite} onClick={onRun}>Run comparison</Button>
          {run.error != null && <p role="alert" className="text-sm text-crit">{describeError(run.error)}</p>}
        </div>
      </Panel>

      {res.loading && !d ? <SkeletonRows rows={5} /> : d && cls ? (
        <>
          <Panel title="Result" eyebrow={`As of ${formatDate(d.as_of_date)}`}>
            <div className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-4">
                <Stat label="Explained by contract" value={cls.CONTRACTUALLY_EXPLAINED} tone="ok" />
                <Stat label="Require clarification" value={cls.REQUIRES_CLARIFICATION} tone="warn" />
                <Stat label="Unsupported by evidence" value={cls.UNSUPPORTED_BY_EVIDENCE} tone="crit" />
                <Stat label="Interest rows (see step 4)" value={d.interest_rows_excluded} />
              </div>
              <Tabs<Filter> label="Filter by classification" active={filter} onChange={setFilter} tabs={[
                { key: 'ALL', label: 'All', count: d.items.length },
                { key: 'CONTRACTUALLY_EXPLAINED', label: 'Explained', count: cls.CONTRACTUALLY_EXPLAINED },
                { key: 'REQUIRES_CLARIFICATION', label: 'Clarify', count: cls.REQUIRES_CLARIFICATION },
                { key: 'UNSUPPORTED_BY_EVIDENCE', label: 'Unsupported', count: cls.UNSUPPORTED_BY_EVIDENCE },
              ]} />
              <DataTable<PaymentItem>
                caption="Payment and fee comparison"
                rows={rows}
                rowKey={(i) => i.match_id}
                pageSize={12}
                emptyTitle="Nothing in this group"
                columns={[
                  { key: 'cls', header: 'Classification', render: (i) => <Badge tone={CLASS_TONE[i.classification]}>{CLASS_TEXT[i.classification]}</Badge> },
                  { key: 'st', header: 'Match', hideBelow: 'md', render: (i) => humanize(i.match_status) },
                  { key: 'n', header: 'Instalment', render: (i) => (i.instalment_number ? `#${i.instalment_number} · ${formatDate(i.expected_date)}` : '—') },
                  { key: 'exp', header: 'Expected', align: 'right', hideBelow: 'md', render: (i) => <Money value={i.expected_amount} /> },
                  { key: 'paid', header: 'Matched', align: 'right', render: (i) => <Money value={i.matched_amount} /> },
                  { key: 'diff', header: 'Difference', align: 'right', render: (i) => <Money value={i.difference_amount} signed variance /> },
                  { key: 'row', header: 'Statement row', hideBelow: 'lg', render: (i) => (i.statement_row ? `${i.statement_row.source_file} · row ${i.statement_row.source_row_number}` : 'not on statement') },
                ]}
              />
              {rows.filter((i) => i.classification !== 'CONTRACTUALLY_EXPLAINED').slice(0, 8).map((i) => (
                <div key={i.match_id} className="rounded border border-hairline p-3 text-sm">
                  <p><Badge tone={CLASS_TONE[i.classification]}>{CLASS_TEXT[i.classification]}</Badge> {i.reason}</p>
                  {i.document_references.map((r) => <p key={r.quote} className="mt-1 text-xs text-mauve-ink">Document: {r.document}, page {r.page}{r.clause ? `, clause ${r.clause}` : ''}: “{r.quote}”</p>)}
                  {i.question_for_lender && <p className="mt-1 text-xs"><span className="eyebrow">Question for the lender</span> {i.question_for_lender}</p>}
                </div>
              ))}
            </div>
          </Panel>
          <Panel title="Outstanding principal" eyebrow="Expected vs derived vs lender-reported">
            <div className="space-y-3">
              <div className="grid gap-4 sm:grid-cols-3">
                <Stat label="Expected (Shadow Ledger)" value={<Money value={d.balance.expected_outstanding_principal_at_as_of} />} />
                <Stat label="Implied by matched payments" value={<Money value={d.balance.principal_implied_by_matched_payments} />} sub="Derived estimate" />
                <Stat label="Implied − expected" value={<Money value={d.balance.implied_minus_expected} signed variance />} />
              </div>
              <div className="grid gap-4 sm:grid-cols-3">
                <Stat label="Payments due to date" value={<Money value={d.balance.scheduled_payments_due_to_date} />} />
                <Stat label="Payments posted" value={<Money value={d.balance.payments_posted_to_date} />} />
                <Stat label="Unapplied credit" value={<Money value={d.balance.unapplied_credit} />} />
              </div>
              {d.balance.lender_reported_outstanding ? (
                <p className="text-sm">Lender-reported <Money value={d.balance.lender_reported_outstanding} /> · difference from expected <Money value={d.balance.lender_reported_minus_expected} signed variance /> <Badge tone="neutral">Verified comparison</Badge></p>
              ) : <p className="text-sm text-mauve-ink">{d.balance.lender_balance_note}</p>}
              <p className="text-xs text-mauve-ink">{d.balance.basis}</p>
            </div>
          </Panel>
        </>
      ) : res.error != null ? (
        <StepState error={res.error} onRetry={res.reload} notYet="Not run yet. Import a statement, then run the comparison." />
      ) : null}
    </div>
  )
}
