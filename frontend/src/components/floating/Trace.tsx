import { Badge } from '../common/ui'
import { Money } from '../common/Money'
import { formatDate } from '../../utils/format'
import { ratePct } from '../../utils/floating'
import type { FloatingLedgerRow } from '../../types/floating'

/** The calculation behind one instalment: each rate segment with the benchmark point, observation date and source it came from. */
export function CalculationTrace({ row, onClose }: { row: FloatingLedgerRow; onClose: () => void }) {
  return (
    <div className="rounded border border-hairline bg-soft p-4 text-sm" aria-live="polite">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-semibold text-wine">Calculation trace · instalment {row.instalment_number} · {formatDate(row.period_start)} to {formatDate(row.due_date)}</p>
        <button type="button" className="text-xs text-wine underline" onClick={onClose}>Close</button>
      </div>
      <p className="mt-2">
        Interest = Σ (opening balance × annual rate × year fraction) over the rate segments, rounded once to <Money value={row.interest_component} />.
        Opening balance <Money value={row.opening_balance} />, payment <Money value={row.scheduled_payment} />
        {row.emi_recalculated && <> <Badge tone="neutral">EMI recalculated after a reset</Badge></>}.
      </p>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[40rem] text-left text-xs">
          <caption className="sr-only">Rate segments of this instalment period</caption>
          <thead className="text-mauve-ink"><tr>
            <th className="pr-3">Segment</th><th className="pr-3 text-right">Annual rate</th><th className="pr-3">Basis</th><th className="pr-3">Benchmark used</th>
            <th className="pr-3">Source</th><th className="pr-3 text-right">Year fraction</th><th className="text-right">Unrounded interest</th>
          </tr></thead>
          <tbody>
            {row.segments.map((s) => (
              <tr key={s.start} className="border-t border-hairline/60 align-top">
                <td className="py-1 pr-3">{formatDate(s.start)} → {formatDate(s.end)}</td>
                <td className="num pr-3 text-right">{ratePct(s.annual_rate)}</td>
                <td className="pr-3">{s.rate_basis === 'INITIAL_RATE' ? 'Rate stated in the contract' : 'Benchmark + spread'}</td>
                <td className="pr-3">{s.benchmark_rate_percent ? `${s.benchmark_rate_percent}% effective ${formatDate(s.benchmark_effective_date)}, observed ${formatDate(s.benchmark_observation_date)} (reset ${formatDate(s.reset_date)})` : '—'}</td>
                <td className="pr-3">{s.benchmark_source_reference ?? '—'}</td>
                <td className="num pr-3 text-right">{s.year_fraction}</td>
                <td className="num text-right">{s.raw_interest}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
