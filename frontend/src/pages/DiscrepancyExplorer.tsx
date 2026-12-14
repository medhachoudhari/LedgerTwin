import { useMemo, useState } from 'react'
import { PageHeader } from '../components/layout/PageHeader'
import { RequireRun } from '../components/layout/Guards'
import { Badge, Button, ErrorState, FilterSelect, Panel, SearchInput, SkeletonRows } from '../components/common/ui'
import { DataTable, type Column } from '../components/common/DataTable'
import { Drawer } from '../components/common/Overlays'
import { Money } from '../components/common/Money'
import { ConfidenceBadge, SeverityBadge } from '../components/common/badges'
import { DecisionBadge } from '../components/audit/ReviewerDecisions'
import { ExceptionDetail } from '../components/discrepancies/ExceptionDetail'
import { useWorkspace } from '../context/WorkspaceContext'
import { useAsync } from '../hooks/useAsync'
import { api } from '../services/api'
import { compareDecimal } from '../utils/decimal'
import { NEUTRAL_NOTICE, TYPE_HELP, typeLabel } from '../utils/exceptionCopy'
import { formatDate, humanize } from '../utils/format'
import type { ExceptionSeverity, ExceptionType, ReconciliationException, ReviewerDecision } from '../types/api'

const SEV_RANK: Record<ExceptionSeverity, number> = { HIGH: 3, MEDIUM: 2, LOW: 1, INFO: 0 }
const abs = (v?: string | null) => (v ?? '0').replace(/^-/, '')

