import { formatCompactINR, formatDate } from '../../utils/format'

/** Wine Ash chart palette. Series differ by hue AND line style so they remain legible without colour. */
export const CHART = {
  expected: '#A98296', // dusty wine
  reconstructed: '#8FB9A5', // sage
  gap: '#A98296',
  interest: '#E0B879',
  fee: '#91AFC7',
  credit: '#8FB99A',
  grid: '#2B3946',
  axis: '#A7B0BC',
  ok: '#8FB99A',
  warn: '#E0B879',
  crit: '#D98C8C',
  info: '#91AFC7',
  neutral: '#8793A1',
}

/** Recharts' default tooltip is white; this makes the built-in tooltips match the dark UI. */
export const tooltipStyle = {
  contentStyle: { background: '#1D2935', border: '1px solid #2B3946', borderRadius: 8, color: '#F3F4F6', fontSize: 14 },
  labelStyle: { color: '#F3F4F6' },
  itemStyle: { color: '#F3F4F6' },
  cursor: { fill: 'rgba(143,185,165,0.08)' },
} as const

export const axisProps = {
  stroke: CHART.axis,
  tick: { fontSize: 13, fill: CHART.axis },
  tickLine: false,
  axisLine: { stroke: CHART.grid },
} as const

export const moneyTick = (v: number) => formatCompactINR(v)
export const dateTick = (iso: string) => formatDate(iso).slice(0, 6)

export function ChartTooltipShell({ title, rows }: { title: string; rows: Array<{ label: string; value: string; color?: string }> }) {
  return (
    <div className="rounded-md border border-hairline bg-soft px-3 py-2 text-xs shadow-lift">
      <p className="mb-1 font-medium text-wine">{title}</p>
      {rows.map((r) => (
        <p key={r.label} className="flex items-center justify-between gap-4">
          <span className="flex items-center gap-1.5 text-mauve-ink">
            {r.color && <span className="h-2 w-2 rounded-sm" style={{ background: r.color }} />}
            {r.label}
          </span>
          <span className="num font-medium text-ink">{r.value}</span>
        </p>
      ))}
    </div>
  )
}
