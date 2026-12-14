import { useState } from 'react'
import { Info } from 'lucide-react'
import type { BalancePoint, ReconciliationException, ReviewerDecision } from '../../types/api'
import { Money } from '../common/Money'
import { ConfidenceBadge, SeverityBadge } from '../common/badges'
import { Badge, KeyValue } from '../common/ui'
import { DecisionForm, DecisionList } from '../audit/ReviewerDecisions'
import { NEUTRAL_NOTICE, TYPE_HELP } from '../../utils/exceptionCopy'
import { formatDate, formatDays, humanize } from '../../utils/format'

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="eyebrow border-b border-hairline pb-1">{title}</h3>
      {children}
    </section>
  )
}

function BalancePointCard({ bp, currency }: { bp: BalancePoint; currency: string }) {
  const rows: Array<[string, string]> = [
    ['Expected principal', bp.expected_principal_balance],
    ['Reconstructed principal', bp.reconstructed_principal_balance],
    ['Interest due', bp.interest_due],
    ['Fee due', bp.fee_due],
    ['Unapplied credit', bp.unapplied_credit],
    ['Advance reserve', bp.advance_instalment_reserve],
    ['Unreconciled reversal debit', bp.unreconciled_reversal_debit],
    ['Unreconciled refund debit', bp.unreconciled_refund_debit],
  ]
  return (
    <div className="rounded-md border border-hairline bg-white p-3">
      <p className="mb-2 flex flex-wrap items-center gap-2 text-xs">
        <Badge tone="rose">Point #{bp.sequence_number}</Badge>
        <span>{formatDate(bp.event_date)}</span>
        <span className="text-mauve-ink">{humanize(bp.source_kind)}</span>
        <span className="mono-id text-mauve-ink">{bp.source_reference}</span>
      </p>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-xs">
        {rows.map(([k, v]) => (
          <div key={k} className="flex items-baseline justify-between gap-2 border-b border-hairline/60 py-0.5">
            <dt className="text-mauve-ink">{k}</dt>
            <dd><Money value={v} currency={currency} /></dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

export function ExceptionDetail({
  ex,
  runId,
  currency,
  policyVersion,
  decisions,
  onRecorded,
}: {
  ex: ReconciliationException
  runId: string
  currency: string
  policyVersion: string
  decisions: ReviewerDecision[]
  onRecorded: (d: ReviewerDecision) => void
}) {
  const [raw, setRaw] = useState(false)
  const ev = ex.evidence
  const help = TYPE_HELP[ex.exception_type]
  const pt = ev.posted_transaction
  const se = ev.shadow_event
  const mine = decisions.filter((d) => d.exception_id === ex.exception_id)

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        <SeverityBadge severity={ex.severity} />
        <span className="flex items-center gap-1.5 text-xs text-mauve-ink">Confidence <ConfidenceBadge level={ex.confidence_level} /></span>
        <span className="mono-id ml-auto text-mauve-ink">{ex.exception_id}</span>
      </div>

      <Section title="Why this was raised">
        <p className="text-sm leading-relaxed text-ink">{ex.explanation}</p>
        <p className="flex gap-2 rounded bg-soft/50 p-2.5 text-xs leading-relaxed text-mauve-ink">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-deep" aria-hidden />
          <span><strong className="text-wine">{help?.label ?? humanize(ex.exception_type)}.</strong> {help?.meaning} {NEUTRAL_NOTICE}</span>
        </p>
      </Section>

      <Section title="Expected vs actual">
        <div className="grid grid-cols-[1fr_auto_1fr] items-stretch gap-3">
          <div className="rounded border-l-2 border-rose bg-soft/30 p-3">
            <p className="eyebrow">Expected</p>
            <p className="mt-1"><Money value={ex.expected_amount} currency={currency} className="font-display text-xl" /></p>
            <p className="text-xs text-mauve-ink">{formatDate(ex.expected_date)}</p>
          </div>
          <div className="twin-spine" aria-hidden />
          <div className="rounded border-l-2 border-wine bg-white p-3">
            <p className="eyebrow">Actual (lender)</p>
            <p className="mt-1"><Money value={ex.actual_amount} currency={currency} className="font-display text-xl" /></p>
            <p className="text-xs text-mauve-ink">{formatDate(ex.actual_date)}</p>
          </div>
        </div>
        <div className="rule-double mt-2 flex items-baseline justify-between px-1 py-2">
          <span className="text-sm font-medium text-wine">Financial impact</span>
          <span><Money value={ex.difference_amount} currency={currency} signed variance className="font-display text-xl" />{ex.difference_days != null && ex.difference_days !== 0 && <span className="ml-2 text-xs text-mauve-ink">{formatDays(ex.difference_days)}</span>}</span>
        </div>
      </Section>

      <Section title="Evidence & provenance">
        <KeyValue
          cols={1}
          items={[
            { k: 'Policy version', v: <span className="mono-id">{ev.policy_version ?? policyVersion}</span> },
            { k: 'Match', v: ev.match_id ? <span><span className="mono-id">{ev.match_id}</span>{ev.match_status ? <span className="ml-2 text-xs text-mauve-ink">{humanize(ev.match_status)}</span> : null}</span> : '—' },
          ]}
        />
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="rounded-md border border-hairline bg-white p-3 text-xs">
            <p className="eyebrow mb-1.5">Supporting transaction</p>
            {pt ? (
              <dl className="space-y-1">
                <div><dt className="inline text-mauve-ink">Source file: </dt><dd className="mono-id inline">{pt.source_file}</dd></div>
                <div><dt className="inline text-mauve-ink">Source row: </dt><dd className="num inline font-medium">#{pt.source_row_number}</dd></div>
                <div><dt className="inline text-mauve-ink">Reference: </dt><dd className="mono-id inline">{pt.external_reference ?? '—'}</dd></div>
                <div><dt className="inline text-mauve-ink">Type / date: </dt><dd className="inline">{humanize(pt.transaction_type)} · {formatDate(pt.transaction_date)}</dd></div>
                <div><dt className="inline text-mauve-ink">Amount: </dt><dd className="inline"><Money value={pt.amount} currency={pt.currency ?? currency} /></dd></div>
                <div><dt className="inline text-mauve-ink">Batch: </dt><dd className="mono-id inline">{pt.ingestion_batch_id}</dd></div>
                <div className="mono-id text-mauve">{pt.transaction_id}</div>
              </dl>
            ) : <p className="text-mauve-ink">No lender transaction is attached — the variance arises from the absence of one.</p>}
          </div>
          <div className="rounded-md border border-hairline bg-white p-3 text-xs">
            <p className="eyebrow mb-1.5">Shadow Ledger reference</p>
            {se ? (
              <dl className="space-y-1">
                <div><dt className="inline text-mauve-ink">Schedule ref: </dt><dd className="mono-id inline">{se.schedule_reference}</dd></div>
                <div><dt className="inline text-mauve-ink">Event: </dt><dd className="inline">{humanize(se.event_type)} · {formatDate(se.event_date)}</dd></div>
                <div><dt className="inline text-mauve-ink">Expected amount: </dt><dd className="inline"><Money value={se.expected_amount} currency={currency} /></dd></div>
                <div><dt className="inline text-mauve-ink">Expected closing principal: </dt><dd className="inline"><Money value={se.expected_closing_balance} currency={currency} /></dd></div>
                <div className="mono-id text-mauve">{se.event_id}</div>
              </dl>
            ) : <p className="text-mauve-ink">No expected event — the contract did not anticipate this posting.</p>}
          </div>
        </div>
      </Section>

      {(ev.balance_point_references?.length ?? 0) > 0 && (
        <Section title="Relevant balance point">
          <div className="space-y-2">{ev.balance_point_references!.map((bp) => <BalancePointCard key={bp.sequence_number} bp={bp} currency={currency} />)}</div>
        </Section>
      )}

      <button onClick={() => setRaw((r) => !r)} className="text-xs font-medium text-rose-deep hover:underline" aria-expanded={raw}>{raw ? 'Hide' : 'Show'} raw evidence JSON</button>
      {raw && <pre className="mono-id max-h-72 overflow-auto rounded bg-soft/50 p-3 text-ink">{JSON.stringify(ex.evidence, null, 2)}</pre>}

      <Section title="Reviewer decisions">
        <DecisionList decisions={mine} empty="No decisions recorded for this discrepancy yet." />
        <DecisionForm runId={runId} exceptionId={ex.exception_id} onRecorded={onRecorded} />
      </Section>
    </div>
  )
}
