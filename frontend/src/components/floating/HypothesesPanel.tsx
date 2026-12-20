import { Search } from 'lucide-react'
import { Badge, Button, Panel, SkeletonRows } from '../common/ui'
import { useAsync } from '../../hooks/useAsync'
import { useMutation } from '../../hooks/useMutation'
import { useAuth } from '../../context/AuthContext'
import { useToast } from '../../context/ToastContext'
import { floatingApi } from '../../services/api'
import { describeError } from '../../services/http'
import { humanize } from '../../utils/format'
import { STATUS_TEXT, STATUS_TONE } from '../../utils/floating'
import { Money } from '../common/Money'
import { Caveat, StepState } from './shared'

export function HypothesesPanel({ contractId, version, onChanged }: { contractId: string; version: number; onChanged: () => void }) {
  const { canWrite } = useAuth()
  const toast = useToast()
  const att = useAsync((signal) => floatingApi.latestAttribution(contractId, { signal }), [contractId, version])
  const run = useMutation((signal) => floatingApi.attribute(contractId, { signal }))
  const onRun = async () => {
    const r = await run.run()
    if (r) { att.setData(r); toast.success('Explanations tested', r.conclusion.status.toLowerCase().replace(/_/g, ' ')); onChanged() }
  }
  return (
    <Panel title="Possible explanations" eyebrow="Step 6"
      actions={<Button variant="primary" icon={<Search className="h-4 w-4" />} loading={run.pending} disabled={!canWrite} onClick={onRun}>Test explanations</Button>}>
      <div className="space-y-4">
        <Caveat>
          Each explanation is a full re-calculation of the loan under an altered assumption, compared with the interest on your statement. A fit shows an
          explanation is arithmetically consistent, <strong>not that it happened</strong>. Several can fit equally. Nothing here is a finding against the lender.
        </Caveat>
        {run.error != null && <p role="alert" className="text-sm text-crit">{describeError(run.error)}</p>}
        {att.loading && !att.data ? <SkeletonRows rows={5} /> : att.data ? (
          <>
            <div className="rounded border border-hairline bg-soft p-3">
              <Badge tone={att.data.conclusion.status.includes('FITTING_EXPLANATION') && att.data.conclusion.status !== 'NO_FITTING_EXPLANATION' ? 'ok' : 'neutral'}>{humanize(att.data.conclusion.status)}</Badge>
              <p className="mt-1.5 text-sm">{att.data.conclusion.statement}</p>
            </div>
            {att.data.warnings.map((w) => <p key={w} className="text-sm text-warn" role="status">{w}</p>)}
            <ul className="space-y-3">
              {att.data.hypotheses.map((h) => (
                <li key={h.hypothesis_id} className="rounded border border-hairline p-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="num font-semibold text-wine">{h.hypothesis_id}</span>
                    <Badge tone={STATUS_TONE[h.status]}>{STATUS_TEXT[h.status]}</Badge>
                    <span className="text-xs text-mauve-ink">{h.periods_explained} of {h.periods_observed} periods reproduced · largest residual <Money value={h.max_absolute_residual} /></span>
                  </div>
                  <ul className="mt-2 list-disc pl-5 text-sm">{h.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
                  {Object.keys(h.fitted_parameters).length > 0 && (
                    <p className="mt-1 text-xs text-mauve-ink">Fitted from the statement: {Object.entries(h.fitted_parameters).map(([k, v]) => `${humanize(k)} = ${v}`).join(' · ')}</p>
                  )}
                  <p className="mt-2 text-sm">{h.why}</p>
                  {h.indistinguishable_from.length > 0 && <p className="mt-1 text-sm text-warn">Cannot be told apart, on this statement, from {h.indistinguishable_from.join(', ')}.</p>}
                  {h.status === 'FITS_ALL_OBSERVED_PERIODS' && h.evidence_needed_to_distinguish.length > 0 && (
                    <div className="mt-2 text-sm">
                      <p className="eyebrow">Evidence that would help</p>
                      <ul className="list-disc pl-5">{h.evidence_needed_to_distinguish.map((e) => <li key={e}>{e}</li>)}</ul>
                    </div>
                  )}
                  <p className="mt-2 text-xs text-mauve-ink">
                    Estimated effect over the observed periods if this were true: <Money value={h.estimated_impact.observed_periods_total_effect} signed />
                  </p>
                </li>
              ))}
            </ul>
            <p className="text-xs text-mauve-ink">{att.data.disclaimer}</p>
          </>
        ) : att.error != null ? (
          <StepState error={att.error} onRetry={att.reload} notYet="Not run yet. Run a verification first, then test explanations." />
        ) : null}
      </div>
    </Panel>
  )
}
