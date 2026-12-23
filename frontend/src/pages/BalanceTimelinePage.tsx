import { useMemo, useState } from 'react'
import { Area, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { PageHeader } from '../components/layout/PageHeader'
import { RequireRun } from '../components/layout/Guards'
import { Badge, ErrorState, FilterSelect, Panel, SkeletonRows } from '../components/common/ui'
import { DataTable, type Column } from '../components/common/DataTable'
import { Money } from '../components/common/Money'
import { BalanceTotals } from '../components/reconciliation/RunSummary'
import { ChartTooltipShell, CHART, axisProps, dateTick, moneyTick } from '../components/common/chartTheme'
import { useWorkspace } from '../context/WorkspaceContext'
import { useAsync } from '../hooks/useAsync'
import { api } from '../services/api'
import { compareDecimal, toChartNumber } from '../utils/decimal'
import { formatAmount, formatDate, humanize } from '../utils/format'
import type { BalancePoint } from '../types/api'

interface Pt extends BalancePoint {
  exp: number | null
  rec: number | null
  band: [number, number] | null
  int: number | null
  feeN: number | null
  cred: number | null
}

function Inspector({ p, currency }: { p: BalancePoint; currency: string }) {
  const rows: Array<[string, string]> = [
    ['Expected principal balance', p.expected_principal_balance],
    ['Reconstructed principal balance', p.reconstructed_principal_balance],
    ['Interest due', p.interest_due],
    ['Fee due', p.fee_due],
    ['Unapplied credit', p.unapplied_credit],
    ['Advance instalment reserve', p.advance_instalment_reserve],
    ['Unreconciled reversal debit', p.unreconciled_reversal_debit],
    ['Unreconciled refund debit', p.unreconciled_refund_debit],
  ]
  return (
    <Panel eyebrow={`Balance point #${p.sequence_number}`} title={<>{formatDate(p.event_date)} <span className="text-sm text-mauve-ink">· {humanize(p.source_kind)}</span></>} actions={<span className="mono-id text-mauve-ink">{p.source_reference}</span>}>
      <dl className="grid gap-x-10 gap-y-1 sm:grid-cols-2">
        {rows.map(([k, v], i) => (
          <div key={k} className={`flex items-baseline justify-between gap-3 border-b border-hairline/70 py-1.5 ${i < 2 ? 'sm:col-span-1 font-medium' : ''}`}>
            <dt className="text-sm text-mauve-ink">{k}</dt>
            <dd><Money value={v} currency={currency} className="text-sm" /></dd>
          </div>
        ))}
      </dl>
    </Panel>
  )
}

function Body({ runId }: { runId: string }) {
  const { activeContract, activeRun } = useWorkspace()
  const currency = activeContract?.currency ?? 'INR'
  const tl = useAsync((s) => api.getBalanceTimeline(runId, { signal: s }), [runId])
  const [src, setSrc] = useState('')
  const [onlyVar, setOnlyVar] = useState(false)
  const [sel, setSel] = useState<number | null>(null)

  const points = tl.data?.balance_points ?? []
  // Numeric copies exist ONLY to position chart geometry; every label shows the backend string.
  const data = useMemo<Pt[]>(
    () =>
      points.map((p) => {
        const exp = toChartNumber(p.expected_principal_balance)
        const rec = toChartNumber(p.reconstructed_principal_balance)
        return { ...p, exp, rec, band: exp != null && rec != null ? [Math.min(exp, rec), Math.max(exp, rec)] : null, int: toChartNumber(p.interest_due), feeN: toChartNumber(p.fee_due), cred: toChartNumber(p.unapplied_credit) }
      }),
    [points],
  )
  const rows = useMemo(
    () => points.filter((p) => (!src || p.source_kind === src) && (!onlyVar || compareDecimal(p.expected_principal_balance, p.reconstructed_principal_balance) !== 0)),
    [points, src, onlyVar],
  )
  const selected = points.find((p) => p.sequence_number === sel)

  const cols: Column<BalancePoint>[] = [
    { key: 'seq', header: '#', compare: (a, b) => a.sequence_number - b.sequence_number, render: (p) => <span className="num text-mauve-ink">{p.sequence_number}</span> },
    { key: 'date', header: 'Date', compare: (a, b) => a.event_date.localeCompare(b.event_date) || a.sequence_number - b.sequence_number, render: (p) => <span className="whitespace-nowrap">{formatDate(p.event_date)}</span> },
    { key: 'src', header: 'Event', render: (p) => <div><Badge tone={p.source_kind === 'POSTED_TX' ? 'wine' : p.source_kind === 'SHADOW_ACCRUAL' ? 'rose' : 'neutral'}>{humanize(p.source_kind)}</Badge><p className="mono-id mt-0.5 text-mauve">{p.source_reference}</p></div> },
    { key: 'exp', header: 'Expected principal', align: 'right', compare: (a, b) => compareDecimal(a.expected_principal_balance, b.expected_principal_balance), render: (p) => <Money value={p.expected_principal_balance} currency={currency} /> },
    { key: 'rec', header: 'Reconstructed principal', align: 'right', compare: (a, b) => compareDecimal(a.reconstructed_principal_balance, b.reconstructed_principal_balance), render: (p) => <Money value={p.reconstructed_principal_balance} currency={currency} className="font-medium" /> },
    { key: 'int', header: 'Interest due', align: 'right', hideBelow: 'md', compare: (a, b) => compareDecimal(a.interest_due, b.interest_due), render: (p) => <Money value={p.interest_due} currency={currency} /> },
    { key: 'fee', header: 'Fee due', align: 'right', hideBelow: 'lg', render: (p) => <Money value={p.fee_due} currency={currency} /> },
    { key: 'cred', header: 'Unapplied credit', align: 'right', hideBelow: 'lg', compare: (a, b) => compareDecimal(a.unapplied_credit, b.unapplied_credit), render: (p) => <Money value={p.unapplied_credit} currency={currency} /> },
  ]

  const pick = (idx: unknown) => {
    const i = typeof idx === 'number' ? idx : Number(idx)
    const p = data[i]
    if (p) setSel(p.sequence_number)
  }

  return (
    <div className="space-y-6">
      {tl.loading && <SkeletonRows rows={6} />}
      {tl.error != null && <ErrorState error={tl.error} onRetry={tl.reload} />}
      {tl.data && (
        <>
          <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
            <Panel eyebrow="Principal" title="Expected vs reconstructed principal balance" bodyClassName="!pb-3">
              <div className="h-80 w-full" role="img" aria-label="Line chart comparing expected and reconstructed principal balance over time. Exact values are in the table below.">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 4 }} onClick={(s) => pick((s as { activeTooltipIndex?: unknown })?.activeTooltipIndex)}>
                    <CartesianGrid stroke={CHART.grid} strokeDasharray="2 4" vertical={false} />
                    <XAxis dataKey="event_date" {...axisProps} tickFormatter={dateTick} minTickGap={36} />
                    <YAxis {...axisProps} tickFormatter={moneyTick} width={58} domain={['auto', 'auto']} />
                    <Tooltip
                      content={({ active, payload }) => {
                        const p = (active && payload?.[0]?.payload) as Pt | undefined
                        if (!p) return null
                        return <ChartTooltipShell title={`#${p.sequence_number} · ${formatDate(p.event_date)} · ${humanize(p.source_kind)}`} rows={[
                          { label: 'Expected', value: formatAmount(p.expected_principal_balance, currency), color: CHART.expected },
                          { label: 'Reconstructed', value: formatAmount(p.reconstructed_principal_balance, currency), color: CHART.reconstructed },
                        ]} />
                      }}
                    />
                    <Area type="stepAfter" dataKey="band" stroke="none" fill={CHART.gap} fillOpacity={0.28} isAnimationActive={false} name="Gap" legendType="none" />
                    <Line type="stepAfter" dataKey="exp" stroke={CHART.expected} strokeWidth={2} strokeDasharray="6 4" dot={false} isAnimationActive={false} name="Expected" />
                    <Line type="stepAfter" dataKey="rec" stroke={CHART.reconstructed} strokeWidth={2.4} dot={{ r: 2.5, fill: CHART.reconstructed }} activeDot={{ r: 5 }} isAnimationActive={false} name="Reconstructed" />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
              <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-xs text-mauve-ink" aria-label="Chart legend">
                <li className="flex items-center gap-2"><svg width="22" height="6" aria-hidden><line x1="0" y1="3" x2="22" y2="3" stroke={CHART.expected} strokeWidth="2" strokeDasharray="5 3" /></svg> Expected (Shadow Ledger)</li>
                <li className="flex items-center gap-2"><svg width="22" height="6" aria-hidden><line x1="0" y1="3" x2="22" y2="3" stroke={CHART.reconstructed} strokeWidth="2.4" /></svg> Reconstructed (from lender activity)</li>
                <li className="flex items-center gap-2"><span className="h-3 w-4 rounded-sm" style={{ background: CHART.gap, opacity: 0.45 }} aria-hidden /> Difference between them</li>
              </ul>
              <p className="mt-1 text-xs text-mauve-ink">Click the chart or a table row to inspect a balance point. Chart axes are for orientation only; exact Decimal values appear in the tooltip and table.</p>
            </Panel>
            {activeRun && activeRun.run_id === runId ? <BalanceTotals run={activeRun} currency={currency} /> : null}
          </div>

          <Panel eyebrow="Liabilities & credits" title="Interest due, fee due and unapplied credit">
            <div className="h-56 w-full" role="img" aria-label="Line chart of interest due, fee due and unapplied credit over time. Exact values are in the table below.">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 4 }}>
                  <CartesianGrid stroke={CHART.grid} strokeDasharray="2 4" vertical={false} />
                  <XAxis dataKey="event_date" {...axisProps} tickFormatter={dateTick} minTickGap={36} />
                  <YAxis {...axisProps} tickFormatter={moneyTick} width={58} />
                  <Tooltip content={({ active, payload }) => {
                    const p = (active && payload?.[0]?.payload) as Pt | undefined
                    if (!p) return null
                    return <ChartTooltipShell title={`#${p.sequence_number} · ${formatDate(p.event_date)}`} rows={[
                      { label: 'Interest due', value: formatAmount(p.interest_due, currency), color: CHART.interest },
                      { label: 'Fee due', value: formatAmount(p.fee_due, currency), color: CHART.fee },
                      { label: 'Unapplied credit', value: formatAmount(p.unapplied_credit, currency), color: CHART.credit },
                    ]} />
                  }} />
                  <Line type="stepAfter" dataKey="int" stroke={CHART.interest} strokeWidth={2} dot={false} isAnimationActive={false} name="Interest due" />
                  <Line type="stepAfter" dataKey="feeN" stroke={CHART.fee} strokeWidth={2} strokeDasharray="2 3" dot={false} isAnimationActive={false} name="Fee due" />
                  <Line type="stepAfter" dataKey="cred" stroke={CHART.credit} strokeWidth={2} strokeDasharray="7 3" dot={false} isAnimationActive={false} name="Unapplied credit" />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
            <ul className="mt-2 flex flex-wrap gap-x-5 text-xs text-mauve-ink">
              <li className="flex items-center gap-2"><svg width="22" height="6" aria-hidden><line x1="0" y1="3" x2="22" y2="3" stroke={CHART.interest} strokeWidth="2" /></svg> Interest due</li>
              <li className="flex items-center gap-2"><svg width="22" height="6" aria-hidden><line x1="0" y1="3" x2="22" y2="3" stroke={CHART.fee} strokeWidth="2" strokeDasharray="2 3" /></svg> Fee due</li>
              <li className="flex items-center gap-2"><svg width="22" height="6" aria-hidden><line x1="0" y1="3" x2="22" y2="3" stroke={CHART.credit} strokeWidth="2" strokeDasharray="7 3" /></svg> Unapplied credit</li>
            </ul>
          </Panel>

          {selected && <Inspector p={selected} currency={currency} />}

          <Panel eyebrow="Chronological events" title={`Balance points (${tl.data.total_points})`} bodyClassName="space-y-4 !px-4 sm:!px-5">
            <div className="flex flex-wrap items-center gap-3">
              <FilterSelect label="Filter by event source" value={src} onChange={setSrc} allLabel="All event sources" options={['INITIAL_DISBURSEMENT', 'SHADOW_ACCRUAL', 'POSTED_TX', 'RESERVE_RELEASE'].map((v) => ({ value: v, label: humanize(v) }))} />
              <label className="flex cursor-pointer items-center gap-2 text-xs text-mauve-ink">
                <input type="checkbox" checked={onlyVar} onChange={(e) => setOnlyVar(e.target.checked)} className="h-4 w-4 accent-[#8FB9A5]" />
                Only points where expected ≠ reconstructed
              </label>
              <span className="num ml-auto text-xs text-mauve-ink">{rows.length} of {points.length}</span>
            </div>
            <DataTable caption="Balance timeline events" rows={rows} rowKey={(p) => String(p.sequence_number)} columns={cols} onRowClick={(p) => setSel(p.sequence_number)} selectedKey={sel != null ? String(sel) : null} initialSort={{ key: 'seq', dir: 'asc' }} pageSize={15} emptyTitle="No balance points" emptyBody="No points match the current filters." />
          </Panel>
        </>
      )}
    </div>
  )
}

export default function BalanceTimelinePage() {
  return (
    <>
      <PageHeader folio="05" title="Balance Timeline" lede="How the outstanding principal should have moved under the contract, against how it actually moved according to the lender’s transactions — event by event." />
      <RequireRun>{(runId) => <Body key={runId} runId={runId} />}</RequireRun>
    </>
  )
}
