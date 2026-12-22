import { useState } from 'react'
import { Bug, CheckCircle2, HelpCircle, Search } from 'lucide-react'
import { Badge, Button, Panel, type Tone } from '../common/ui'
import { DataTable } from '../common/DataTable'
import { Money } from '../common/Money'
import { useMutation } from '../../hooks/useMutation'
import { useAuth } from '../../context/AuthContext'
import { faultDebugApi } from '../../services/api'
import { describeError } from '../../services/http'
import type { FaultDebugResponse, FaultHypothesisResponse } from '../../types/rules'

function fitTone(fit: FaultHypothesisResponse['fit_status']): Tone {
  if (fit === 'EXACT_MATCH') return 'ok'
  if (fit === 'PARTIAL_FIT') return 'warn'
  return 'neutral'
}

export function FaultDebuggerPanel({ loanId, currency = 'INR' }: { loanId: string; currency?: string }) {
  const { canWrite } = useAuth()
  const [res, setRes] = useState<FaultDebugResponse | undefined>(undefined)
  const dbg = useMutation((signal) => faultDebugApi.debugLoan(loanId, {}, { signal }))

  const runDebug = async () => {
    const out = await dbg.run()
    if (out) setRes(out)
  }

  return (
    <Panel
      eyebrow="Counterfactual Causal Attribution"
      title="7-Fault Causal Debugger"
      actions={
        <Button
          size="sm"
          variant="primary"
          icon={<Bug className="h-3.5 w-3.5" />}
          loading={dbg.pending}
          disabled={!canWrite}
          onClick={runDebug}
        >
          Run Fault Debugger
        </Button>
      }
      bodyClassName="!px-4 sm:!px-5"
    >
      {Boolean(dbg.error) && (
        <p role="alert" className="mb-4 rounded border border-crit/30 bg-crit-bg px-3 py-2 text-xs text-crit">
          {describeError(dbg.error)}
        </p>
      )}

      {!res ? (
        <div className="flex items-start gap-3 rounded-lg border border-dashed border-hairline bg-soft/40 p-4 text-sm text-mauve-ink">
          <Search className="mt-0.5 h-5 w-5 shrink-0 text-rose-deep" aria-hidden />
          <p>
            Tests parameterized rule mutations across all 7 defect mechanisms (wrong start date, full-month for partial month,
            ignored advance payment, delayed reset, penal capitalisation, unexpected fee, and wrong allocation order) to rank
            the minimal causal explanation down to ₹0.01.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-3">
            <div className="rounded-lg border border-hairline bg-soft/60 p-3">
              <p className="text-xs text-mauve-ink">Expected Baseline</p>
              <p className="mt-0.5 text-lg font-semibold text-ink"><Money value={res.expected_baseline_total} currency={currency} /></p>
            </div>
            <div className="rounded-lg border border-hairline bg-soft/60 p-3">
              <p className="text-xs text-mauve-ink">Observed Statement Total</p>
              <p className="mt-0.5 text-lg font-semibold text-ink"><Money value={res.observed_statement_total} currency={currency} /></p>
            </div>
            <div className="rounded-lg border border-warn/35 bg-warn-bg/60 p-3">
              <p className="text-xs text-mauve-ink">Observed Variance</p>
              <p className="mt-0.5 text-lg font-semibold text-warn"><Money value={res.observed_variance} currency={currency} /></p>
            </div>
          </div>

          {res.top_hypothesis && (
            <div
              role="status"
              className={`rounded-lg border p-3.5 text-sm ${
                res.top_hypothesis.fit_status === 'EXACT_MATCH'
                  ? 'border-ok/35 bg-ok-bg text-ink'
                  : 'border-hairline bg-soft/40 text-ink'
              }`}
            >
              <div className="flex flex-wrap items-center gap-2">
                {res.top_hypothesis.fit_status === 'EXACT_MATCH' ? (
                  <CheckCircle2 className="h-4 w-4 text-ok" aria-hidden />
                ) : (
                  <HelpCircle className="h-4 w-4 text-mauve" aria-hidden />
                )}
                <span className="font-semibold">Top Hypothesis: {res.top_hypothesis.fault_code}</span>
                <Badge tone={fitTone(res.top_hypothesis.fit_status)}>{res.top_hypothesis.fit_status}</Badge>
              </div>
              <p className="mt-1 text-xs leading-relaxed text-mauve-ink">
                {res.top_hypothesis.plain_language_evidence}
              </p>
            </div>
          )}

          <DataTable<FaultHypothesisResponse>
            caption="Ranked counterfactual fault hypotheses"
            rows={res.hypotheses}
            rowKey={(h) => h.fault_code}
            columns={[
              { key: 'rank', header: '#', render: (h) => <span className="num font-semibold">#{h.rank}</span> },
              {
                key: 'code',
                header: 'Fault Mechanism',
                render: (h) => (
                  <div>
                    <span className="mono-id font-medium text-wine">{h.fault_code}</span>
                    <p className="text-xs text-mauve-ink">{h.fault_name}</p>
                  </div>
                ),
              },
              { key: 'fit', header: 'Fit', render: (h) => <Badge tone={fitTone(h.fit_status)}>{h.fit_status}</Badge> },
              { key: 'exp', header: 'Explained', align: 'right', render: (h) => <Money value={h.explained_variance} currency={currency} /> },
              { key: 'res', header: 'Residual', align: 'right', render: (h) => <Money value={h.residual_variance} currency={currency} /> },
              { key: 'ev', header: 'Plain-Language Evidence', hideBelow: 'md', render: (h) => <span className="text-xs text-mauve-ink">{h.plain_language_evidence}</span> },
            ]}
          />
        </div>
      )}
    </Panel>
  )
}
