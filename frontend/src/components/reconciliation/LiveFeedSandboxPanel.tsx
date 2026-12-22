import { useState } from 'react'
import { Activity, RefreshCw, Zap } from 'lucide-react'
import { Badge, Button, Panel, Select } from '../common/ui'
import { DataTable } from '../common/DataTable'
import { Money } from '../common/Money'
import { useAsync } from '../../hooks/useAsync'
import { useMutation } from '../../hooks/useMutation'
import { useAuth } from '../../context/AuthContext'
import { useToast } from '../../context/ToastContext'
import { webhooksApi } from '../../services/api'
import { describeError } from '../../services/http'
import { formatDate } from '../../utils/format'
import type { SimulateBatchResponse, WebhookIngestResponse, WebhookProvider } from '../../types/webhooks'

const PROVIDERS: Array<{ v: WebhookProvider; label: string }> = [
  { v: 'razorpay_enach', label: 'Razorpay e-NACH' },
  { v: 'cashfree_autocollect', label: 'Cashfree AutoCollect' },
  { v: 'lms_webhook', label: 'LMS Webhook Push' },
]

export function LiveFeedSandboxPanel({ loanId, currency = 'INR' }: { loanId: string; currency?: string }) {
  const { canWrite } = useAuth()
  const toast = useToast()
  const [provider, setProvider] = useState<WebhookProvider>('razorpay_enach')
  const [batchSummary, setBatchSummary] = useState<SimulateBatchResponse | undefined>(undefined)

  const feed = useAsync((signal) => webhooksApi.listEvents(loanId, { signal }), [loanId])
  const sim = useMutation((signal) =>
    webhooksApi.simulateBatch({ loan_id: loanId, provider }, { signal }),
  )

  const runSimulation = async () => {
    const out = await sim.run()
    if (out) {
      setBatchSummary(out)
      feed.reload()
      toast.success(
        'Sandbox batch processed',
        `${out.ingested_count} ingested · ${out.duplicate_ignored_count} duplicate ignored`,
      )
    }
  }

  const rows: Array<WebhookIngestResponse & { _rowKey: string }> = (
    batchSummary ? [...batchSummary.results, ...(feed.data?.events ?? []).filter((e) => !batchSummary.results.some((r) => r.event_uid === e.event_uid))] : (feed.data?.events ?? [])
  ).map((ev, idx) => ({
    ...ev,
    _rowKey: `${ev.event_uid}-${ev.status}-${idx}`,
  }))

  return (
    <Panel
      eyebrow="Phase 2 · Real-time sandbox"
      title="Live Feed Sandbox"
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <Select
            label="Provider"
            value={provider}
            onChange={(e) => setProvider(e.target.value as WebhookProvider)}
            className="w-44"
          >
            {PROVIDERS.map((p) => (
              <option key={p.v} value={p.v}>{p.label}</option>
            ))}
          </Select>
          <Button
            size="sm"
            variant="secondary"
            icon={<RefreshCw className="h-3.5 w-3.5" />}
            loading={feed.loading}
            onClick={feed.reload}
          >
            Refresh
          </Button>
          <Button
            size="sm"
            variant="primary"
            icon={<Zap className="h-3.5 w-3.5" />}
            loading={sim.pending}
            disabled={!canWrite}
            onClick={runSimulation}
          >
            Simulate EMI &amp; Bounce Batch
          </Button>
        </div>
      }
      bodyClassName="!px-4 sm:!px-5"
    >
      {Boolean(sim.error || feed.error) && (
        <p role="alert" className="mb-3 rounded border border-crit/30 bg-crit-bg px-3 py-2 text-xs text-crit">
          {describeError(sim.error ?? feed.error)}
        </p>
      )}

      {batchSummary && (
        <div className="mb-4 flex flex-wrap items-center gap-2 rounded-lg border border-hairline bg-soft/60 px-3.5 py-2.5 text-xs">
          <Activity className="h-4 w-4 text-sage" aria-hidden />
          <span className="font-medium text-ink">Last batch for {batchSummary.loan_id}:</span>
          <Badge tone="ok">{batchSummary.ingested_count} INGESTED</Badge>
          <Badge tone="warn">{batchSummary.duplicate_ignored_count} DUPLICATE_IGNORED</Badge>
          <span className="text-mauve-ink">
            (1 EMI debit + 1 NACH bounce with 18% GST + 1 idempotent duplicate retry)
          </span>
        </div>
      )}

      {rows.length === 0 ? (
        <p className="py-6 text-center text-sm text-mauve-ink">
          No webhook events yet for <span className="mono-id text-wine">{loanId}</span>. Click{' '}
          <strong>Simulate EMI &amp; Bounce Batch</strong> to test real-time e-NACH ingestion and duplicate idempotency.
        </p>
      ) : (
        <DataTable<WebhookIngestResponse & { _rowKey: string }>
          caption="Sandbox webhook event feed"
          rows={rows}
          rowKey={(r) => r._rowKey}
          columns={[
            {
              key: 'status',
              header: 'Status',
              render: (r) => (
                <Badge tone={r.status === 'INGESTED' ? 'ok' : 'warn'}>{r.status}</Badge>
              ),
            },
            { key: 'date', header: 'Date', render: (r) => formatDate(r.event_date) },
            {
              key: 'type',
              header: 'Event',
              render: (r) => (
                <div>
                  <span className="mono-id font-medium text-wine">{r.event_type}</span>
                  <p className="text-xs text-mauve-ink">{r.provider}</p>
                </div>
              ),
            },
            {
              key: 'bounce',
              header: 'Bounce / Token',
              render: (r) => (
                <div className="space-y-0.5 text-xs">
                  {r.bounce_reason_code ? (
                    <Badge tone="crit">{r.bounce_reason_code}</Badge>
                  ) : (
                    <span className="text-mauve">—</span>
                  )}
                  {r.umrn_token && <p className="mono-id text-[0.72rem] text-mauve-ink">{r.umrn_token}</p>}
                </div>
              ),
            },
            {
              key: 'amt',
              header: 'Total (incl. GST)',
              align: 'right',
              render: (r) => (
                <div>
                  <Money value={r.total_amount_with_gst} currency={currency} />
                  {r.gst_amount && (
                    <p className="text-[0.72rem] text-mauve-ink">incl. ₹{r.gst_amount} GST</p>
                  )}
                </div>
              ),
            },
            {
              key: 'ref',
              header: 'Correlation / Ref',
              hideBelow: 'md',
              render: (r) => (
                <div className="mono-id text-xs text-mauve-ink">
                  <p>{r.correlation_id}</p>
                  <p className="text-mauve">{r.reference_id}</p>
                </div>
              ),
            },
          ]}
        />
      )}
    </Panel>
  )
}
