import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { ArrowRight, CheckCircle2, Circle } from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { Button, EmptyState, ErrorState, Panel, Skeleton, Stat, Unavailable } from '../components/common/ui'
import { DataTable } from '../components/common/DataTable'
import { Money } from '../components/common/Money'
import { SeverityBadge, StatusBadge } from '../components/common/badges'
import { ChartTooltipShell, CHART, axisProps, dateTick, moneyTick } from '../components/common/chartTheme'
import { useWorkspace } from '../context/WorkspaceContext'
import { useAsync } from '../hooks/useAsync'
import { api } from '../services/api'
import { ApiError, isAbortError } from '../services/http'
import { sumDecimals, toChartNumber } from '../utils/decimal'
import { typeLabel } from '../utils/exceptionCopy'
import { formatAmount, formatDate, formatDateTime } from '../utils/format'
import type { ReconciliationException, ReconciliationRun, ReconciliationRunSummary } from '../types/api'

interface Portfolio {
  runs: ReconciliationRunSummary[]
  latest: ReconciliationRun[]
}
const SEV_RANK = { HIGH: 3, MEDIUM: 2, LOW: 1, INFO: 0 } as const

function usePortfolio(ids: string[]) {
  const key = ids.join('|')
  const [state, setState] = useState<{ data?: Portfolio; loading: boolean; error?: unknown }>({ loading: ids.length > 0 })
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (ids.length === 0) {
      setState({ loading: false, data: { runs: [], latest: [] } })
      return
    }
    const ctrl = new AbortController()
    setState((s) => ({ ...s, loading: true }))
    ;(async () => {
      const lists = await Promise.all(ids.map((id) => api.listReconciliationRuns(id, { signal: ctrl.signal })))
      const runs = lists.flatMap((l) => l.runs)
      const latest = await Promise.all(
        lists
          .filter((l) => l.runs.length > 0)
          .map((l) => api.getReconciliationRun((l.runs.find((r) => r.is_latest) ?? l.runs[0]!).run_id, { signal: ctrl.signal }).catch((e) => { if (isAbortError(e) || (e instanceof ApiError && e.isNotFound)) return null; throw e })),
      )
      return { runs, latest: latest.filter((x): x is ReconciliationRun => !!x) }
    })()
      .then((data) => !ctrl.signal.aborted && setState({ data, loading: false }))
      .catch((error) => !isAbortError(error) && !ctrl.signal.aborted && setState({ loading: false, error }))
    return () => ctrl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, tick])
  return { ...state, reload: () => setTick((t) => t + 1) }
}

const STEPS = [
  ['Register the contract', 'Explicit terms and calculation policy', '/contracts'],
  ['Generate the Shadow Ledger', 'What should have happened, from the contract alone', '/shadow-ledger'],
  ['Import the lender statement', 'What the lender says happened', '/import'],
  ['Reconcile', 'Match, rebuild balances, classify variances', '/reconciliation'],
  ['Explain & review', 'Evidence-backed report and decisions', '/audit'],
] as const

