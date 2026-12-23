import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Download, FileArchive, FilePlus2, Printer, ScrollText } from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { RequireRun } from '../components/layout/Guards'
import { Badge, Button, ErrorState, KeyValue, Panel, SkeletonRows, Stat } from '../components/common/ui'
import { DataTable } from '../components/common/DataTable'
import { Money } from '../components/common/Money'
import { StatusBadge, SeverityBadge, ConfidenceBadge } from '../components/common/badges'
import { useConfirm } from '../components/common/Overlays'
import { DecisionBadge, DecisionForm, DecisionList } from '../components/audit/ReviewerDecisions'
import { FaultDebuggerPanel } from '../components/reconciliation/FaultDebuggerPanel'
import { ContractTerms } from '../components/contracts/ContractSummary'
import { CHART, axisProps } from '../components/common/chartTheme'
import { useWorkspace } from '../context/WorkspaceContext'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { useAsync } from '../hooks/useAsync'
import { useMutation } from '../hooks/useMutation'
import { api, evidencePackApi } from '../services/api'
import { describeError } from '../services/http'
import { compareDecimal } from '../utils/decimal'
import { typeLabel, NEUTRAL_NOTICE } from '../utils/exceptionCopy'
import { formatDate, formatDateTime, humanize } from '../utils/format'
import type { AuditReport, CalculationHistoryEntry, ReconciliationException } from '../types/api'

const SECTIONS = [
  ['summary', 'Reconciliation summary'],
  ['contract', 'Contract details'],
  ['policy', 'Calculation policy'],
  ['shadow', 'Shadow Ledger reference'],
  ['transactions', 'Matched & unmatched'],
  ['discrepancies', 'Detected discrepancies'],
  ['balances', 'Closing balances'],
  ['history', 'Calculation history'],
  ['evidence', 'Evidence references'],
  ['decisions', 'Reviewer decisions'],
  ['trail', 'Audit trail'],
] as const

const str = (v: unknown) => (v == null ? '—' : String(v))
const kvs = (o: Record<string, unknown>, money: string[] = [], currency = 'INR') =>
  Object.entries(o).map(([k, v]) => ({ k: humanize(k), v: money.includes(k) ? <Money value={String(v)} currency={currency} /> : typeof v === 'object' && v !== null ? <span className="mono-id">{JSON.stringify(v)}</span> : /^[A-Z0-9_]{4,}$/.test(String(v)) ? humanize(String(v)) : str(v) }))

function Block({ id, n, title, children, actions }: { id: string; n: number; title: string; children: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <Panel id={id} eyebrow={`Section ${n}`} title={title} actions={actions} className="scroll-mt-24">
      {children}
    </Panel>
  )
}

