import type { ReconciliationRunSummary } from '../../types/api'
import { formatDate, formatDateTime, humanize } from '../../utils/format'
import { signOf } from '../../utils/decimal'
import { Money } from '../common/Money'
import { StatusBadge } from '../common/badges'
import { Panel, Stat } from '../common/ui'

/** Closing-balance comparison laid out like a ledger total: expected / reconstructed / difference (double-ruled). */
export function BalanceTotals({ run, currency }: { run: ReconciliationRunSummary; currency: string }) {
  const s = signOf(run.balance_difference)
  return (
    <div className="rounded-md border border-hairline bg-white p-4">
      <p className="eyebrow mb-3">Closing principal as of {formatDate(run.as_of_date)}</p>
      <dl className="space-y-2 text-sm">
        <div className="flex items-baseline justify-between gap-4">
          <dt className="text-mauve-ink">Expected <span className="text-xs">(Shadow Ledger)</span></dt>
          <dd><Money value={run.expected_closing_balance} currency={currency} className="text-base" /></dd>
        </div>
        <div className="flex items-baseline justify-between gap-4">
          <dt className="text-mauve-ink">Reconstructed <span className="text-xs">(from lender activity)</span></dt>
          <dd><Money value={run.reconstructed_closing_balance} currency={currency} className="text-base" /></dd>
        </div>
        <div className="rule-double flex items-baseline justify-between gap-4 py-2">
          <dt className="font-medium text-wine">Difference</dt>
          <dd><Money value={run.balance_difference} currency={currency} signed className={`font-display text-xl ${s === 0 ? 'text-ok' : 'text-crit'}`} /></dd>
        </div>
      </dl>
      <p className="mt-2 text-xs text-mauve-ink">
        {s === 0 ? 'Reconstructed principal agrees with the expected ledger.' : s > 0 ? 'Reconstructed principal is higher than expected — the borrower owes more than the contract implies.' : 'Reconstructed principal is lower than expected.'}
      </p>
    </div>
  )
}

export function RunSummary({ run, currency }: { run: ReconciliationRunSummary; currency: string }) {
  return (
    <Panel
      eyebrow="Run result"
      title={<span className="flex flex-wrap items-center gap-3"><span className="mono-id text-base">{run.run_id}</span><StatusBadge status={run.status} />{run.is_latest && <span className="text-xs font-normal text-mauve-ink">latest run</span>}</span>}
      actions={<span className="text-xs text-mauve-ink">Completed {formatDateTime(run.completed_at)}</span>}
    >
      <div className="grid gap-6 lg:grid-cols-[1fr_22rem]">
        <div className="grid grid-cols-2 content-start gap-x-6 gap-y-5 sm:grid-cols-3">
          <Stat label="Expected events" value={run.total_expected_events} />
          <Stat label="Posted transactions" value={run.total_posted_transactions} />
          <Stat label="Matched" value={run.matched_count} tone="ok" />
          <Stat label="Unmatched expected" value={run.unmatched_expected_count} tone={run.unmatched_expected_count ? 'crit' : undefined} />
          <Stat label="Unmatched posted" value={run.unmatched_posted_count} tone={run.unmatched_posted_count ? 'crit' : undefined} />
          <Stat label="Discrepancies" value={run.exception_count} tone={run.exception_count ? 'warn' : 'ok'} />
          <div className="col-span-full border-t border-hairline pt-3 text-xs text-mauve-ink">
            As of {formatDate(run.as_of_date)} · Shadow run <span className="mono-id">{run.shadow_ledger_run_id}</span> · {run.ingestion_batch_id ? <>batch <span className="mono-id">{run.ingestion_batch_id}</span></> : 'all imported transactions'} · policy v{run.policy_version}
            <br />
            Excess payments: {humanize(run.excess_payment_handling)} · Reversals: {humanize(run.ambiguous_reversal_policy)} · Disbursement: {humanize(run.disbursement_mode)}
          </div>
        </div>
        <BalanceTotals run={run} currency={currency} />
      </div>
    </Panel>
  )
}