function Readiness({ contractId, hasRun }: { contractId: string; hasRun: boolean }) {
  const r = useAsync(async (signal) => {
    const [sl, tx] = await Promise.all([
      api.listShadowLedgerRuns(contractId, { signal }).catch((e) => { if (e instanceof ApiError && e.isNotFound) return { total_runs: 0 }; throw e }),
      api.listTransactions(contractId, {}, { signal }),
    ])
    return { shadow: sl.total_runs, tx: tx.total_count }
  }, [contractId])
  const done = [true, (r.data?.shadow ?? 0) > 0, (r.data?.tx ?? 0) > 0, hasRun, hasRun]
  return (
    <Panel eyebrow="Workflow" title={<>Working contract <span className="mono-id text-base text-rose-deep">{contractId}</span></>}>
      <ol className="grid gap-3 md:grid-cols-5">
        {STEPS.map(([t, d, to], i) => (
          <li key={t}>
            <Link to={to} className="group block h-full rounded-md border border-hairline bg-white/70 p-3 transition-colors hover:border-rose">
              <span className="flex items-center gap-2 text-xs">
                {r.loading && i > 0 && i < 3 ? <Circle className="h-4 w-4 text-mauve" /> : done[i] ? <CheckCircle2 className="h-4 w-4 text-ok" aria-label="Done" /> : <Circle className="h-4 w-4 text-mauve" aria-label="Not done" />}
                <span className="font-mono text-mauve-ink">{String(i + 1).padStart(2, '0')}</span>
              </span>
              <span className="mt-2 block text-sm font-medium text-wine">{t}</span>
              <span className="mt-0.5 block text-xs text-mauve-ink">{i === 1 && r.data ? `${r.data.shadow} run${r.data.shadow === 1 ? '' : 's'}` : i === 2 && r.data ? `${r.data.tx} transaction${r.data.tx === 1 ? '' : 's'}` : d}</span>
            </Link>
          </li>
        ))}
      </ol>
    </Panel>
  )
}

