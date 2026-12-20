import { CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { CHART, ChartTooltipShell, axisProps, dateTick, moneyTick, tooltipStyle } from '../common/chartTheme'
import { formatDate } from '../../utils/format'
import { benchmarkSeries, impactSeries, interestSeries } from '../../utils/floating'
import type { BenchmarkPoint, Impact, VerificationPeriod } from '../../types/floating'

/** Charts are for orientation: exact decimal values are always in the tables and tooltips. */
const MARGIN = { top: 8, right: 12, bottom: 0, left: 4 }
const SCENARIO_COLORS = [CHART.info, CHART.interest, CHART.credit, CHART.fee, CHART.neutral]

export function BenchmarkChart({ points }: { points: BenchmarkPoint[] }) {
  const data = benchmarkSeries(points)
  return (
    <div className="h-64 w-full" role="img" aria-label="Step chart of the benchmark rate over time. Exact values and sources are in the table below.">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={MARGIN}>
          <CartesianGrid stroke={CHART.grid} strokeDasharray="2 4" vertical={false} />
          <XAxis dataKey="date" {...axisProps} tickFormatter={dateTick} minTickGap={36} />
          <YAxis {...axisProps} width={44} tickFormatter={(v: number) => `${v}%`} domain={['auto', 'auto']} />
          <Tooltip content={({ active, payload }) => {
            const p = (active && payload?.[0]?.payload) as { date: string; rate: number; source: string } | undefined
            const orig = p && points.find((x) => x.effective_date === p.date)
            if (!p || !orig) return null
            return <ChartTooltipShell title={`Effective ${formatDate(p.date)}`} rows={[{ label: 'Rate', value: `${orig.rate_percent}% p.a.`, color: CHART.expected }, { label: 'Source', value: p.source }]} />
          }} />
          <Line type="stepAfter" dataKey="rate" stroke={CHART.expected} strokeWidth={2.4} dot={{ r: 3, fill: CHART.expected }} isAnimationActive={false} name="Benchmark" />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  )
}

export function InterestCharts({ periods }: { periods: VerificationPeriod[] }) {
  const data = interestSeries(periods)
  const byN = new Map(periods.map((p) => [p.instalment_number, p]))
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <figure>
        <figcaption className="eyebrow mb-1">Interest per instalment: expected vs charged</figcaption>
        <div className="h-60 w-full" role="img" aria-label="Line chart of expected and charged interest per instalment. Exact values are in the table.">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={data} margin={MARGIN}>
              <CartesianGrid stroke={CHART.grid} strokeDasharray="2 4" vertical={false} />
              <XAxis dataKey="n" {...axisProps} />
              <YAxis {...axisProps} width={58} tickFormatter={moneyTick} />
              <Tooltip content={({ active, payload }) => {
                const d = active && payload?.[0]?.payload as { n: number } | undefined
                const p = d && byN.get(d.n)
                if (!p) return null
                return <ChartTooltipShell title={`Instalment ${p.instalment_number} · ${formatDate(p.due_date)}`} rows={[
                  { label: 'Expected', value: p.expected_interest, color: CHART.expected },
                  { label: 'Charged', value: p.charged_interest ?? 'not posted', color: CHART.warn },
                  { label: 'Difference', value: p.difference ?? '—' }]} />
              }} />
              <Line type="monotone" dataKey="expected" stroke={CHART.expected} strokeWidth={2} strokeDasharray="6 4" dot={false} isAnimationActive={false} name="Expected" />
              <Line type="monotone" dataKey="charged" stroke={CHART.warn} strokeWidth={2.4} dot={{ r: 3, fill: CHART.warn }} connectNulls={false} isAnimationActive={false} name="Charged" />
              <Legend wrapperStyle={{ fontSize: 13, color: CHART.axis }} />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </figure>
      <figure>
        <figcaption className="eyebrow mb-1">Annual rate: expected vs implied by interest charged</figcaption>
        <div className="h-60 w-full" role="img" aria-label="Line chart of the expected annual rate and the rate implied by interest charged. Exact values are in the table.">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={data} margin={MARGIN}>
              <CartesianGrid stroke={CHART.grid} strokeDasharray="2 4" vertical={false} />
              <XAxis dataKey="n" {...axisProps} />
              <YAxis {...axisProps} width={44} tickFormatter={(v: number) => `${v}%`} domain={['auto', 'auto']} />
              <Tooltip {...tooltipStyle} formatter={(v) => (typeof v === 'number' ? `${v}%` : '—')} labelFormatter={(n) => `Instalment ${n}`} />
              <Line type="stepAfter" dataKey="expectedRate" stroke={CHART.expected} strokeWidth={2} strokeDasharray="6 4" dot={false} isAnimationActive={false} name="Expected rate" />
              <Line type="stepAfter" dataKey="impliedRate" stroke={CHART.warn} strokeWidth={2.4} dot={{ r: 3, fill: CHART.warn }} isAnimationActive={false} name="Implied rate" />
              <Legend wrapperStyle={{ fontSize: 13, color: CHART.axis }} />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </figure>
    </div>
  )
}

export function ImpactChart({ impact }: { impact: Impact }) {
  const data = impactSeries(impact)
  return (
    <div className="h-72 w-full" role="img" aria-label="Line chart of the cumulative verified interest difference and the cumulative estimated effect of each tested explanation. Exact values are in the tables.">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={MARGIN}>
          <CartesianGrid stroke={CHART.grid} strokeDasharray="2 4" vertical={false} />
          <XAxis dataKey="n" {...axisProps} label={{ value: 'Instalment', position: 'insideBottomRight', offset: -2, fill: CHART.axis, fontSize: 12 }} />
          <YAxis {...axisProps} width={58} tickFormatter={moneyTick} />
          <Tooltip {...tooltipStyle} formatter={(v) => (typeof v === 'number' ? v.toFixed(2) : '—')} labelFormatter={(n) => `Instalment ${n}`} />
          <Line type="monotone" dataKey="verified" stroke={CHART.warn} strokeWidth={2.6} dot={{ r: 3, fill: CHART.warn }} isAnimationActive={false} name="Verified (statement − expected)" />
          {impact.estimated_scenarios.slice(0, 5).map((s, i) => (
            <Line key={s.hypothesis_id} type="monotone" dataKey={s.hypothesis_id} stroke={SCENARIO_COLORS[i % SCENARIO_COLORS.length]} strokeWidth={1.8}
              strokeDasharray={['6 4', '2 3', '10 3 2 3', '4 4', '1 4'][i % 5]} dot={false} isAnimationActive={false} name={`Estimated ${s.hypothesis_id}`} />
          ))}
          <Legend wrapperStyle={{ fontSize: 13, color: CHART.axis }} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  )
}
