import { useState } from 'react'
import { Calculator, Play } from 'lucide-react'
import { Badge, Button, Input, KeyValue, Panel, SkeletonRows, Stat } from '../common/ui'
import { DataTable } from '../common/DataTable'
import { Money } from '../common/Money'
import { useAsync } from '../../hooks/useAsync'
import { useMutation } from '../../hooks/useMutation'
import { useAuth } from '../../context/AuthContext'
import { useToast } from '../../context/ToastContext'
import { floatingApi } from '../../services/api'
import { describeError } from '../../services/http'
import { formatDate, humanize } from '../../utils/format'
import { ratePct } from '../../utils/floating'
import type { FloatingLedger, FloatingLedgerRow, ResetCheck, VerificationPeriod } from '../../types/floating'
import { Caveat, StepState } from './shared'
import { InterestCharts } from './charts'
import { CalculationTrace } from './Trace'

export function VerificationPanel({ contractId, version, onChanged }: { contractId: string; version: number; onChanged: () => void }) {
  const { canWrite } = useAuth()
  const toast = useToast()
  const ledger = useAsync((signal) => floatingApi.latestLedger(contractId, { signal }), [contractId, version])
  const ver = useAsync((signal) => floatingApi.latestVerification(contractId, { signal }), [contractId, version])
  const [asOf, setAsOf] = useState('')
  const [amountTol, setAmountTol] = useState('1.00')
  const [bps, setBps] = useState('5')
  const [window, setWindow] = useState('0')

  const [trace, setTrace] = useState<FloatingLedgerRow | null>(null)
  const gen = useMutation((signal) => floatingApi.generateLedger(contractId, { signal }))
  const run = useMutation((signal) =>
    floatingApi.verify(contractId, { as_of_date: asOf, amount_tolerance: amountTol, rate_tolerance_bps: bps, charge_window_days: Number(window) }, { signal }))

  const onGen = async () => {
    const r = await gen.run()
    if (r) { ledger.setData(r as FloatingLedger); toast.success('Shadow Ledger generated', `${r.instalments} instalments · fingerprint ${r.calculation_fingerprint.slice(0, 12)}`); onChanged() }
  }
  const onRun = async () => {
    const r = await run.run()
    if (r) { ver.setData(r); toast.success('Verification complete', `${r.totals.periods_with_interest_postings} period(s) compared`); onChanged() }
  }

  return (
    <div className="space-y-5">
      <Panel title="Independent floating-rate Shadow Ledger" eyebrow="Step 4a"
        actions={<Button variant="primary" icon={<Calculator className="h-4 w-4" />} loading={gen.pending} disabled={!canWrite} onClick={onGen}>Generate from confirmed terms</Button>}>
        <div className="space-y-3">
          <p className="text-sm text-mauve-ink">Built only from the confirmed terms and the loaded benchmark history. It never reads the lender statement.</p>
          {gen.error != null && <p role="alert" className="text-sm text-crit">{describeError(gen.error)}</p>}
          {ledger.loading && !ledger.data ? <SkeletonRows rows={3} /> : ledger.data ? (
            <>
              <div className="grid gap-4 sm:grid-cols-3">
                <Stat label="Instalments" value={ledger.data.instalments} sub={ledger.data.cleared ? 'Balance clears' : 'Not cleared within the cap'} />
                <Stat label="Total interest" value={<Money value={ledger.data.total_interest} />} />
                <Stat label="Fingerprint" value={<span className="text-base">{ledger.data.calculation_fingerprint.slice(0, 16)}…</span>} sub="Same inputs always give the same value" />
              </div>
              <DataTable
                caption="Expected floating-rate ledger"
                rows={ledger.data.rows}
                rowKey={(r) => String(r.instalment_number)}
                pageSize={12}
                onRowClick={(r) => setTrace(r)}
                selectedKey={trace ? String(trace.instalment_number) : null}
                columns={[
                  { key: 'n', header: '#', render: (r) => r.instalment_number },
                  { key: 'due', header: 'Due', render: (r) => formatDate(r.due_date) },
                  { key: 'rate', header: 'Rate', align: 'right', render: (r) => <span className="num">{ratePct(r.rate_at_period_start)}</span> },
                  { key: 'open', header: 'Opening', align: 'right', hideBelow: 'md', render: (r) => <Money value={r.opening_balance} /> },
                  { key: 'int', header: 'Interest', align: 'right', render: (r) => <Money value={r.interest_component} /> },
                  { key: 'pay', header: 'Payment', align: 'right', render: (r) => <Money value={r.scheduled_payment} /> },
                  { key: 'close', header: 'Closing', align: 'right', render: (r) => <Money value={r.closing_balance} /> },
                  { key: 'rs', header: 'Reset', hideBelow: 'lg', render: (r) => (r.emi_recalculated ? <Badge tone="neutral">EMI recalculated</Badge> : '') },
                ]}
              />
              <p className="text-xs text-mauve-ink">Click a row to see its calculation trace: the rate segments, benchmark points and sources behind the interest.</p>
              {trace && <CalculationTrace row={trace} onClose={() => setTrace(null)} />}
            </>
          ) : ledger.error != null ? (
            <StepState error={ledger.error} onRetry={ledger.reload} notYet="No Shadow Ledger yet. Confirm the rate terms, then generate it." />
          ) : null}
        </div>
      </Panel>

      <Panel title="Compare lender-charged interest" eyebrow="Step 4b">
        <div className="space-y-4">
          <Caveat>
            Uses the <code>INTEREST_CHARGE</code> rows of your imported statement. The implied rate divides interest charged by the <strong>expected</strong> opening
            balance, because the statement may not show the lender&apos;s balance. Observations are possibilities, not findings.
          </Caveat>
          <div className="grid gap-3 sm:grid-cols-4">
            <Input label="As-of date" type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} required />
            <Input label="Amount tolerance" inputMode="decimal" value={amountTol} onChange={(e) => setAmountTol(e.target.value)} />
            <Input label="Rate tolerance (bp)" inputMode="decimal" value={bps} onChange={(e) => setBps(e.target.value)} />
            <Input label="Charge window (days, 0–10)" inputMode="numeric" value={window} onChange={(e) => setWindow(e.target.value)} />
          </div>
          <Button variant="primary" icon={<Play className="h-4 w-4" />} loading={run.pending} disabled={!asOf || !canWrite} onClick={onRun}>Run verification</Button>
          {run.error != null && <p role="alert" className="text-sm text-crit">{describeError(run.error)}</p>}

          {ver.loading && !ver.data ? <SkeletonRows rows={4} /> : ver.data ? (
            <div className="space-y-4">
              <KeyValue cols={3} items={[
                { k: 'As of', v: formatDate(ver.data.as_of_date) },
                { k: 'Periods with posted interest', v: `${ver.data.totals.periods_with_interest_postings} of ${ver.data.totals.periods_checked}` },
                { k: 'Verified difference (statement − expected)', v: <Money value={ver.data.totals.verified_statement_difference} signed variance /> },
              ]} />
              {ver.data.warnings.map((w) => <p key={w} className="text-sm text-warn" role="status">{w}</p>)}
              <InterestCharts periods={ver.data.periods} />
              <ResetChecks checks={ver.data.reset_checks} />
              {ver.data.rate_changes_outside_reset_schedule.map((c) => (
                <div key={`${c.from_instalment}-${c.to_instalment}`} className="rounded border border-hairline bg-soft p-3 text-sm">
                  <Badge tone="warn">Rate change outside the reset schedule</Badge> instalments {c.from_instalment} → {c.to_instalment}: {c.change_bps} bp.
                  <p className="mt-1 text-xs">{c.statement}</p>
                </div>
              ))}
              {ver.data.rate_observations.map((o, i) => (
                <div key={i} className="rounded border border-hairline bg-soft p-3 text-sm">
                  <Badge tone="warn">{humanize(o.kind)}</Badge>
                  <p className="mt-1.5">{o.statement}</p>
                </div>
              ))}
              <DataTable<VerificationPeriod>
                caption="Interest by instalment period"
                rows={ver.data.periods}
                rowKey={(p) => String(p.instalment_number)}
                pageSize={12}
                columns={[
                  { key: 'n', header: '#', render: (p) => p.instalment_number },
                  { key: 'due', header: 'Due', render: (p) => formatDate(p.due_date) },
                  { key: 'er', header: 'Expected rate', align: 'right', hideBelow: 'md', render: (p) => <span className="num">{ratePct(p.expected_annual_rate)}</span> },
                  { key: 'ir', header: 'Implied rate', align: 'right', hideBelow: 'md', render: (p) => <span className="num">{ratePct(p.implied_annual_rate)}</span> },
                  { key: 'ei', header: 'Expected', align: 'right', render: (p) => <Money value={p.expected_interest} /> },
                  { key: 'ci', header: 'Charged', align: 'right', render: (p) => <Money value={p.charged_interest} /> },
                  { key: 'd', header: 'Difference', align: 'right', render: (p) => <Money value={p.difference} signed variance /> },
                  { key: 'c', header: 'Result', render: (p) => (
                    <Badge tone={p.classification === 'CONTRACTUALLY_EXPLAINED' ? 'ok' : 'warn'}>{p.classification === 'CONTRACTUALLY_EXPLAINED' ? 'Explained by contract' : humanize(p.status)}</Badge>
                  ) },
                ]}
              />
            </div>
          ) : ver.error != null ? (
            <StepState error={ver.error} onRetry={ver.reload} notYet="No verification has been run yet." />
          ) : null}
        </div>
      </Panel>
    </div>
  )
}

