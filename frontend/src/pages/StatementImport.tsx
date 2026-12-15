import { useEffect, useMemo, useState } from 'react'
import { Download, Upload } from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { RequireContract } from '../components/layout/Guards'
import { Dropzone, fileProblem } from '../components/statements/Dropzone'
import { BatchViewer } from '../components/statements/BatchViewer'
import { Button, ErrorState, Input, Panel, Select, SkeletonRows } from '../components/common/ui'
import { DataTable } from '../components/common/DataTable'
import { ImportStatusBadge } from '../components/common/badges'
import { useWorkspace } from '../context/WorkspaceContext'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { useAsync } from '../hooks/useAsync'
import { useLocalStorage } from '../hooks/useLocalStorage'
import { useMutation } from '../hooks/useMutation'
import { api } from '../services/api'
import { ApiError, describeError } from '../services/http'
import type { ColumnMapping, IngestionBatch } from '../types/api'
import { formatDateTime } from '../utils/format'

const FIELDS: Array<{ key: keyof ColumnMapping; label: string; required: boolean }> = [
  { key: 'transaction_date', label: 'Transaction date', required: true },
  { key: 'transaction_type', label: 'Transaction type', required: true },
  { key: 'amount', label: 'Amount', required: true },
  { key: 'currency', label: 'Currency', required: true },
  { key: 'external_reference', label: 'Reference', required: false },
  { key: 'value_date', label: 'Value date', required: false },
  { key: 'description', label: 'Description', required: false },
]
const DATE_FORMATS = [
  { v: '%Y-%m-%d', l: 'YYYY-MM-DD (2026-02-01)' },
  { v: '%d/%m/%Y', l: 'DD/MM/YYYY (01/02/2026)' },
  { v: '%d-%m-%Y', l: 'DD-MM-YYYY (01-02-2026)' },
  { v: '%m/%d/%Y', l: 'MM/DD/YYYY (02/01/2026)' },
  { v: '%d %b %Y', l: 'DD Mon YYYY (01 Feb 2026)' },
]

async function readHeaders(file: File): Promise<string[]> {
  const text = await file.slice(0, 8192).text()
  const line = (text.replace(/^﻿/, '').split(/\r?\n/)[0] ?? '').trim()
  return line.split(',').map((h) => h.replace(/^"|"$/g, '').trim()).filter(Boolean)
}

