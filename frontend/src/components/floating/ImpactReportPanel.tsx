import { FileDown, FileText } from 'lucide-react'
import { useState } from 'react'
import { Badge, Button, Panel, SkeletonRows, Stat } from '../common/ui'
import { DataTable } from '../common/DataTable'
import { Money } from '../common/Money'
import { useAsync } from '../../hooks/useAsync'
import { useMutation } from '../../hooks/useMutation'
import { useAuth } from '../../context/AuthContext'
import { useToast } from '../../context/ToastContext'
import { floatingApi } from '../../services/api'
import { describeError, downloadFile } from '../../services/http'
import { formatDate, formatDateTime } from '../../utils/format'
import type { FloatingReport } from '../../types/floating'
import { Caveat, StepState } from './shared'
import { ImpactChart } from './charts'

export function ImpactPanel({ contractId, version }: { contractId: string; version: number }) {
  const imp = useAsync((signal) => floatingApi.impact(contractId, { signal }), [contractId, version])
  if (imp.loading) return <SkeletonRows rows={6} />
  if (imp.error != null) return <StepState error={imp.error} onRetry={imp.reload} notYet="Run a verification first." />
  const d = imp.data
  if (!d) return null
  return (
    <div className="space-y-5">
      <Panel title="Verified difference" eyebrow="From your statement">
        <div className="space-y-4">
          <Caveat>{d.verified.basis}. Periods with no posted interest are not included.</Caveat>
          <div className="grid gap-4 sm:grid-cols-3">
            <Stat label="Net difference" value={<Money value={d.verified.net_difference} signed variance />} sub={`${d.verified.periods_compared} period(s)`} emphasize />
            <Stat label="Charged above expected" value={<Money value={d.verified.total_charged_above_expected} />} />
            <Stat label="Charged below expected" value={<Money value={d.verified.total_charged_below_expected} />} />
          </div>
          <ul className="list-disc pl-5 text-sm text-mauve-ink">{d.verified.not_verifiable_from_statement.map((x) => <li key={x}>{x}</li>)}</ul>
          <ImpactChart impact={d} />
          <p className="text-xs text-mauve-ink">Solid line: verified cumulative difference from your statement. Dashed lines: cumulative effect if a tested explanation were true (estimates, not additive).</p>
          <DataTable
            caption="Month-wise verified difference"
            rows={d.verified.month_wise}
            rowKey={(r) => String(r.instalment_number)}
            pageSize={12}
            columns={[
              { key: 'n', header: '#', render: (r) => r.instalment_number },
              { key: 'due', header: 'Due', render: (r) => formatDate(r.due_date) },
              { key: 'e', header: 'Expected', align: 'right', render: (r) => <Money value={r.expected_interest} /> },
              { key: 'c', header: 'Charged', align: 'right', render: (r) => <Money value={r.charged_interest} /> },
              { key: 'd', header: 'Difference', align: 'right', render: (r) => <Money value={r.difference} signed variance /> },
              { key: 'cum', header: 'Cumulative', align: 'right', render: (r) => <Money value={r.cumulative_difference} signed variance /> },
            ]}
          />
        </div>
      </Panel>
      <Panel title="Estimated scenarios" eyebrow="Hypothetical: only if the explanation is true">
        <div className="space-y-3">
          <p className="text-sm text-mauve-ink">{d.scenario_note}</p>
          {d.estimated_scenarios.length > 0 && (
            <DataTable
              caption="Estimated impact by scenario"
              rows={d.estimated_scenarios}
              rowKey={(s) => s.hypothesis_id}
              columns={[
                { key: 'id', header: 'ID', render: (s) => s.hypothesis_id },
                { key: 'a', header: 'Assumption', render: (s) => s.assumptions.join(' + ') },
                { key: 's', header: 'Status', hideBelow: 'md', render: (s) => <Badge tone={s.status === 'PARTIAL' ? 'warn' : 'ok'}>{s.status === 'PARTIAL' ? 'Partial fit' : 'Fits'}</Badge> },
                { key: 'o', header: 'Observed periods', align: 'right', render: (s) => <Money value={s.observed_periods_effect_vs_contract} signed /> },
                { key: 'p', header: 'Outstanding principal', align: 'right', hideBelow: 'lg', render: (s) => <Money value={s.estimated_outstanding_principal_effect} signed /> },
                { key: 'w', header: 'Whole-loan interest', align: 'right', hideBelow: 'lg', render: (s) => <Money value={s.whole_loan_interest_effect} signed /> },
              ]}
            />
          )}
        </div>
      </Panel>
    </div>
  )
}

export function ReportPanel({ contractId, onChanged }: { contractId: string; onChanged: () => void }) {
  const { canWrite } = useAuth()
  const toast = useToast()
  const [fresh, setFresh] = useState<FloatingReport | null>(null)
  const stored = useAsync((signal) => floatingApi.latestReport(contractId, { signal }), [contractId])
  const rep = fresh ?? stored.data ?? null
  const [dlError, setDlError] = useState<string | null>(null)
  const gen = useMutation((signal) => floatingApi.generateReport(contractId, { signal }))
  const onGen = async () => {
    const r = await gen.run()
    if (r) { setFresh(r); toast.success('Report generated', r.report_id); onChanged() }
  }
  const dl = async (format: 'json' | 'html') => {
    if (!rep) return
    setDlError(null)
    try { await downloadFile(floatingApi.reportPath(contractId), `${rep.report_id}.${format}`, { report_id: rep.report_id, format }) }
    catch (e) { setDlError(describeError(e)) }
  }
  return (
    <Panel title="Explainable audit report" eyebrow="Step 8" actions={<Button variant="primary" icon={<FileText className="h-4 w-4" />} loading={gen.pending} disabled={!canWrite} onClick={onGen}>Generate report</Button>}>
      <div className="space-y-4">
        <Caveat>
          The report is built from your latest stored runs and saved with a SHA-256 hash. It is factual and transparent, lists the evidence still missing and questions
          you may put to the lender, and is <strong>not legal advice</strong>. RBI references appear only as the source references you supplied.
        </Caveat>
        {gen.error != null && <p role="alert" className="text-sm text-crit">{describeError(gen.error)}</p>}
        {rep && (
          <div className="space-y-3">
            <p className="text-sm">{fresh ? 'New report' : 'Latest stored report'} <span className="num font-semibold">{rep.report_id}</span> · {formatDateTime(rep.generated_at)} · SHA-256 <span className="num text-xs">{rep.content_sha256.slice(0, 20)}…</span></p>
            <ol className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">{rep.sections.map((s) => <li key={s.number}>{s.number}. {s.title}</li>)}</ol>
            <div className="flex flex-wrap gap-2">
              <Button variant="secondary" icon={<FileDown className="h-4 w-4" />} onClick={() => dl('html')}>Download HTML (print to PDF)</Button>
              <Button variant="secondary" icon={<FileDown className="h-4 w-4" />} onClick={() => dl('json')}>Download JSON</Button>
            </div>
            {dlError && <p role="alert" className="text-sm text-crit">{dlError}</p>}
          </div>
        )}
        {!rep && !gen.pending && !stored.loading && <p className="text-sm text-mauve-ink">Generate a report after the earlier steps. A report needs confirmed terms, a Shadow Ledger and a verification run.</p>}
      </div>
    </Panel>
  )
}
