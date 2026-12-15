import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, Line, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { AlertTriangle, ArrowRight, CheckCircle2, CircleSlash, FileText, ListChecks, Receipt, ShieldCheck, Wallet } from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { Button, EmptyState, ErrorState, Panel, Skeleton, Unavailable } from '../components/common/ui'
import { DataTable } from '../components/common/DataTable'
import { Money } from '../components/common/Money'
import { SeverityBadge, StatusBadge } from '../components/common/badges'
import { DecisionBadge } from '../components/audit/ReviewerDecisions'
import { KpiCard } from '../components/dashboard/KpiCard'
import { ChartTooltipShell, CHART, axisProps, moneyTick, tooltipStyle } from '../components/common/chartTheme'
import { useAuth } from '../context/AuthContext'
import { useWorkspace } from '../context/WorkspaceContext'
import { useAsync } from '../hooks/useAsync'
import { useRunBundle } from '../hooks/useRunBundle'
import { api } from '../services/api'
import { ApiError, isAbortError } from '../services/http'
import { sumDecimals, toChartNumber } from '../utils/decimal'
import { typeLabel } from '../utils/exceptionCopy'
import { formatAmount, formatDate, formatDateTime, humanize } from '../utils/format'
import { matchGroup } from '../components/common/badges'
import type { ReconciliationRun, ReconciliationRunSummary } from '../types/api'

interface Portfolio {
  runs: ReconciliationRunSummary[]
  latest: ReconciliationRun[]
  transactions: number
}

/** Portfolio-wide figures: every registered contract's runs, latest run detail and transaction count. */
function usePortfolio(ids: string[]) {
  const key = ids.join('|')
  const [state, setState] = useState<{ data?: Portfolio; loading: boolean; error?: unknown }>({ loading: ids.length > 0 })
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (ids.length === 0) {
      setState({ loading: false, data: { runs: [], latest: [], transactions: 0 } })
      return
    }
    const ctrl = new AbortController()
    setState((s) => ({ ...s, loading: true }))
    ;(async () => {
      const [lists, txs] = await Promise.all([
        Promise.all(ids.map((id) => api.listReconciliationRuns(id, { signal: ctrl.signal }))),
        Promise.all(ids.map((id) => api.listTransactions(id, {}, { signal: ctrl.signal }))),
      ])
      const latest = await Promise.all(
        lists
          .filter((l) => l.runs.length > 0)
          .map((l) =>
            api.getReconciliationRun((l.runs.find((r) => r.is_latest) ?? l.runs[0]!).run_id, { signal: ctrl.signal }).catch((e) => {
              if (isAbortError(e) || (e instanceof ApiError && e.isNotFound)) return null
              throw e
            }),
          ),
      )
      return { runs: lists.flatMap((l) => l.runs), latest: latest.filter((x): x is ReconciliationRun => !!x), transactions: txs.reduce((n, t) => n + t.total_count, 0) }
    })()
      .then((data) => !ctrl.signal.aborted && setState({ data, loading: false }))
      .catch((error) => !isAbortError(error) && !ctrl.signal.aborted && setState({ loading: false, error }))
    return () => ctrl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, tick])
  return { ...state, reload: () => setTick((t) => t + 1) }
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const monthLabel = (ym: string) => `${MONTHS[Number(ym.slice(5, 7)) - 1] ?? ym.slice(5)} ${ym.slice(2, 4)}`

function ChartPanel({ eyebrow, title, sub, children, className = '' }: { eyebrow: string; title: string; sub?: string; children: React.ReactNode; className?: string }) {
  return (
    <Panel eyebrow={eyebrow} title={title} className={className}>
      {sub && <p className="-mt-1 mb-3 text-sm text-mauve-ink">{sub}</p>}
      {children}
    </Panel>
  )
}

