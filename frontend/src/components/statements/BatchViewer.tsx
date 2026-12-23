import { useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { api } from '../../services/api'
import { useAsync } from '../../hooks/useAsync'
import type { DuplicateRowNotice, IngestionBatch, PostedTransaction, RowValidationError } from '../../types/api'
import { DataTable } from '../common/DataTable'
import { ErrorState, Panel, SkeletonRows, Stat, Tabs, Badge } from '../common/ui'
import { ImportStatusBadge } from '../common/badges'
import { Money } from '../common/Money'
import { compareDecimal } from '../../utils/decimal'
import { formatDate, formatDateTime, humanize } from '../../utils/format'

/** Plain-language reasons for backend row-validation error codes. */
const WHY: Record<string, string> = {
  INVALID_TRANSACTION_DATE: 'The date could not be read using the configured date format, or is not a real calendar date. The row was not imported.',
  MALFORMED_AMOUNT: 'The amount is not a valid decimal number. LedgerTwin never guesses monetary values, so the row was not imported.',
  INVALID_TRANSACTION_TYPE: 'The transaction type is not one the backend recognises (PAYMENT, FEE_CHARGE, REVERSAL, …).',
  MISSING_REQUIRED_VALUE: 'A required field was empty on this row.',
  CURRENCY_MISMATCH: 'The row currency differs from the contract currency.',
}
const DUP_WHY: Record<string, string> = {
  DUPLICATE_IN_FILE: 'An identical row appeared earlier in this same file. Only the first occurrence is kept so the payment is not counted twice.',
  DUPLICATE_ACROSS_BATCHES: 'An identical row was already imported in a previous batch for this contract, so it was skipped.',
}

type Tab = 'accepted' | 'rejected' | 'duplicates'

export function BatchViewer({ batchId, prefetched }: { batchId: string; prefetched?: IngestionBatch }) {
  const batch = useAsync((s) => (prefetched?.batch_id === batchId ? Promise.resolve(prefetched) : api.getBatch(batchId, { signal: s })), [batchId])
  const txs = useAsync(
    (s) => api.listTransactions(batch.data!.contract_id, { batch_id: batchId }, { signal: s }),
    [batchId, batch.data?.contract_id],
    !!batch.data,
  )
  const [tab, setTab] = useState<Tab>('accepted')

  if (batch.loading) return <Panel><SkeletonRows rows={5} /></Panel>
  if (batch.error != null) return <Panel><ErrorState error={batch.error} onRetry={batch.reload} /></Panel>
  const b = batch.data!

  return (
    <Panel
      eyebrow="Ingestion result"
      title={<span className="flex flex-wrap items-center gap-3">{b.source_filename} <ImportStatusBadge status={b.import_status} /></span>}
      actions={<span className="mono-id text-mauve-ink">{b.batch_id} · {formatDateTime(b.imported_at)}</span>}
      bodyClassName="space-y-5"
    >
      <div className="grid grid-cols-2 gap-5 sm:grid-cols-4">
        <Stat label="Rows read" value={b.total_rows} />
        <Stat label="Accepted" value={b.accepted_rows} tone="ok" />
        <Stat label="Rejected" value={b.rejected_rows} tone={b.rejected_rows ? 'crit' : undefined} />
        <Stat label="Duplicates" value={b.duplicate_rows} tone={b.duplicate_rows ? 'warn' : undefined} />
      </div>
      <Tabs
        label="Ingestion outcome"
        active={tab}
        onChange={setTab}
        tabs={[
          { key: 'accepted', label: 'Accepted', count: b.accepted_rows },
          { key: 'rejected', label: 'Rejected', count: b.rejected_rows },
          { key: 'duplicates', label: 'Duplicates', count: b.duplicate_rows },
        ]}
      />
      {tab === 'accepted' && (
        txs.loading ? <SkeletonRows rows={4} /> : txs.error != null ? <ErrorState error={txs.error} onRetry={txs.reload} compact /> : (
          <DataTable
            caption="Accepted transactions"
            rows={txs.data?.transactions ?? []}
            rowKey={(t) => t.transaction_id}
            initialSort={{ key: 'row', dir: 'asc' }}
            emptyTitle="No rows were accepted"
            emptyBody="Every row in this file was rejected or skipped as a duplicate. See the other tabs for the reason."
            columns={ACCEPTED_COLS}
          />
        )
      )}
      {tab === 'rejected' && (
        <DataTable
          caption="Rejected rows"
          rows={b.row_errors}
          rowKey={(e) => `${e.row_number}-${e.field}-${e.error_code}`}
          initialSort={{ key: 'row', dir: 'asc' }}
          emptyTitle="No rejected rows"
          emptyBody="Every row passed validation."
          columns={REJECTED_COLS}
        />
      )}
      {tab === 'duplicates' && (
        <DataTable
          caption="Duplicate rows"
          rows={b.duplicate_notices}
          rowKey={(d) => `${d.row_number}-${d.fingerprint}`}
          initialSort={{ key: 'row', dir: 'asc' }}
          emptyTitle="No duplicates"
          emptyBody="No row duplicated another row in this file or in earlier imports."
          columns={DUP_COLS}
        />
      )}
    </Panel>
  )
}

const ACCEPTED_COLS = [
  { key: 'row', header: 'Row', compare: (a: PostedTransaction, b: PostedTransaction) => a.source_row_number - b.source_row_number, render: (t: PostedTransaction) => <span className="num text-mauve-ink">#{t.source_row_number}</span> },
  { key: 'date', header: 'Date', compare: (a: PostedTransaction, b: PostedTransaction) => a.transaction_date.localeCompare(b.transaction_date), render: (t: PostedTransaction) => <span className="whitespace-nowrap">{formatDate(t.transaction_date)}</span> },
  { key: 'type', header: 'Type', render: (t: PostedTransaction) => <Badge>{humanize(t.transaction_type)}</Badge> },
  { key: 'ref', header: 'Reference', hideBelow: 'sm' as const, render: (t: PostedTransaction) => <span className="mono-id">{t.external_reference ?? '—'}</span> },
  { key: 'amt', header: 'Amount', align: 'right' as const, compare: (a: PostedTransaction, b: PostedTransaction) => compareDecimal(a.amount, b.amount), render: (t: PostedTransaction) => <Money value={t.amount} currency={t.currency} /> },
  { key: 'desc', header: 'Description', hideBelow: 'lg' as const, render: (t: PostedTransaction) => <span className="text-xs text-mauve-ink">{t.description ?? '—'}</span> },
  { key: 'id', header: 'Transaction ID', hideBelow: 'lg' as const, render: (t: PostedTransaction) => <span className="mono-id text-mauve-ink">{t.transaction_id}</span> },
]

function RawRow({ row }: { row: Record<string, string> }) {
  const [open, setOpen] = useState(false)
  return (
    <div>
      <button onClick={() => setOpen((o) => !o)} className="inline-flex items-center gap-1 text-xs font-medium text-rose-deep hover:underline" aria-expanded={open}>
        {open ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />} Source row
      </button>
      {open && (
        <dl className="mt-1.5 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 rounded bg-soft/50 p-2 text-xs">
          {Object.entries(row).map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-mauve-ink">{k}</dt>
              <dd className="mono-id break-all text-ink">{v || '∅'}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  )
}

const REJECTED_COLS = [
  { key: 'row', header: 'File row', compare: (a: RowValidationError, b: RowValidationError) => a.row_number - b.row_number, render: (e: RowValidationError) => <span className="num font-medium">#{e.row_number}</span> },
  { key: 'field', header: 'Field', render: (e: RowValidationError) => <span className="mono-id">{e.field}</span> },
  { key: 'code', header: 'Reason', render: (e: RowValidationError) => <Badge tone="crit">{humanize(e.error_code)}</Badge> },
  { key: 'why', header: 'Why it was rejected', render: (e: RowValidationError) => (
    <div className="max-w-xl space-y-1">
      <p className="text-sm">{e.message}</p>
      <p className="text-xs text-mauve-ink">{WHY[e.error_code] ?? 'The row failed the backend’s validation rules and was not imported.'}</p>
      <RawRow row={e.raw_row} />
    </div>
  ) },
]

const DUP_COLS = [
  { key: 'row', header: 'File row', compare: (a: DuplicateRowNotice, b: DuplicateRowNotice) => a.row_number - b.row_number, render: (d: DuplicateRowNotice) => <span className="num font-medium">#{d.row_number}</span> },
  { key: 'kind', header: 'Kind', render: (d: DuplicateRowNotice) => <Badge tone="warn">{humanize(d.duplicate_kind)}</Badge> },
  { key: 'why', header: 'Why it was skipped', render: (d: DuplicateRowNotice) => (
    <div className="max-w-xl space-y-1">
      <p className="text-sm">{d.message}</p>
      <p className="text-xs text-mauve-ink">{DUP_WHY[d.duplicate_kind] ?? 'Skipped to prevent the same transaction being counted twice.'}</p>
    </div>
  ) },
  { key: 'of', header: 'Kept as', hideBelow: 'md' as const, render: (d: DuplicateRowNotice) => <span className="mono-id">{d.existing_transaction_id}</span> },
  { key: 'fp', header: 'Fingerprint', hideBelow: 'lg' as const, render: (d: DuplicateRowNotice) => <span className="mono-id text-mauve" title={d.fingerprint}>{d.fingerprint.slice(0, 12)}…</span> },
]