function ImportBody({ contractId }: { contractId: string }) {
  const toast = useToast()
  const { canWrite } = useAuth()
  const [file, setFile] = useState<File | null>(null)
  const [mapping, setMapping] = useState<ColumnMapping>({})
  const [dateFormat, setDateFormat] = useState('%Y-%m-%d')
  const [strict, setStrict] = useState(false)
  const [headers, setHeaders] = useState<string[] | null>(null)
  const [viewing, setViewing] = useState<string | null>(null)
  const [fresh, setFresh] = useState<IngestionBatch | undefined>()
  const [myBatches, setMyBatches] = useLocalStorage<Record<string, string[]>>('lt.batches', {})
  const [bump, setBump] = useState(0)

  useEffect(() => {
    setViewing(null)
    setFresh(undefined)
  }, [contractId])
  useEffect(() => {
    let live = true
    if (!file) setHeaders(null)
    else readHeaders(file).then((h) => live && setHeaders(h)).catch(() => live && setHeaders(null))
    return () => { live = false }
  }, [file])

  const mapped = (k: keyof ColumnMapping) => (mapping[k]?.trim() || k)
  const missing = useMemo(
    () => (headers ? FIELDS.filter((f) => f.required && !headers.includes(mapped(f.key))).map((f) => ({ ...f, header: mapped(f.key) })) : []),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [headers, mapping],
  )

  const up = useMutation((signal, f: File) =>
    api.importTransactions(contractId, { file: f, columnMapping: Object.fromEntries(Object.entries(mapping).filter(([, v]) => v?.trim())) as ColumnMapping, dateFormat, strictMode: strict }, { signal }),
  )
  const submit = async () => {
    if (!file) return
    const res = await up.run(file)
    if (res) {
      setFresh(res.batch)
      setViewing(res.batch.batch_id)
      setMyBatches((m) => ({ ...m, [contractId]: [...new Set([res.batch.batch_id, ...(m[contractId] ?? [])])] }))
      setBump((b) => b + 1)
      setFile(null)
      const b = res.batch
      if (b.rejected_rows || b.duplicate_rows) toast.push('warning', 'Import finished with notices', `${b.accepted_rows} accepted · ${b.rejected_rows} rejected · ${b.duplicate_rows} duplicate`)
      else toast.success('Import complete', `${b.accepted_rows} transactions accepted`)
    }
  }

  // History: distinct batches from this contract's transactions + any batch ids imported from this browser.
  const history = useAsync(async (signal) => {
    const txs = await api.listTransactions(contractId, {}, { signal })
    const ids = [...new Set([...(myBatches[contractId] ?? []), ...txs.transactions.map((t) => t.ingestion_batch_id)])]
    const settled = await Promise.allSettled(ids.map((id) => api.getBatch(id, { signal })))
    return {
      batches: settled.flatMap((r) => (r.status === 'fulfilled' && r.value.contract_id === contractId ? [r.value] : [])),
      totalTx: txs.total_count,
    }
  }, [contractId, bump])

  const strictErr = up.error instanceof ApiError && up.error.code === 'STRICT_IMPORT_VALIDATION_FAILED' ? up.error : undefined
  const blocked = !file || !!fileProblem(file) || up.pending || !canWrite

  return (
    <div className="space-y-6">
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <Panel eyebrow="Step 1" title="Upload lender statement" bodyClassName="space-y-4">
          <Dropzone file={file} onFile={setFile} disabled={up.pending} />
          {headers && (
            <div className="rounded-md border border-hairline bg-soft/60 p-3 text-xs">
              <p className="eyebrow mb-1.5">Detected CSV columns</p>
              <div className="flex flex-wrap gap-1.5">
                {headers.map((h) => <span key={h} className="mono-id rounded bg-soft px-1.5 py-0.5">{h}</span>)}
              </div>
              {missing.length > 0 && (
                <p role="alert" className="mt-2 text-crit">
                  Required column{missing.length > 1 ? 's' : ''} not found: {missing.map((m) => `“${m.header}” (${m.label.toLowerCase()})`).join(', ')}. Adjust the column mapping, or the backend will reject the file.
                </p>
              )}
            </div>
          )}
          {up.error != null && !strictErr && <div role="alert" className="rounded-md border border-crit/30 bg-crit-bg px-3 py-2 text-sm text-crit">{describeError(up.error)}</div>}
          {strictErr && (
            <div role="alert" className="rounded-md border border-crit/30 bg-crit-bg px-3 py-2 text-sm text-crit">
              <p className="font-medium">Strict import refused — nothing was saved.</p>
              <p className="mt-0.5 text-xs">{strictErr.message}</p>
              <ul className="mt-1 list-disc pl-5 text-xs">
                {((strictErr.details as { row_errors?: Array<{ row_number: number; message: string }> })?.row_errors ?? []).map((r) => <li key={r.row_number}>Row {r.row_number}: {r.message}</li>)}
              </ul>
            </div>
          )}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-4">
            <a href="/samples/synthetic_statement_500k_36m.csv" download className="inline-flex items-center gap-1.5 text-xs font-medium text-rose-deep hover:underline">
              <Download className="h-3.5 w-3.5" /> Download synthetic sample statement
            </a>
            <Button variant="primary" icon={<Upload className="h-4 w-4" />} loading={up.pending} disabled={blocked} onClick={submit}>
              Import statement
            </Button>
          </div>
        </Panel>

        <Panel eyebrow="Step 2 · optional" title="Parsing options" bodyClassName="space-y-4">
          <Select label="Date format" value={dateFormat} onChange={(e) => setDateFormat(e.target.value)}>
            {DATE_FORMATS.map((d) => <option key={d.v} value={d.v}>{d.l}</option>)}
          </Select>
          <label className="flex cursor-pointer items-start gap-3 rounded-md border border-hairline bg-soft/60 p-3">
            <input type="checkbox" checked={strict} onChange={(e) => setStrict(e.target.checked)} className="mt-0.5 h-4 w-4 accent-[#8FB9A5]" />
            <span>
              <span className="block text-sm font-medium text-wine">Strict mode</span>
              <span className="text-xs text-mauve-ink">Refuse the whole file if any row is invalid, instead of importing the valid rows.</span>
            </span>
          </label>
          <details className="group rounded-md border border-hairline bg-soft/60">
            <summary className="cursor-pointer select-none px-3 py-2.5 text-sm font-medium text-wine">
              Column mapping <span className="text-xs font-normal text-mauve-ink">— if your headers differ</span>
            </summary>
            <div className="grid gap-3 border-t border-hairline p-3">
              {FIELDS.map((f) => (
                <Input key={f.key} label={f.label} required={f.required} value={mapping[f.key] ?? ''} placeholder={f.key} onChange={(e) => setMapping((m) => ({ ...m, [f.key]: e.target.value }))} />
              ))}
              <p className="text-xs text-mauve-ink">Leave blank to use the default header (shown as placeholder). Enter the exact header name used in your CSV.</p>
            </div>
          </details>
        </Panel>
      </div>

      {viewing && <BatchViewer batchId={viewing} prefetched={fresh} key={viewing} />}

      <Panel eyebrow="This contract" title="Import history">
        {history.loading ? <SkeletonRows rows={3} /> : history.error != null ? <ErrorState error={history.error} onRetry={history.reload} compact /> : (
          <DataTable
            caption="Ingestion batches"
            rows={history.data?.batches ?? []}
            rowKey={(b: IngestionBatch) => b.batch_id}
            onRowClick={(b) => { setFresh(b); setViewing(b.batch_id) }}
            selectedKey={viewing}
            initialSort={{ key: 'at', dir: 'desc' }}
            emptyTitle="No statements imported yet"
            emptyBody="Upload the lender’s CSV above. Each import is kept as its own batch so it can be inspected or reconciled on its own."
            columns={[
              { key: 'id', header: 'Batch', render: (b) => <span className="mono-id">{b.batch_id}</span> },
              { key: 'file', header: 'File', render: (b) => b.source_filename },
              { key: 'at', header: 'Imported', compare: (a, b) => a.imported_at.localeCompare(b.imported_at), render: (b) => <span className="whitespace-nowrap text-xs">{formatDateTime(b.imported_at)}</span> },
              { key: 'acc', header: 'Accepted', align: 'right', render: (b) => <span className="num text-ok">{b.accepted_rows}</span> },
              { key: 'rej', header: 'Rejected', align: 'right', render: (b) => <span className={`num ${b.rejected_rows ? 'text-crit' : 'text-mauve'}`}>{b.rejected_rows}</span> },
              { key: 'dup', header: 'Dupes', align: 'right', hideBelow: 'sm', render: (b) => <span className={`num ${b.duplicate_rows ? 'text-warn' : 'text-mauve'}`}>{b.duplicate_rows}</span> },
              { key: 'st', header: 'Status', hideBelow: 'md', render: (b) => <ImportStatusBadge status={b.import_status} /> },
            ]}
          />
        )}
        {history.data && history.data.batches.length === 0 && history.data.totalTx === 0 && (
          <p className="mt-2 text-xs text-mauve-ink">Batches that accepted zero rows are only listed if they were imported from this browser.</p>
        )}
      </Panel>
    </div>
  )
}

export default function StatementImport() {
  const { contracts, activeContractId, setActiveContractId } = useWorkspace()
  return (
    <>
      <PageHeader
        folio="03"
        title="Statement Import"
        lede="Bring in the lender’s actual transaction records. Every row is validated, de-duplicated and traceable back to its source file and row number."
        actions={
          contracts.length > 1 ? (
            <div className="w-64">
              <Select label="Target contract" value={activeContractId ?? ''} onChange={(e) => setActiveContractId(e.target.value)}>
                {contracts.map((c) => <option key={c.contract_id}>{c.contract_id}</option>)}
              </Select>
            </div>
          ) : undefined
        }
      />
      <RequireContract>{(id) => <ImportBody key={id} contractId={id} />}</RequireContract>
    </>
  )
}