const STEPS = [
  ['Register the contract', 'Explicit terms and calculation policy', '/contracts'],
  ['Generate the Shadow Ledger', 'What should have happened, from the contract alone', '/shadow-ledger'],
  ['Import the lender statement', 'What the lender says happened', '/import'],
  ['Reconcile', 'Match, rebuild balances, classify variances', '/reconciliation'],
  ['Explain & review', 'Evidence-backed report and decisions', '/audit'],
] as const

export default function Dashboard() {
  const { user, canWrite } = useAuth()
  const { contracts, contractsLoading, activeContract, activeContractId, activeRun, activeRunId, runs: activeRuns } = useWorkspace()
  const ids = useMemo(() => contracts.map((c) => c.contract_id), [contracts])
  const pf = usePortfolio(ids)
  const currency = activeContract?.currency ?? 'INR'

  // Working contract + run (charts, table, activity)
  const bundle = useRunBundle(activeRunId, activeContractId)
  const timeline = useAsync((s) => api.getBalanceTimeline(activeRunId!, { signal: s }), [activeRunId], !!activeRunId)
  const decisions = useAsync((s) => api.listReviewerDecisions(activeRunId!, { signal: s }), [activeRunId], !!activeRunId)

  const first = user?.full_name.split(' ')[0] ?? ''

  if (!contractsLoading && contracts.length === 0) {
    return (
      <>
        <PageHeader title={`Welcome${first ? `, ${first}` : ''}`} lede="LedgerTwin independently reconstructs a loan ledger from its contract, compares it with the lender’s statement, detects discrepancies and explains each one with evidence." />
        <Panel>
          <EmptyState icon={<FileText className="h-5 w-5" />} title="No contracts yet" body="Start by registering a loan contract (or opening an existing one by ID). Every figure on this dashboard is read from the backend for the contracts you work with." action={<Link to="/contracts"><Button variant="primary" icon={<ArrowRight className="h-4 w-4" />}>Go to Loan Contracts</Button></Link>} />
        </Panel>
        <ol className="mt-6 grid gap-3 md:grid-cols-5">
          {STEPS.map(([t, d], i) => (
            <li key={t} className="sheet p-4"><span className="text-sm font-bold text-sage">{String(i + 1).padStart(2, '0')}</span><p className="mt-1 font-bold text-ink">{t}</p><p className="text-sm text-mauve-ink">{d}</p></li>
          ))}
        </ol>
      </>
    )
  }

  const pfd = pf.data
  const latestRuns = pfd?.latest ?? []
  const matched = latestRuns.reduce((n, r) => n + r.matched_count, 0)
  const unmatched = latestRuns.reduce((n, r) => n + r.unmatched_expected_count + r.unmatched_posted_count, 0)
  const discrepancies = latestRuns.reduce((n, r) => n + r.exception_count, 0)
  const newest = [...(pfd?.runs ?? [])].sort((a, b) => b.completed_at.localeCompare(a.completed_at))[0]
  const principal = contracts.length ? sumDecimals(contracts.map((c) => c.principal_amount)) : null
  const mixed = new Set(contracts.map((c) => c.currency)).size > 1
  const ld = pf.loading

  // Working-run chart data
  const run = bundle.run
  const tl = (timeline.data?.balance_points ?? []).map((p) => ({ ...p, exp: toChartNumber(p.expected_principal_balance), rec: toChartNumber(p.reconstructed_principal_balance) }))
  const split = useMemo(() => {
    const c = { matched: 0, unmatchedExpected: 0, unmatchedPosted: 0, info: 0 }
    run?.matches.forEach((m) => {
      const g = matchGroup(m.match_status)
      if (g === 'matched') c.matched++
      else if (g === 'unmatched_expected') c.unmatchedExpected++
      else if (g === 'unmatched_posted') c.unmatchedPosted++
      else c.info++
    })
    return c
  }, [run])
  const donut = [
    { name: 'Matched', value: split.matched, color: CHART.ok },
    { name: 'Unmatched expected', value: split.unmatchedExpected, color: CHART.crit },
    { name: 'Unmatched posted', value: split.unmatchedPosted, color: CHART.warn },
  ].filter((d) => d.value > 0)
  const cats = useMemo(() => {
    const m = new Map<string, number>()
    run?.exceptions.forEach((e) => m.set(e.exception_type, (m.get(e.exception_type) ?? 0) + 1))
    return [...m.entries()].map(([k, v]) => ({ name: typeLabel(k), value: v })).sort((a, b) => b.value - a.value)
  }, [run])
  const activity = useMemo(() => {
    const m = new Map<string, { ym: string; expected: number; posted: number }>()
    const bump = (date: string, k: 'expected' | 'posted') => {
      const ym = date.slice(0, 7)
      const row = m.get(ym) ?? { ym, expected: 0, posted: 0 }
      row[k]++
      m.set(ym, row)
    }
    bundle.expectedById.forEach((e) => bump(e.event_date, 'expected'))
    bundle.postedById.forEach((t) => bump(t.transaction_date, 'posted'))
    return [...m.values()].sort((a, b) => a.ym.localeCompare(b.ym)).map((r) => ({ ...r, label: monthLabel(r.ym) }))
  }, [bundle.expectedById, bundle.postedById])
  const decisionByExc = useMemo(() => {
    const m = new Map<string, NonNullable<typeof decisions.data>['decisions'][number]>()
    decisions.data?.decisions.forEach((d) => d.exception_id && m.set(d.exception_id, d))
    return m
  }, [decisions.data])
  const recentEx = useMemo(
    () => [...(run?.exceptions ?? [])].sort((a, b) => (b.expected_date ?? b.actual_date ?? '').localeCompare(a.expected_date ?? a.actual_date ?? '')).slice(0, 8),
    [run],
  )
  const feed = useMemo(() => [...(run?.audit_logs ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 8), [run])
  const scope = activeContract && activeRun ? `${activeContract.contract_id} · ${activeRun.run_id} · as of ${formatDate(activeRun.as_of_date)}` : undefined

  return (
    <>
      <PageHeader
        title={`Welcome back${first ? `, ${first}` : ''}`}
        lede="Your loan-ledger reconciliation at a glance. Portfolio figures cover every contract in your workspace; the charts below follow the contract and run selected in the top bar."
        actions={
          canWrite ? (
            <>
              <Link to="/import"><Button icon={<ArrowRight className="h-4 w-4" />}>Import statement</Button></Link>
              <Link to="/reconciliation"><Button variant="primary">New reconciliation</Button></Link>
            </>
          ) : undefined
        }
      />

      {pf.error != null ? <Panel><ErrorState error={pf.error} onRetry={pf.reload} /></Panel> : (
        <div className="space-y-6">
          <section aria-label="Key figures" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <KpiCard hero className="sm:col-span-2" icon={Wallet} label="Total loan principal" value={contractsLoading || ld ? <Skeleton className="h-10 w-48" /> : principal == null ? <Unavailable reason="No contracts" /> : mixed ? <Unavailable reason="Contracts use different currencies" /> : <Money value={principal} currency={currency} />} sub={mixed ? 'Mixed currencies — see each contract' : `Exact sum across ${contracts.length} contract${contracts.length === 1 ? '' : 's'}`} />
            <KpiCard icon={FileText} label="Loan contracts" value={contractsLoading ? <Skeleton className="h-9 w-12" /> : contracts.length} sub="in your workspace" />
            <KpiCard icon={ShieldCheck} label="Latest reconciliation" value={ld ? <Skeleton className="h-9 w-24" /> : newest ? <span className="text-[1.35rem]"><StatusBadge status={newest.status} /></span> : <span className="text-[1.35rem] text-mauve">None yet</span>} sub={newest ? `${newest.contract_id} · ${formatDate(newest.as_of_date)}` : 'Run a reconciliation to begin'} />
            <KpiCard icon={Receipt} label="Total transactions" value={ld ? <Skeleton className="h-9 w-16" /> : pfd?.transactions ?? 0} sub="imported lender postings" />
            <KpiCard icon={CheckCircle2} tone="ok" label="Matched" value={ld ? <Skeleton className="h-9 w-12" /> : matched} sub="in each contract’s latest run" />
            <KpiCard icon={CircleSlash} tone={unmatched ? 'warn' : undefined} label="Unmatched" value={ld ? <Skeleton className="h-9 w-12" /> : unmatched} sub="expected + posted, latest runs" />
            <KpiCard icon={AlertTriangle} tone={discrepancies ? 'crit' : 'ok'} label="Discrepancies detected" value={ld ? <Skeleton className="h-9 w-12" /> : discrepancies} sub="for human review" />
          </section>

          {activeRuns.length === 0 ? (
            <Panel><EmptyState icon={<ShieldCheck className="h-5 w-5" />} title="No reconciliation for the selected contract" body="Generate the Shadow Ledger, import the lender statement and start a reconciliation to see balances, categories and activity here." action={<Link to="/reconciliation"><Button variant="primary">Open Reconciliation</Button></Link>} /></Panel>
          ) : (
            <>
              {bundle.error != null && <Panel><ErrorState error={bundle.error} onRetry={bundle.reload} compact /></Panel>}
              <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
                <ChartPanel eyebrow="Balance" title="Expected vs actual outstanding balance" sub={scope}>
                  {timeline.loading ? <Skeleton className="h-72 w-full" /> : (
                    <>
                      <div className="h-72" role="img" aria-label="Expected versus reconstructed outstanding principal over time">
                        <ResponsiveContainer width="100%" height="100%">
                          <AreaChart data={tl} margin={{ top: 8, right: 12, bottom: 0, left: 4 }}>
                            <defs>
                              <linearGradient id="gRec" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={CHART.reconstructed} stopOpacity={0.28} /><stop offset="100%" stopColor={CHART.reconstructed} stopOpacity={0} /></linearGradient>
                            </defs>
                            <CartesianGrid stroke={CHART.grid} strokeDasharray="2 4" vertical={false} />
                            <XAxis dataKey="event_date" {...axisProps} tickFormatter={(d: string) => monthLabel(d.slice(0, 7))} minTickGap={40} />
                            <YAxis {...axisProps} tickFormatter={moneyTick} width={62} domain={['auto', 'auto']} />
                            <Tooltip content={({ active, payload }) => {
                              const p = (active && payload?.[0]?.payload) as (typeof tl)[number] | undefined
                              if (!p) return null
                              return <ChartTooltipShell title={`${formatDate(p.event_date)} · ${humanize(p.source_kind)}`} rows={[
                                { label: 'Expected', value: formatAmount(p.expected_principal_balance, currency), color: CHART.expected },
                                { label: 'Reconstructed', value: formatAmount(p.reconstructed_principal_balance, currency), color: CHART.reconstructed },
                              ]} />
                            }} />
                            <Area type="stepAfter" dataKey="rec" stroke={CHART.reconstructed} strokeWidth={2.4} fill="url(#gRec)" isAnimationActive={false} name="Reconstructed" />
                            <Line type="stepAfter" dataKey="exp" stroke={CHART.expected} strokeWidth={2} strokeDasharray="6 4" dot={false} isAnimationActive={false} name="Expected" />
                          </AreaChart>
                        </ResponsiveContainer>
                      </div>
                      <ul className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm text-mauve-ink">
                        <li className="flex items-center gap-2"><svg width="24" height="6" aria-hidden><line x1="0" y1="3" x2="24" y2="3" stroke={CHART.expected} strokeWidth="2" strokeDasharray="5 3" /></svg> Expected (Shadow Ledger)</li>
                        <li className="flex items-center gap-2"><svg width="24" height="6" aria-hidden><line x1="0" y1="3" x2="24" y2="3" stroke={CHART.reconstructed} strokeWidth="2.4" /></svg> Reconstructed (lender activity)</li>
                        {run && <li className="ml-auto">Closing difference: <Money value={run.balance_difference} currency={currency} signed variance className="font-bold" /></li>}
                      </ul>
                    </>
                  )}
                </ChartPanel>

                <ChartPanel eyebrow="Reconciliation" title="Matched vs unmatched" sub={run ? `${split.matched + split.unmatchedExpected + split.unmatchedPosted} counted items in ${run.run_id}` : undefined}>
                  {!run ? <Skeleton className="h-72 w-full" /> : (
                    <>
                      <div className="relative h-56" role="img" aria-label={`Matching outcome: ${donut.map((d) => `${d.name} ${d.value}`).join(', ')}`}>
                        <ResponsiveContainer width="100%" height="100%">
                          <PieChart>
                            <Pie data={donut} dataKey="value" nameKey="name" innerRadius="62%" outerRadius="88%" paddingAngle={2} stroke="#17212B" strokeWidth={3} isAnimationActive={false}>
                              {donut.map((d) => <Cell key={d.name} fill={d.color} />)}
                            </Pie>
                            <Tooltip {...tooltipStyle} />
                          </PieChart>
                        </ResponsiveContainer>
                        <div className="pointer-events-none absolute inset-0 grid place-items-center text-center">
                          <div><p className="num text-4xl font-bold text-ink">{split.matched}</p><p className="text-sm text-mauve-ink">matched</p></div>
                        </div>
                      </div>
                      <ul className="mt-3 space-y-1.5 text-base">
                        {donut.map((d) => <li key={d.name} className="flex items-center justify-between"><span className="flex items-center gap-2"><span className="h-3 w-3 rounded-sm" style={{ background: d.color }} />{d.name}</span><span className="num font-bold">{d.value}</span></li>)}
                      </ul>
                      {split.info > 0 && <p className="mt-3 border-t border-hairline pt-3 text-sm text-mauve-ink">{split.info} informational item{split.info === 1 ? '' : 's'} (initial balance, instalments not yet due, out-of-scope) are not counted as matched or unmatched.</p>}
                    </>
                  )}
                </ChartPanel>
              </div>

              <div className="grid gap-6 xl:grid-cols-2">
                <ChartPanel eyebrow="Discrepancies" title="Category distribution" sub={scope}>
                  {!run ? <Skeleton className="h-60 w-full" /> : cats.length === 0 ? <EmptyState title="No discrepancies" body="This run found no variances." /> : (
                    <div style={{ height: Math.max(200, cats.length * 44 + 30) }} role="img" aria-label={`Discrepancies by category: ${cats.map((c) => `${c.name} ${c.value}`).join(', ')}`}>
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={cats} layout="vertical" margin={{ top: 0, right: 24, bottom: 0, left: 0 }}>
                          <CartesianGrid stroke={CHART.grid} strokeDasharray="2 4" horizontal={false} />
                          <XAxis type="number" allowDecimals={false} {...axisProps} />
                          <YAxis type="category" dataKey="name" width={190} {...axisProps} />
                          <Tooltip {...tooltipStyle} formatter={(v) => [String(v), 'Discrepancies']} />
                          <Bar dataKey="value" fill={CHART.expected} radius={[0, 4, 4, 0]} barSize={22} isAnimationActive={false} />
                        </BarChart>
                      </ResponsiveContainer>
                    </div>
                  )}
                </ChartPanel>

                <ChartPanel eyebrow="Activity" title="Loan activity over time" sub="Expected ledger events vs imported lender transactions, by month">
                  {bundle.lookupsLoading ? <Skeleton className="h-60 w-full" /> : activity.length === 0 ? <EmptyState title="No activity yet" /> : (
                    <div className="h-64" role="img" aria-label="Expected events and posted transactions per month">
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={activity} margin={{ top: 8, right: 8, bottom: 0, left: -12 }}>
                          <CartesianGrid stroke={CHART.grid} strokeDasharray="2 4" vertical={false} />
                          <XAxis dataKey="label" {...axisProps} minTickGap={12} />
                          <YAxis allowDecimals={false} {...axisProps} />
                          <Tooltip {...tooltipStyle} />
                          <Legend wrapperStyle={{ fontSize: 14, color: '#A7B0BC' }} />
                          <Bar dataKey="expected" name="Expected events" fill={CHART.expected} radius={[3, 3, 0, 0]} isAnimationActive={false} />
                          <Bar dataKey="posted" name="Posted transactions" fill={CHART.reconstructed} radius={[3, 3, 0, 0]} isAnimationActive={false} />
                        </BarChart>
                      </ResponsiveContainer>
                    </div>
                  )}
                </ChartPanel>
              </div>

              <Panel eyebrow="Attention" title="Recent discrepancies" actions={<Link to="/discrepancies"><Button size="sm" variant="ghost" icon={<ListChecks className="h-4 w-4" />}>Explore all</Button></Link>} bodyClassName="!px-4 sm:!px-5">
                <DataTable
                  caption="Most recent discrepancies for the selected run"
                  rows={recentEx}
                  rowKey={(e) => e.exception_id}
                  pageSize={8}
                  emptyTitle="No discrepancies"
                  emptyBody="The selected run found no variances."
                  columns={[
                    { key: 'd', header: 'Transaction date', render: (e) => <span className="whitespace-nowrap text-base">{formatDate(e.expected_date ?? e.actual_date)}</span> },
                    { key: 't', header: 'Discrepancy type', render: (e) => <div className="min-w-[11rem]"><p className="font-bold text-ink">{typeLabel(e.exception_type)}</p><SeverityBadge severity={e.severity} /></div> },
                    { key: 'x', header: 'Description', hideBelow: 'md', render: (e) => <p className="line-clamp-2 min-w-[16rem] max-w-md text-base text-mauve-ink">{e.explanation}</p> },
                    { key: 'e', header: 'Expected', align: 'right', hideBelow: 'sm', render: (e) => <Money value={e.expected_amount} currency={currency} /> },
                    { key: 'a', header: 'Actual', align: 'right', hideBelow: 'sm', render: (e) => <Money value={e.actual_amount} currency={currency} /> },
                    { key: 'v', header: 'Variance', align: 'right', render: (e) => <Money value={e.difference_amount} currency={currency} signed variance className="font-bold" /> },
                    { key: 'r', header: 'Review status', render: (e) => { const d = decisionByExc.get(e.exception_id); return d ? <DecisionBadge status={d.decision_status} /> : <span className="text-base text-mauve">Unreviewed</span> } },
                  ]}
                />
              </Panel>

              <Panel eyebrow="Audit trail" title="Recent activity" actions={<Link to="/audit"><Button size="sm" variant="ghost">Open report</Button></Link>}>
                {feed.length === 0 ? <p className="text-base text-mauve-ink">No activity recorded for this run yet.</p> : (
                  <ol className="grid gap-x-10 gap-y-5 md:grid-cols-2">
                    {feed.map((a) => (
                      <li key={a.audit_id} className="relative border-l border-hairline pl-5">
                        <span className={`absolute -left-[5px] top-1.5 h-2.5 w-2.5 rounded-full ${a.stage === 'REVIEWER_DECISION' ? 'bg-rose' : 'bg-sage'}`} aria-hidden />
                        <p className="text-sm text-mauve-ink"><span className="font-bold text-ink">{humanize(a.stage)}</span> · {formatDateTime(a.created_at)}</p>
                        <p className="mt-0.5 line-clamp-3 text-base text-ink">{a.message}</p>
                      </li>
                    ))}
                  </ol>
                )}
              </Panel>
            </>
          )}
        </div>
      )}
    </>
  )
}