const RESET_TEXT: Record<ResetCheck['status'], { text: string; tone: 'ok' | 'warn' | 'neutral' }> = {
  FOLLOWED_EXPECTED_RATE: { text: 'Charged rate followed the reset', tone: 'ok' },
  STILL_AT_PREVIOUS_RATE: { text: 'Still at the previous rate', tone: 'warn' },
  NEITHER_RATE: { text: 'Matches neither rate', tone: 'warn' },
  NO_STATEMENT_DATA: { text: 'No interest posted to check', tone: 'neutral' },
  NO_CHANGE_EXPECTED: { text: 'No change expected', tone: 'neutral' },
}

function ResetChecks({ checks }: { checks: ResetCheck[] }) {
  if (checks.length === 0) return <p className="text-sm text-mauve-ink">No contractual reset falls on or before the as-of date.</p>
  return (
    <DataTable<ResetCheck>
      caption="Reset verification: what each reset should have done, and whether the interest charged followed it"
      rows={checks}
      rowKey={(c) => c.reset_date}
      columns={[
        { key: 'd', header: 'Reset date', render: (c) => formatDate(c.reset_date) },
        { key: 'b', header: 'Benchmark used', hideBelow: 'md', render: (c) => (c.benchmark_rate_percent ? `${c.benchmark_rate_percent}% (effective ${formatDate(c.benchmark_effective_date)})` : '—') },
        { key: 'src', header: 'Source', hideBelow: 'lg', render: (c) => c.benchmark_source_reference ?? '—' },
        { key: 'chg', header: 'Expected change', align: 'right', render: (c) => `${ratePct(c.previous_annual_rate)} → ${ratePct(c.expected_new_annual_rate)}` },
        { key: 'imp', header: 'Implied after reset', align: 'right', render: (c) => ratePct(c.implied_annual_rate_in_that_period) },
        { key: 'st', header: 'Result', render: (c) => <Badge tone={RESET_TEXT[c.status].tone}>{RESET_TEXT[c.status].text}</Badge> },
      ]}
    />
  )
}