function Body({ runId }: { runId: string }) {
  const { activeContract, reloadRuns } = useWorkspace()
  const { canWrite } = useAuth()
  const confirm = useConfirm()
  const toast = useToast()
  const report = useAsync((s) => api.getAuditReport(runId, false, { signal: s }), [runId])
  const run = useAsync((s) => api.getReconciliationRun(runId, { signal: s }), [runId])
  const r = report.data
  const contract = useAsync((s) => api.getContract(r!.contract_id, { signal: s }), [r?.contract_id], !!r && activeContract?.contract_id !== r.contract_id)
  const c = activeContract?.contract_id === r?.contract_id ? activeContract : contract.data
  const currency = c?.currency ?? 'INR'
  const [dlg, setDlg] = useState(0)

  const record = useMutation((signal) => api.getAuditReport(runId, true, { signal }))
  const packMut = useMutation((signal, loanId: string) => evidencePackApi.download(loanId, { signal }))
  const downloadEvidencePack = async () => {
    if (!r) return
    const ok = await packMut.run(r.contract_id)
    if (ok) toast.success('Evidence Pack downloaded', `${r.contract_id}_evidence_pack.zip`)
  }
  const recordEvent = async () => {
    const ok = await confirm({
      title: 'Record report generation in the audit trail?',
      body: 'This appends a REPORT_GENERATION entry to the run’s audit trail so that the fact this report was produced is itself evidenced. It does not alter any reconciliation result.',
      confirmLabel: 'Record & regenerate',
    })
    if (!ok) return
    const fresh = await record.run()
    if (fresh) {
      report.setData(fresh)
      toast.success('Report generation recorded', fresh.report_id)
    }
  }
  const download = () => {
    if (!r) return
    const blob = new Blob([JSON.stringify(r, null, 2)], { type: 'application/json' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `ledgertwin-audit-report-${r.reconciliation_run_id}.json`
    a.click()
    URL.revokeObjectURL(a.href)
  }

  const discrepancies = useMemo(() => (r?.discrepancies ?? []) as unknown as ReconciliationException[], [r])
  const unmatchedExp = (run.data?.matches ?? []).filter((m) => m.match_status === 'UNMATCHED_EXPECTED')
  const unmatchedPos = (run.data?.matches ?? []).filter((m) => m.match_status === 'UNMATCHED_POSTED')
  const sevData = Object.entries(r?.exception_breakdown_by_severity ?? {}).map(([k, v]) => ({ name: humanize(k), value: v, sev: k }))
  const typeData = Object.entries(r?.exception_breakdown_by_type ?? {}).map(([k, v]) => ({ name: typeLabel(k), value: v })).sort((a, b) => b.value - a.value)
  const history = (r?.calculation_history ?? []) as CalculationHistoryEntry[]

  if (report.loading) return <SkeletonRows rows={8} />
  if (report.error != null) return <ErrorState error={report.error} onRetry={report.reload} />
  if (!r) return null
  const sb = r.summary_balances

  return (
    <div className="print-full lg:grid lg:grid-cols-[13rem_minmax(0,1fr)] lg:gap-8">
      <nav aria-label="Report sections" className="no-print sticky top-20 hidden h-fit lg:block">
        <p className="eyebrow mb-2">Contents</p>
        <ol className="space-y-0.5 border-l border-hairline">
          {SECTIONS.map(([id, label], i) => (
            <li key={id}><a href={`#${id}`} className="-ml-px flex gap-2 border-l-2 border-transparent py-1 pl-3 text-xs text-mauve-ink hover:border-rose-deep hover:text-wine"><span className="num text-mauve">{i + 1}</span>{label}</a></li>
          ))}
        </ol>
      </nav>

      <div className="min-w-0 space-y-6">
        <header className="sheet relative overflow-hidden px-6 py-6 sm:px-8">
          <div className="absolute inset-y-0 left-0 w-1.5 bg-sage" aria-hidden />
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <p className="eyebrow flex items-center gap-2"><ScrollText className="h-3.5 w-3.5" /> Explainable audit report</p>
              <h2 className="mt-1 font-display text-3xl leading-tight text-wine">Loan-ledger reconciliation</h2>
              <p className="mt-1 text-sm text-mauve-ink">Contract <span className="mono-id text-ink">{r.contract_id}</span> · as of {formatDate(r.as_of_date)}</p>
            </div>
            <div className="text-right">
              <StatusBadge status={r.status} />
              <p className="mono-id mt-2 text-mauve-ink">{r.report_id}</p>
              <p className="text-xs text-mauve-ink">Generated {formatDateTime(r.generated_at)}</p>
              <p className="mono-id text-mauve-ink">Run {r.reconciliation_run_id}{r.is_latest_run ? ' · latest' : ' · superseded'}</p>
            </div>
          </div>
          <p className="mt-5 border-t border-hairline pt-3 text-xs leading-relaxed text-mauve-ink">{r.methodology_notice}</p>
        </header>

        <div className="no-print flex flex-wrap gap-2">
          <Button variant="primary" icon={<FileArchive className="h-4 w-4" />} loading={packMut.pending} disabled={!canWrite} onClick={downloadEvidencePack}>Download Evidence Pack (ZIP)</Button>
          <Button icon={<Download className="h-4 w-4" />} onClick={download}>Download report JSON</Button>
          <Button icon={<Printer className="h-4 w-4" />} onClick={() => window.print()}>Print / save as PDF</Button>
          <Button icon={<FilePlus2 className="h-4 w-4" />} loading={record.pending} onClick={recordEvent}>Record generation in audit trail</Button>
          <span className="self-center text-xs text-mauve-ink">ZIP packs MCA Rule 11(g) manifest, hash-chained edit log, report &amp; draft refund CSV.</span>
        </div>
        {Boolean(packMut.error) && (
          <p role="alert" className="no-print rounded border border-crit/30 bg-crit-bg px-3 py-2 text-xs text-crit">
            {describeError(packMut.error)}
          </p>
        )}

        <Block id="summary" n={1} title="Reconciliation summary">
          <div className="grid grid-cols-2 gap-x-6 gap-y-5 sm:grid-cols-3 2xl:grid-cols-6">
            <Stat label="Expected events" value={r.counts.total_expected_events ?? '—'} />
            <Stat label="Posted transactions" value={r.counts.total_posted_transactions ?? '—'} />
            <Stat label="Matched" value={r.counts.matched_count ?? '—'} tone="ok" />
            <Stat label="Unmatched expected" value={r.counts.unmatched_expected_count ?? '—'} tone={r.counts.unmatched_expected_count ? 'crit' : undefined} />
            <Stat label="Unmatched posted" value={r.counts.unmatched_posted_count ?? '—'} tone={r.counts.unmatched_posted_count ? 'crit' : undefined} />
            <Stat label="Discrepancies" value={r.counts.exception_count ?? '—'} tone={r.counts.exception_count ? 'warn' : 'ok'} />
          </div>
        </Block>

        <Block id="contract" n={2} title="Contract details">
          {c ? <ContractTerms c={c} /> : contract.loading ? <SkeletonRows rows={3} /> : <p className="text-sm text-mauve-ink">Contract details are unavailable. <Link className="underline" to={`/contracts/${encodeURIComponent(r.contract_id)}`}>Open contract</Link></p>}
        </Block>

        <Block id="policy" n={3} title="Calculation policy & reconciliation policy snapshot">
          <div className="grid gap-6 xl:grid-cols-2">
            <div><p className="eyebrow mb-2">Contract calculation policy <Badge tone="rose">v{r.policy_version}</Badge></p><KeyValue cols={1} items={kvs(r.contract_calculation_policy, ['amount_tolerance'], currency)} /></div>
            <div><p className="eyebrow mb-2">Reconciliation policy snapshot (this run)</p><KeyValue cols={1} items={kvs(r.reconciliation_policy_snapshot, ['amount_tolerance'], currency)} /></div>
          </div>
        </Block>

        <Block id="shadow" n={4} title="Shadow Ledger reference">
          <KeyValue cols={3} items={kvs(r.shadow_ledger_summary, ['emi_amount', 'total_expected_principal', 'total_expected_interest', 'total_expected_fees'], currency).map((i) => (i.k === 'Generated at' ? { ...i, v: formatDateTime(String(r.shadow_ledger_summary.generated_at)) } : i))} />
        </Block>

        <Block id="transactions" n={5} title="Matched & unmatched transactions" actions={<Link to="/reconciliation"><Button size="sm" variant="ghost">Open full matching view</Button></Link>}>
          <p className="mb-4 text-sm text-mauve-ink"><strong className="text-wine">{r.counts.matched_count}</strong> matched · <strong className="text-wine">{r.counts.unmatched_expected_count}</strong> expected items without a lender posting · <strong className="text-wine">{r.counts.unmatched_posted_count}</strong> lender postings with no expected event.</p>
          {run.loading ? <SkeletonRows rows={3} /> : (
            <div className="grid gap-6 xl:grid-cols-2">
              <div>
                <p className="eyebrow mb-2">Unmatched expected ({unmatchedExp.length})</p>
                <DataTable caption="Unmatched expected events" rows={unmatchedExp} rowKey={(m) => m.match_id} pageSize={8} emptyTitle="None" emptyBody="Every expected event was matched." columns={[
                  { key: 'id', header: 'Expected event', render: (m) => <span className="mono-id">{m.shadow_event_uid}</span> },
                  { key: 'st', header: 'Status', render: (m) => <Badge tone="crit">{humanize(m.match_status)}</Badge> },
                  { key: 'note', header: 'Note', hideBelow: 'md', render: (m) => <span className="line-clamp-2 text-xs text-mauve-ink">{m.notes}</span> },
                ]} />
              </div>
              <div>
                <p className="eyebrow mb-2">Unmatched posted ({unmatchedPos.length})</p>
                <DataTable caption="Unmatched posted transactions" rows={unmatchedPos} rowKey={(m) => m.match_id} pageSize={8} emptyTitle="None" emptyBody="Every lender posting was matched." columns={[
                  { key: 'id', header: 'Posted transaction', render: (m) => <span className="mono-id">{m.posted_transaction_uid}</span> },
                  { key: 'amt', header: 'Amount', align: 'right', render: (m) => <Money value={m.matched_amount} currency={currency} /> },
                  { key: 'note', header: 'Note', hideBelow: 'md', render: (m) => <span className="line-clamp-2 text-xs text-mauve-ink">{m.notes}</span> },
                ]} />
              </div>
            </div>
          )}
        </Block>

        <Block id="discrepancies" n={6} title="Detected discrepancies">
          <p className="mb-4 text-xs text-mauve-ink">{NEUTRAL_NOTICE}</p>
          {discrepancies.length > 0 && (
            <div className="mb-6 grid gap-6 lg:grid-cols-[16rem_minmax(0,1fr)]">
              <div className="h-40" role="img" aria-label={`Discrepancies by severity: ${sevData.map((d) => `${d.name} ${d.value}`).join(', ')}`}>
                <ResponsiveContainer width="100%" height="100%"><BarChart data={sevData} margin={{ top: 4, right: 4, bottom: 0, left: -20 }}><CartesianGrid stroke={CHART.grid} vertical={false} /><XAxis dataKey="name" {...axisProps} /><YAxis allowDecimals={false} {...axisProps} /><Tooltip /><Bar dataKey="value" radius={[3, 3, 0, 0]} isAnimationActive={false}>{sevData.map((d) => <Cell key={d.name} fill={d.sev === 'HIGH' ? CHART.crit : d.sev === 'MEDIUM' ? CHART.warn : d.sev === 'LOW' ? CHART.expected : CHART.neutral} />)}</Bar></BarChart></ResponsiveContainer>
              </div>
              <ul className="space-y-1.5 self-center text-xs">
                {typeData.map((t) => <li key={t.name} className="grid grid-cols-[minmax(0,13rem)_1fr_2rem] items-center gap-3"><span className="truncate text-wine">{t.name}</span><span className="h-2 rounded-sm bg-soft"><span className="block h-2 rounded-sm bg-rose-deep" style={{ width: `${(t.value / discrepancies.length) * 100}%` }} /></span><span className="num text-right">{t.value}</span></li>)}
              </ul>
            </div>
          )}
          <DataTable caption="Detected discrepancies" rows={discrepancies} rowKey={(e) => e.exception_id} pageSize={8} initialSort={{ key: 'impact', dir: 'desc' }} emptyTitle="No discrepancies detected" emptyBody="No variances were found for this run." columns={[
            { key: 'type', header: 'Exception', render: (e) => <div><p className="font-medium text-wine">{typeLabel(e.exception_type)}</p><p className="mono-id text-mauve">{e.exception_id}</p></div> },
            { key: 'sev', header: 'Severity', render: (e) => <SeverityBadge severity={e.severity} /> },
            { key: 'conf', header: 'Confidence', hideBelow: 'md', render: (e) => <ConfidenceBadge level={e.confidence_level} /> },
            { key: 'impact', header: 'Impact', align: 'right', compare: (a, b) => compareDecimal((a.difference_amount ?? '0').replace('-', ''), (b.difference_amount ?? '0').replace('-', '')), render: (e) => <Money value={e.difference_amount} currency={currency} signed variance /> },
            { key: 'why', header: 'Explanation', render: (e) => <p className="max-w-lg text-xs text-mauve-ink">{e.explanation}</p> },
          ]} />
        </Block>

        <Block id="balances" n={7} title="Closing balances">
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="rounded-md border border-hairline bg-soft p-4">
              <dl className="space-y-2 text-sm">
                <div className="flex justify-between gap-4"><dt className="text-mauve-ink">Expected closing balance</dt><dd><Money value={sb.expected_closing_balance} currency={currency} className="text-base" /></dd></div>
                <div className="flex justify-between gap-4"><dt className="text-mauve-ink">Reconstructed closing balance</dt><dd><Money value={sb.reconstructed_closing_balance} currency={currency} className="text-base" /></dd></div>
                <div className="rule-double flex items-baseline justify-between gap-4 py-2"><dt className="font-medium text-wine">Balance difference</dt><dd><Money value={sb.balance_difference} currency={currency} signed variance className="font-display text-xl" /></dd></div>
              </dl>
            </div>
            <dl className="grid content-start gap-x-8 sm:grid-cols-2">
              {([['Interest due', sb.interest_due], ['Fee due', sb.fee_due], ['Unapplied credit', sb.unapplied_credit], ['Advance instalment reserve', sb.advance_instalment_reserve], ['Unreconciled reversal debit', sb.unreconciled_reversal_debit], ['Unreconciled refund debit', sb.unreconciled_refund_debit]] as const).map(([k, v]) => (
                <div key={k} className="flex items-baseline justify-between gap-3 border-b border-hairline/70 py-1.5"><dt className="text-xs text-mauve-ink">{k}</dt><dd><Money value={v} currency={currency} className="text-sm" /></dd></div>
              ))}
            </dl>
          </div>
          <p className="mt-3 text-xs text-mauve-ink">Full chronological movement: <Link className="font-medium text-rose-deep underline" to="/reconciliation/timeline">Balance Timeline</Link> ({r.balance_timeline.length} points in this report).</p>
        </Block>

        <Block id="history" n={8} title="Calculation history">
          <p className="mb-3 text-xs text-mauve-ink">Every reconciliation run for this contract is preserved. Earlier runs are never overwritten.</p>
          <DataTable caption="Calculation history" rows={history} rowKey={(h) => h.run_id} initialSort={{ key: 'done', dir: 'desc' }} columns={[
            { key: 'id', header: 'Run', render: (h) => <span className={`mono-id ${h.run_id === r.reconciliation_run_id ? 'font-semibold text-wine' : ''}`}>{h.run_id}{h.run_id === r.reconciliation_run_id ? ' (this report)' : ''}</span> },
            { key: 'st', header: 'Status', render: (h) => <StatusBadge status={h.status} /> },
            { key: 'asof', header: 'As of', render: (h) => formatDate(h.as_of_date) },
            { key: 'exc', header: 'Discrepancies', align: 'right', render: (h) => <span className="num">{h.exception_count}</span> },
            { key: 'diff', header: 'Balance difference', align: 'right', render: (h) => <Money value={h.balance_difference} currency={currency} signed variance /> },
            { key: 'excess', header: 'Excess handling', hideBelow: 'lg', render: (h) => humanize(h.excess_payment_handling) },
            { key: 'done', header: 'Completed', hideBelow: 'md', compare: (a, b) => a.completed_at.localeCompare(b.completed_at), render: (h) => <span className="whitespace-nowrap text-xs">{formatDateTime(h.completed_at)}</span> },
          ]} />
        </Block>

        <Block id="evidence" n={9} title="Evidence references">
          <DataTable caption="Evidence references" rows={discrepancies} rowKey={(e) => e.exception_id} pageSize={10} emptyTitle="No evidence to reference" emptyBody="No discrepancies were raised, so no supporting references exist." columns={[
            { key: 'exc', header: 'Discrepancy', render: (e) => <span className="mono-id">{e.exception_id}</span> },
            { key: 'src', header: 'Source file · row', render: (e) => e.evidence.posted_transaction ? <span className="mono-id">{e.evidence.posted_transaction.source_file}#{e.evidence.posted_transaction.source_row_number}</span> : <span className="text-mauve">—</span> },
            { key: 'txn', header: 'Transaction', hideBelow: 'md', render: (e) => <span className="mono-id">{e.posted_transaction_uid ?? '—'}</span> },
            { key: 'sl', header: 'Shadow Ledger ref', hideBelow: 'md', render: (e) => <span className="mono-id">{e.evidence.shadow_event?.schedule_reference ?? '—'}</span> },
            { key: 'bp', header: 'Balance point', hideBelow: 'lg', render: (e) => <span className="num">{(e.evidence.balance_point_references ?? []).map((b) => `#${b.sequence_number}`).join(', ') || '—'}</span> },
            { key: 'm', header: 'Match', hideBelow: 'lg', render: (e) => <span className="mono-id">{e.evidence.match_id ?? '—'}</span> },
          ]} />
        </Block>

        <div className="no-print">
          <FaultDebuggerPanel loanId={r.contract_id} currency={currency} />
        </div>

        <Block id="decisions" n={10} title="Reviewer decisions">
          <DecisionSummary report={r} />
          <div className="mt-5 grid gap-6 xl:grid-cols-2">
            <div><p className="eyebrow mb-3">Decision history (append-only)</p><DecisionList decisions={r.reviewer_decisions} /></div>
            <div className="no-print"><p className="eyebrow mb-3">Record a run-level decision</p><DecisionForm key={dlg} runId={runId} onRecorded={() => { setDlg((n) => n + 1); report.reload(); reloadRuns() }} /></div>
          </div>
        </Block>

        <Block id="trail" n={11} title="Audit trail">
          <ol className="space-y-3 border-l border-rose/50 pl-5">
            {r.audit_trail.map((a) => (
              <li key={a.audit_id} className="relative">
                <span className="absolute -left-[1.62rem] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-paper bg-sage" aria-hidden />
                <p className="flex flex-wrap items-center gap-2 text-xs"><Badge tone={a.stage === 'REVIEWER_DECISION' ? 'rose' : 'neutral'}>{humanize(a.stage)}</Badge><span className="text-mauve-ink">{formatDateTime(a.created_at)}</span><span className="mono-id text-mauve">{a.audit_id}</span></p>
                <p className="mt-0.5 text-sm text-ink">{a.message}</p>
              </li>
            ))}
          </ol>
        </Block>
      </div>
    </div>
  )
}

function DecisionSummary({ report }: { report: AuditReport }) {
  const latest = new Map<string, (typeof report.reviewer_decisions)[number]>()
  report.reviewer_decisions.forEach((d) => latest.set(d.exception_id ?? '__run__', d))
  if (latest.size === 0) return null
  return (
    <div className="flex flex-wrap gap-2 text-xs">
      <span className="text-mauve-ink">Current disposition:</span>
      {[...latest.entries()].map(([k, d]) => <span key={k} className="inline-flex items-center gap-1.5"><span className="mono-id text-mauve-ink">{k === '__run__' ? 'run' : k}</span><DecisionBadge status={d.decision_status} /></span>)}
    </div>
  )
}

export default function AuditReports() {
  const { runs } = useWorkspace()
  return (
    <>
      <PageHeader folio="07" title="Audit Reports" lede={`A structured, evidence-backed record of the reconciliation: policy, calculation history, every discrepancy and the decisions taken on it.${runs.length ? '' : ''}`} />
      <RequireRun>{(runId) => <Body key={runId} runId={runId} />}</RequireRun>
    </>
  )
}
