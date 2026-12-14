import { formatCompactINR, formatDate } from '../../utils/format'

/** Wine Ash chart palette. Series differ by hue AND line style so they remain legible without colour. */
export const CHART = {
  expected: '#7a4f64', // rose-deep
  reconstructed: '#32292f', // wine ash
  gap: '#a98296',
  interest: '#8f6112',
  fee: '#81727a',
  credit: '#3b7556',
  grid: '#e1d6db',
  axis: '#66575f',
  ok: '#3b7556',
  warn: '#8f6112',
  crit: '#9e3340',
  neutral: '#81727a',
}

export const axisProps = {
  stroke: CHART.axis,
  tick: { fontSize: 11, fill: CHART.axis },
  tickLine: false,
  axisLine: { stroke: CHART.grid },
} as const

export const moneyTick = (v: number) => formatCompactINR(v)
export const dateTick = (iso: string) => formatDate(iso).slice(0, 6)

export function ChartTooltipShell({ title, rows }: { title: string; rows: Array<{ label: string; value: string; color?: string }> }) {
  return (
    <div className="rounded-md border border-hairline bg-paper px-3 py-2 text-xs shadow-lift">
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
