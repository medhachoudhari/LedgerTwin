import { useMemo, useState } from 'react'
import { Fingerprint, Layers, RefreshCw } from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { RequireContract } from '../components/layout/Guards'
import { Badge, Button, EmptyState, ErrorState, FilterSelect, Panel, SearchInput, SkeletonRows, Stat } from '../components/common/ui'
import { DataTable, type Column } from '../components/common/DataTable'
import { useConfirm } from '../components/common/Overlays'
import { Money } from '../components/common/Money'
import { useToast } from '../context/ToastContext'
import { useWorkspace } from '../context/WorkspaceContext'
import { useAuth } from '../context/AuthContext'
import { useAsync } from '../hooks/useAsync'
import { useMutation } from '../hooks/useMutation'
import { api } from '../services/api'
import { ApiError, describeError } from '../services/http'
import type { ShadowLedgerEvent, ShadowLedgerRunSummary } from '../types/api'
import { compareDecimal } from '../utils/decimal'
import { formatDate, formatDateTime, humanize } from '../utils/format'

const TYPE_TONE = { DISBURSEMENT: 'wine', CONTRACTUAL_FEE: 'rose', SCHEDULED_EMI: 'neutral' } as const

function eventColumns(): Column<ShadowLedgerEvent>[] {
  const dec = (f: (e: ShadowLedgerEvent) => string | null | undefined) => (a: ShadowLedgerEvent, b: ShadowLedgerEvent) => compareDecimal(f(a) ?? '0', f(b) ?? '0')
  return [
    { key: 'seq', header: '#', compare: (a, b) => a.event_sequence - b.event_sequence, render: (e) => <span className="num text-mauve-ink">{e.event_sequence}</span> },
    { key: 'date', header: 'Due date', compare: (a, b) => a.event_date.localeCompare(b.event_date) || a.event_sequence - b.event_sequence, render: (e) => <span className="whitespace-nowrap">{formatDate(e.event_date)}</span> },
    { key: 'type', header: 'Event', render: (e) => (
      <div>
        <Badge tone={TYPE_TONE[e.event_type]}>{humanize(e.event_type)}</Badge>
        {e.instalment_number != null && <span className="num ml-2 text-xs text-mauve-ink">Instalment {e.instalment_number}</span>}
        {e.fee_code && <span className="mono-id ml-2 text-mauve-ink">{e.fee_code}</span>}
      </div>
    ) },
    { key: 'amt', header: 'Expected amount', align: 'right', compare: dec((e) => e.expected_amount), render: (e) => <Money value={e.expected_amount} currency={e.currency} className="font-medium" /> },
    { key: 'prin', header: 'Principal', align: 'right', hideBelow: 'md', compare: dec((e) => e.principal_component), render: (e) => <Money value={e.principal_component} currency={e.currency} /> },
    { key: 'int', header: 'Interest', align: 'right', hideBelow: 'md', compare: dec((e) => e.interest_component), render: (e) => <Money value={e.interest_component} currency={e.currency} /> },
    { key: 'open', header: 'Opening bal.', align: 'right', hideBelow: 'lg', compare: dec((e) => e.opening_principal_balance), render: (e) => <Money value={e.opening_principal_balance} currency={e.currency} /> },
    { key: 'close', header: 'Closing bal.', align: 'right', compare: dec((e) => e.closing_principal_balance), render: (e) => <Money value={e.closing_principal_balance} currency={e.currency} /> },
    { key: 'round', header: 'Rounding adj.', align: 'right', hideBelow: 'lg', render: (e) => <Money value={e.rounding_adjustment} currency={e.currency} variance signed /> },
    { key: 'ref', header: 'Schedule ref.', hideBelow: 'lg', render: (e) => <span className="mono-id">{e.schedule_reference}</span> },
  ]
}