export default function Dashboard() {
  const { contracts, contractsLoading, activeContract, runs: activeRuns } = useWorkspace()
  const ids = useMemo(() => contracts.map((c) => c.contract_id), [contracts])
  const pf = usePortfolio(ids)
  const currency = activeContract?.currency ?? 'INR'

  if (!contractsLoading && contracts.length === 0) {
    return (
      <>
        <PageHeader folio="01" title="Dashboard" lede="LedgerTwin independently reconstructs a loan ledger from its contract, compares it with the lender’s statement, detects discrepancies, and explains each one with evidence." />
        <Panel>
          <EmptyState title="No contracts yet" body="Start by registering a loan contract (or opening one by ID). Every metric on this dashboard is read from the backend for the contracts you work with." action={<Link to="/contracts"><Button variant="primary" icon={<ArrowRight className="h-4 w-4" />}>Go to Loan Contracts</Button></Link>} />
        </Panel>
        <ol className="mt-6 grid gap-3 md:grid-cols-5">
          {STEPS.map(([t, d], i) => <li key={t} className="rounded-md border border-hairline bg-sheet p-4"><span className="font-mono text-xs text-rose-deep">{String(i + 1).padStart(2, '0')}</span><p className="mt-1 text-sm font-medium text-wine">{t}</p><p className="text-xs text-mauve-ink">{d}</p></li>)}
        </ol>
      </>
    )
  }

  const runs = pf.data?.runs ?? []
  const clean = runs.filter((r) => r.status === 'RECONCILED_CLEAN').length
  const withEx = runs.filter((r) => r.status === 'RECONCILED_WITH_EXCEPTIONS').length
  const failed = runs.filter((r) => r.status === 'FAILED').length
  const principal = contracts.length ? sumDecimals(contracts.map((c) => c.principal_amount)) : null
  const mixedCurrency = new Set(contracts.map((c) => c.currency)).size > 1
  const recent = [...runs].sort((a, b) => b.completed_at.localeCompare(a.completed_at)).slice(0, 7)
  const dist = [
    { name: 'Clean', value: clean, color: CHART.ok },
    { name: 'With exceptions', value: withEx, color: CHART.warn },
    { name: 'Failed', value: failed, color: CHART.crit },
  ].filter((d) => d.value > 0)
  const recentEx = useMemo(() => {
    const all: Array<ReconciliationException & { contract: string; run: string; cur: string }> = []
    pf.data?.latest.forEach((r) => {
      const cur = contracts.find((c) => c.contract_id === r.contract_id)?.currency ?? 'INR'
      r.exceptions.forEach((e) => all.push({ ...e, contract: r.contract_id, run: r.run_id, cur }))
    })
    return all.sort((a, b) => SEV_RANK[b.severity] - SEV_RANK[a.severity]).slice(0, 8)
  }, [pf.data, contracts])

  const trend = useMemo(
    () => [...activeRuns].sort((a, b) => a.completed_at.localeCompare(b.completed_at)).map((r, i) => ({ ...r, n: i + 1, diff: toChartNumber(r.balance_difference) })),
    [activeRuns],
  )

  return (
    <>
      <PageHeader folio="01" title="Dashboard" lede="Independent loan-ledger reconstruction, discrepancy detection and explainable audit — at a glance. Figures are read from the backend for the contracts registered in this browser." />

      {pf.error != null ? <Panel><ErrorState error={pf.error} onRetry={pf.reload} /></Panel> : (
        <div className="space-y-6">
          <Panel bodyClassName="grid grid-cols-2 gap-x-6 gap-y-6 lg:grid-cols-5">
            <Stat label="Loan contracts" value={contractsLoading ? <Skeleton className="h-7 w-10" /> : contracts.length} sub="registered in this browser" />
            <Stat label="Principal under analysis" value={principal == null ? <Unavailable reason="No contracts" /> : mixedCurrency ? <Unavailable reason="Contracts use different currencies" /> : <Money value={principal} currency={currency} />} sub={mixedCurrency ? 'mixed currencies' : 'exact sum of contract principals'} />
            <Stat label="Reconciliations" value={pf.loading ? <Skeleton className="h-7 w-10" /> : runs.length} sub="all runs, all contracts" />
            <Stat label="Clean" value={pf.loading ? <Skeleton className="h-7 w-10" /> : clean} tone="ok" sub="no discrepancies" />
            <Stat label="With discrepancies" value={pf.loading ? <Skeleton className="h-7 w-10" /> : withEx} tone={withEx ? 'warn' : undefined} sub="need human review" />
          </Panel>

          {activeContract && <Readiness contractId={activeContract.contract_id} hasRun={activeRuns.length > 0} />}

          <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
            <Panel eyebrow="Trend" title={<>Closing balance difference by run {activeContract && <span className="mono-id text-sm text-mauve-ink">· {activeContract.contract_id}</span>}</>}>
              {trend.length < 1 ? <EmptyState title="No runs to chart" body="Run a reconciliation for the working contract to see how the balance difference evolves." /> : (
                <>
                  <div className="h-56" role="img" aria-label="Closing balance difference for each reconciliation run of the working contract">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={trend} margin={{ top: 8, right: 12, bottom: 0, left: 4 }}>
                        <CartesianGrid stroke={CHART.grid} strokeDasharray="2 4" vertical={false} />
                        <XAxis dataKey="n" {...axisProps} tickFormatter={(n) => `Run ${n}`} />
                        <YAxis {...axisProps} tickFormatter={moneyTick} width={58} />
                        <Tooltip content={({ active, payload }) => {
                          const p = (active && payload?.[0]?.payload) as (typeof trend)[number] | undefined
                          if (!p) return null
                          return <ChartTooltipShell title={`${p.run_id} · as of ${formatDate(p.as_of_date)}`} rows={[{ label: 'Balance difference', value: formatAmount(p.balance_difference, currency, { signed: true }), color: CHART.reconstructed }, { label: 'Discrepancies', value: String(p.exception_count) }]} />
                        }} />
                        <Line type="monotone" dataKey="diff" stroke={CHART.reconstructed} strokeWidth={2.4} dot={{ r: 4, fill: CHART.reconstructed }} isAnimationActive={false} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                  <div className="mt-3 h-24" role="img" aria-label="Discrepancy count for each run">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={trend} margin={{ top: 0, right: 12, bottom: 0, left: 4 }}>
                        <XAxis dataKey="as_of_date" {...axisProps} tickFormatter={dateTick} />
                        <YAxis allowDecimals={false} {...axisProps} width={58} />
                        <Tooltip formatter={(v) => [String(v), 'Discrepancies']} labelFormatter={(l) => `As of ${formatDate(String(l))}`} />
                        <Bar dataKey="exception_count" fill={CHART.expected} radius={[3, 3, 0, 0]} isAnimationActive={false} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                  <p className="mt-1 text-xs text-mauve-ink">Top: balance difference reported by each run. Bottom: discrepancy count per run.</p>
                </>
              )}
            </Panel>

            <Panel eyebrow="Status" title="Reconciliation outcomes">
              {pf.loading ? <Skeleton className="h-48 w-full" /> : dist.length === 0 ? <EmptyState title="No runs yet" /> : (
                <>
                  <div className="h-44" role="img" aria-label={`Run outcomes: ${dist.map((d) => `${d.name} ${d.value}`).join(', ')}`}>
                    <ResponsiveContainer width="100%" height="100%">
                      <PieChart><Pie data={dist} dataKey="value" nameKey="name" innerRadius={46} outerRadius={70} paddingAngle={2} stroke="#fcfafa" isAnimationActive={false}>{dist.map((d) => <Cell key={d.name} fill={d.color} />)}</Pie><Tooltip /></PieChart>
                    </ResponsiveContainer>
                  </div>
                  <ul className="mt-2 space-y-1.5 text-sm">
                    {dist.map((d) => <li key={d.name} className="flex items-center justify-between"><span className="flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: d.color }} />{d.name}</span><span className="num font-medium">{d.value}</span></li>)}
                  </ul>
                </>
              )}
            </Panel>
          </div>

          <div className="grid gap-6 xl:grid-cols-2">
            <Panel eyebrow="Activity" title="Recent reconciliations" bodyClassName="!px-4 sm:!px-5">
              {pf.loading ? <Skeleton className="h-40 w-full" /> : (
                <DataTable caption="Recent reconciliation runs" rows={recent} rowKey={(r) => r.run_id} pageSize={7} emptyTitle="No reconciliations yet" emptyBody="Runs appear here as soon as one is executed." columns={[
                  { key: 'c', header: 'Contract / run', render: (r) => <div><p className="mono-id font-medium text-wine">{r.contract_id}</p><p className="mono-id text-mauve">{r.run_id}</p></div> },
                  { key: 's', header: 'Status', render: (r) => <StatusBadge status={r.status} /> },
                  { key: 'e', header: 'Disc.', align: 'right', render: (r) => <span className="num">{r.exception_count}</span> },
                  { key: 't', header: 'Completed', hideBelow: 'sm', render: (r) => <span className="whitespace-nowrap text-xs">{formatDateTime(r.completed_at)}</span> },
                ]} />
              )}
            </Panel>
            <Panel eyebrow="Attention" title="Recent discrepancies" actions={<Link to="/discrepancies"><Button size="sm" variant="ghost">Explore all</Button></Link>} bodyClassName="!px-4 sm:!px-5">
              {pf.loading ? <Skeleton className="h-40 w-full" /> : (
                <DataTable caption="Highest-severity discrepancies from the latest runs" rows={recentEx} rowKey={(e) => e.exception_id} pageSize={8} emptyTitle="No discrepancies" emptyBody="The latest runs found no variances." columns={[
                  { key: 't', header: 'Exception', render: (e) => <div><p className="font-medium text-wine">{typeLabel(e.exception_type)}</p><p className="mono-id text-mauve">{e.contract}</p></div> },
                  { key: 'sv', header: 'Severity', render: (e) => <SeverityBadge severity={e.severity} /> },
                  { key: 'i', header: 'Impact', align: 'right', render: (e) => <Money value={e.difference_amount} currency={e.cur} signed variance /> },
                ]} />
              )}
              <p className="mt-2 text-xs text-mauve-ink">Showing the highest-severity items from each contract’s latest run.</p>
            </Panel>
          </div>
        </div>
      )}
    </>
  )
}