function Body({ runId, contractId }: { runId: string; contractId: string }) {
  const { activeContract } = useWorkspace()
  const currency = activeContract?.currency ?? 'INR'
  const run = useAsync((s) => api.getReconciliationRun(runId, { signal: s }), [runId])
  const decs = useAsync((s) => api.listReviewerDecisions(runId, { signal: s }), [runId])
  const [type, setType] = useState('')
  const [sev, setSev] = useState('')
  const [conf, setConf] = useState('')
  const [rev, setRev] = useState('')
  const [q, setQ] = useState('')
  const [sel, setSel] = useState<string | null>(null)

  const all = run.data?.exceptions ?? []
  const decisions = decs.data?.decisions ?? []
  const reviewedIds = useMemo(() => new Set(decisions.map((d) => d.exception_id).filter(Boolean) as string[]), [decisions])
  const latestByExc = useMemo(() => {
    const m = new Map<string, ReviewerDecision>()
    decisions.forEach((d) => d.exception_id && m.set(d.exception_id, d))
    return m
  }, [decisions])

  const rows = useMemo(() => {
    const ql = q.trim().toLowerCase()
    return all.filter(
      (e) =>
        (!type || e.exception_type === type) &&
        (!sev || e.severity === sev) &&
        (!conf || (e.confidence_level ?? '') === conf) &&
        (!rev || (rev === 'reviewed' ? reviewedIds.has(e.exception_id) : !reviewedIds.has(e.exception_id))) &&
        (!ql || `${e.exception_id} ${e.explanation} ${e.evidence.posted_transaction?.external_reference ?? ''} ${e.evidence.shadow_event?.schedule_reference ?? ''} ${e.evidence.posted_transaction?.source_file ?? ''}`.toLowerCase().includes(ql)),
    )
  }, [all, type, sev, conf, rev, q, reviewedIds])

  const typeCounts = useMemo(() => {
    const m = new Map<string, number>()
    all.forEach((e) => m.set(e.exception_type, (m.get(e.exception_type) ?? 0) + 1))
    return [...m.entries()].sort((a, b) => b[1] - a[1])
  }, [all])
  const sevCounts = useMemo(() => {
    const m: Record<string, number> = { HIGH: 0, MEDIUM: 0, LOW: 0, INFO: 0 }
    all.forEach((e) => (m[e.severity] = (m[e.severity] ?? 0) + 1))
    return m
  }, [all])

  const cols: Column<ReconciliationException>[] = [
    { key: 'type', header: 'Exception', compare: (a, b) => typeLabel(a.exception_type).localeCompare(typeLabel(b.exception_type)), render: (e) => (
      <div className="min-w-[10rem]"><p className="font-medium text-wine">{typeLabel(e.exception_type)}</p><p className="mono-id text-mauve">{e.exception_id}</p></div>
    ) },
    { key: 'sev', header: 'Severity', compare: (a, b) => SEV_RANK[a.severity] - SEV_RANK[b.severity], render: (e) => <SeverityBadge severity={e.severity} /> },
    { key: 'conf', header: 'Confidence', hideBelow: 'md', render: (e) => <ConfidenceBadge level={e.confidence_level} /> },
    { key: 'impact', header: 'Financial impact', align: 'right', compare: (a, b) => compareDecimal(abs(a.difference_amount), abs(b.difference_amount)), render: (e) => <Money value={e.difference_amount} currency={currency} signed variance className="font-medium" /> },
    { key: 'date', header: 'Date', hideBelow: 'sm', compare: (a, b) => (a.expected_date ?? a.actual_date ?? '').localeCompare(b.expected_date ?? b.actual_date ?? ''), render: (e) => <span className="whitespace-nowrap text-xs">{formatDate(e.expected_date ?? e.actual_date)}</span> },
    { key: 'why', header: 'Explanation', hideBelow: 'lg', render: (e) => <p className="line-clamp-2 max-w-md text-xs text-mauve-ink">{e.explanation}</p> },
    { key: 'rev', header: 'Review', hideBelow: 'md', render: (e) => { const d = latestByExc.get(e.exception_id); return d ? <DecisionBadge status={d.decision_status} /> : <Badge>Unreviewed</Badge> } },
  ]

  const selected = all.find((e) => e.exception_id === sel)
  const filtersOn = type || sev || conf || rev || q

  return (
    <div className="space-y-6">
      <p className="rounded-md border border-hairline bg-soft/40 px-4 py-2.5 text-xs leading-relaxed text-mauve-ink">{NEUTRAL_NOTICE}</p>
      {run.loading && <SkeletonRows rows={6} />}
      {run.error != null && <ErrorState error={run.error} onRetry={run.reload} />}
      {run.data && (
        <>
          <div className="grid gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
            <Panel eyebrow="Breakdown" title="By severity" bodyClassName="space-y-2">
              {(['HIGH', 'MEDIUM', 'LOW', 'INFO'] as const).map((s) => (
                <button key={s} onClick={() => setSev(sev === s ? '' : s)} className={`flex w-full items-center justify-between rounded-md border px-3 py-2 ${sev === s ? 'border-rose bg-soft/70' : 'border-hairline hover:bg-soft/40'}`} aria-pressed={sev === s}>
                  <SeverityBadge severity={s} /><span className="num font-display text-xl text-wine">{sevCounts[s]}</span>
                </button>
              ))}
            </Panel>
            <Panel eyebrow="Breakdown" title="By category" bodyClassName="!pt-3">
              {typeCounts.length === 0 ? <p className="text-sm text-mauve-ink">No discrepancies were detected in this run.</p> : (
                <ul className="space-y-1.5">
                  {typeCounts.map(([t, n]) => (
                    <li key={t}>
                      <button onClick={() => setType(type === t ? '' : t)} aria-pressed={type === t} className={`group grid w-full grid-cols-[minmax(0,12rem)_1fr_2rem] items-center gap-3 rounded px-1.5 py-1 text-left text-xs ${type === t ? 'bg-soft/70' : 'hover:bg-soft/40'}`} title={TYPE_HELP[t as ExceptionType]?.meaning}>
                        <span className="truncate text-wine">{typeLabel(t)}</span>
                        <span className="h-2 rounded-sm bg-soft"><span className="block h-2 rounded-sm bg-rose-deep" style={{ width: `${(n / all.length) * 100}%` }} /></span>
                        <span className="num text-right">{n}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>

          <Panel eyebrow="Investigation" title="Discrepancies" bodyClassName="space-y-4 !px-4 sm:!px-5">
            <div className="flex flex-wrap items-center gap-2">
              <FilterSelect label="Filter by exception type" value={type} onChange={setType} allLabel="All categories" options={Object.keys(TYPE_HELP).map((t) => ({ value: t, label: typeLabel(t) }))} />
              <FilterSelect label="Filter by severity" value={sev} onChange={setSev} allLabel="All severities" options={['HIGH', 'MEDIUM', 'LOW', 'INFO'].map((v) => ({ value: v, label: humanize(v) }))} />
              <FilterSelect label="Filter by confidence" value={conf} onChange={setConf} allLabel="Any confidence" options={['EXACT', 'HIGH', 'MEDIUM', 'LOW', 'NONE'].map((v) => ({ value: v, label: humanize(v) }))} />
              <FilterSelect label="Filter by review state" value={rev} onChange={setRev} allLabel="Reviewed or not" options={[{ value: 'reviewed', label: 'Reviewed' }, { value: 'open', label: 'Unreviewed' }]} />
              <SearchInput value={q} onChange={setQ} placeholder="Search explanation, reference, file…" />
              {filtersOn && <Button size="sm" variant="ghost" onClick={() => { setType(''); setSev(''); setConf(''); setRev(''); setQ('') }}>Clear</Button>}
              <span className="num ml-auto text-xs text-mauve-ink">{rows.length} of {all.length}</span>
            </div>
            <DataTable
              caption="Reconciliation discrepancies"
              rows={rows}
              rowKey={(e) => e.exception_id}
              columns={cols}
              onRowClick={(e) => setSel(e.exception_id)}
              selectedKey={sel}
              initialSort={{ key: 'sev', dir: 'desc' }}
              emptyTitle={all.length === 0 ? 'No discrepancies' : 'No discrepancies match these filters'}
              emptyBody={all.length === 0 ? 'This run found no variances between the expected ledger and the lender statement.' : 'Clear a filter to see more.'}
            />
          </Panel>
        </>
      )}

      <Drawer
        open={!!selected}
        onClose={() => setSel(null)}
        title={selected ? typeLabel(selected.exception_type) : ''}
        subtitle={<>Run <span className="mono-id">{runId}</span> · contract <span className="mono-id">{contractId}</span></>}
      >
        {selected && run.data && (
          <ExceptionDetail
            key={selected.exception_id}
            ex={selected}
            runId={runId}
            currency={currency}
            policyVersion={run.data.policy_version}
            decisions={decisions}
            onRecorded={() => decs.reload()}
          />
        )}
      </Drawer>
    </div>
  )
}

export default function DiscrepancyExplorer() {
  return (
    <>
      <PageHeader folio="06" title="Discrepancy Explorer" lede="Every variance between the expected ledger and the lender’s records, with the evidence needed to understand — and decide on — each one." />
      <RequireRun>{(runId, contractId) => <Body key={runId} runId={runId} contractId={contractId} />}</RequireRun>
    </>
  )
}