function RunBody({ contractId }: { contractId: string }) {
  const confirm = useConfirm()
  const toast = useToast()
  const { activeContract } = useWorkspace()
  const { canWrite } = useAuth()
  const [picked, setPicked] = useState<string | null>(null)
  const [type, setType] = useState('')
  const [q, setQ] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')

  const runs = useAsync(async (s) => {
    try {
      return await api.listShadowLedgerRuns(contractId, { signal: s })
    } catch (e) {
      if (e instanceof ApiError && e.isNotFound) return { contract_id: contractId, total_runs: 0, runs: [] as ShadowLedgerRunSummary[] }
      throw e
    }
  }, [contractId])
  const runList = runs.data?.runs ?? []
  const selectedId = picked && runList.some((r) => r.run_id === picked) ? picked : runList.find((r) => r.is_latest)?.run_id ?? runList[0]?.run_id
  const ledger = useAsync((s) => api.getShadowLedgerRun(selectedId!, { signal: s }), [selectedId], !!selectedId)

  const gen = useMutation((signal) => api.generateShadowLedger(contractId, { signal }))
  const generate = async () => {
    const ok = await confirm({
      title: 'Generate a new Shadow Ledger run?',
      body: (
        <>
          <p>LedgerTwin will independently reconstruct the expected ledger from the contract terms and policy alone. It does not use any lender statement.</p>
          <p className="mt-2">Runs are immutable snapshots: earlier runs are preserved, and the new run becomes the latest.</p>
        </>
      ),
      confirmLabel: 'Generate',
    })
    if (!ok) return
    const r = await gen.run()
    if (r) {
      toast.success('Shadow Ledger generated', `${r.total_events} expected events · ${r.run_id}`)
      setPicked(r.run_id)
      ledger.setData(r)
      runs.reload()
    }
  }

  const events = useMemo(() => {
    const ql = q.trim().toLowerCase()
    return (ledger.data?.events ?? []).filter(
      (e) =>
        (!type || e.event_type === type) &&
        (!from || e.event_date >= from) &&
        (!to || e.event_date <= to) &&
        (!ql || `${e.schedule_reference} ${e.description} ${e.fee_code ?? ''} ${e.instalment_number ?? ''}`.toLowerCase().includes(ql)),
    )
  }, [ledger.data, type, q, from, to])
  const cols = useMemo(eventColumns, [])
  const d = ledger.data
  const cur = activeContract?.currency

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-hairline bg-sheet px-4 py-3">
        <p className="max-w-2xl text-sm text-mauve-ink">
          <Layers className="mr-1.5 inline h-4 w-4 text-rose-deep" aria-hidden />
          The Shadow Ledger is what <em>should</em> have happened under the contract — built without looking at the lender’s records.
        </p>
        <Button variant="primary" icon={<RefreshCw className="h-4 w-4" />} loading={gen.pending} onClick={generate} disabled={!canWrite} title={canWrite ? undefined : 'Your role is read-only'}>
          {runList.length ? 'Generate new run' : 'Generate Shadow Ledger'}
        </Button>
      </div>
      {gen.error != null && <div role="alert" className="rounded-md border border-crit/30 bg-crit-bg px-3 py-2 text-sm text-crit">{describeError(gen.error)}</div>}

      {runs.loading ? <SkeletonRows rows={5} /> : runs.error != null ? <ErrorState error={runs.error} onRetry={runs.reload} /> : runList.length === 0 ? (
        <Panel><EmptyState icon={<Layers className="h-5 w-5" />} title="No Shadow Ledger yet" body="Generate one to see every expected disbursement, instalment, interest and principal split, and contractual fee." /></Panel>
      ) : (
        <div className="grid gap-6 xl:grid-cols-[17rem_minmax(0,1fr)]">
          <Panel eyebrow="History" title="Runs" bodyClassName="!p-2">
            <ul className="space-y-1" aria-label="Shadow Ledger runs">
              {runList.map((r) => {
                const on = r.run_id === selectedId
                return (
                  <li key={r.run_id}>
                    <button onClick={() => setPicked(r.run_id)} aria-current={on} className={`w-full rounded-md border px-3 py-2 text-left transition-colors ${on ? 'border-rose bg-soft/70' : 'border-transparent hover:bg-soft/40'}`}>
                      <span className="flex items-center justify-between gap-2">
                        <span className="mono-id font-medium text-wine">{r.run_id}</span>
                        {r.is_latest && <Badge tone="ok">Latest</Badge>}
                      </span>
                      <span className="mt-0.5 block text-xs text-mauve-ink">{formatDateTime(r.generated_at)}</span>
                      <span className="num block text-xs text-mauve-ink">{r.total_events} events · policy v{r.policy_version}</span>
                    </button>
                  </li>
                )
              })}
            </ul>
          </Panel>

          <div className="min-w-0 space-y-6">
            {ledger.loading && <SkeletonRows rows={6} />}
            {ledger.error != null && <ErrorState error={ledger.error} onRetry={ledger.reload} />}
            {d && (
              <>
                <Panel eyebrow="Run summary" title={<span className="mono-id text-base">{d.run_id}</span>} actions={<Badge tone="ok" dot>{humanize(d.generation_status)}</Badge>} bodyClassName="space-y-5">
                  <div className="grid grid-cols-2 gap-5 md:grid-cols-3 xl:grid-cols-5">
                    <Stat label="Monthly EMI" value={<Money value={d.emi_amount} currency={cur} />} />
                    <Stat label="Total principal" value={<Money value={d.total_expected_principal} currency={cur} />} />
                    <Stat label="Total interest" value={<Money value={d.total_expected_interest} currency={cur} />} />
                    <Stat label="Contract fees" value={<Money value={d.total_expected_fees} currency={cur} />} />
                    <Stat label="Total payable" value={<Money value={d.total_expected_payable} currency={cur} />} sub={<>Final instalment adj. <Money value={d.final_instalment_adjustment} currency={cur} signed /></>} />
                  </div>
                  <div className="flex flex-wrap items-center gap-x-6 gap-y-2 border-t border-hairline pt-3 text-xs text-mauve-ink">
                    <span className="inline-flex items-center gap-1.5" title="SHA-256 of the contract snapshot this run was built from"><Fingerprint className="h-3.5 w-3.5" /> Snapshot <span className="mono-id text-ink">{d.contract_snapshot_hash.slice(0, 16)}…</span></span>
                    <span>Policy v{d.policy_version}</span>
                    {d.schedule_run_id != null && <span>Schedule run #{d.schedule_run_id}</span>}
                    <span>Generated {formatDateTime(d.generated_at)}</span>
                  </div>
                  <details className="text-xs">
                    <summary className="cursor-pointer text-rose-deep hover:underline">Contract snapshot used for this run</summary>
                    <pre className="mono-id mt-2 max-h-56 overflow-auto rounded bg-soft/50 p-3 text-ink">{JSON.stringify(d.contract_snapshot, null, 2)}</pre>
                  </details>
                </Panel>

                <Panel eyebrow="Expected events" title="Expected ledger" bodyClassName="space-y-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <FilterSelect label="Filter by event type" value={type} onChange={setType} allLabel="All event types" options={['DISBURSEMENT', 'SCHEDULED_EMI', 'CONTRACTUAL_FEE'].map((v) => ({ value: v, label: humanize(v) }))} />
                    <label className="flex items-center gap-1.5 text-xs text-mauve-ink">From <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} className="h-9 rounded-md border border-hairline bg-soft px-2 text-xs" aria-label="From date" /></label>
                    <label className="flex items-center gap-1.5 text-xs text-mauve-ink">To <input type="date" value={to} onChange={(e) => setTo(e.target.value)} className="h-9 rounded-md border border-hairline bg-soft px-2 text-xs" aria-label="To date" /></label>
                    <SearchInput value={q} onChange={setQ} placeholder="Search reference or description…" />
                    {(type || q || from || to) && <Button size="sm" variant="ghost" onClick={() => { setType(''); setQ(''); setFrom(''); setTo('') }}>Clear</Button>}
                    <span className="num ml-auto text-xs text-mauve-ink">{events.length} of {d.events.length} events</span>
                  </div>
                  <DataTable
                    caption="Shadow Ledger expected events"
                    rows={events}
                    rowKey={(e) => e.event_id}
                    columns={cols}
                    pageSize={18}
                    initialSort={{ key: 'date', dir: 'asc' }}
                    emptyTitle="No events match these filters"
                    emptyBody="Clear the filters to see all expected events."
                  />
                </Panel>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

export default function ShadowLedgerPage() {
  return (
    <>
      <PageHeader folio="04" title="Shadow Ledger" lede="The independently reconstructed expected loan ledger — disbursement, instalments split into interest and principal, contractual fees, and the running principal balance." />
      <RequireContract>{(id) => <RunBody key={id} contractId={id} />}</RequireContract>
    </>
  )
}
