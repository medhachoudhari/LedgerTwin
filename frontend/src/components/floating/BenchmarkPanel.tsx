import { useState } from 'react'
import { Upload } from 'lucide-react'
import { Button, Panel, Select, SkeletonRows, Badge } from '../common/ui'
import { DataTable } from '../common/DataTable'
import { useAsync } from '../../hooks/useAsync'
import { useMutation } from '../../hooks/useMutation'
import { useAuth } from '../../context/AuthContext'
import { useToast } from '../../context/ToastContext'
import { floatingApi } from '../../services/api'
import { describeError } from '../../services/http'
import { formatDate } from '../../utils/format'
import type { BenchmarkPoint } from '../../types/floating'
import { Caveat, StepState } from './shared'
import { BenchmarkChart } from './charts'

export function BenchmarkPanel({ defaultName }: { defaultName?: string | null }) {
  const { canWrite } = useAuth()
  const toast = useToast()
  const [file, setFile] = useState<File | null>(null)
  const [pick, setPick] = useState<string>('')
  const list = useAsync((signal) => floatingApi.listBenchmarks({ signal }), [])
  const name = pick || defaultName || list.data?.benchmarks[0]?.benchmark_name || ''
  const hist = useAsync((signal) => floatingApi.benchmarkHistory(name, { signal }), [name], !!name)
  const up = useMutation((signal, f: File) => floatingApi.importBenchmarks(f, { signal }))

  const submit = async () => {
    if (!file) return
    const res = await up.run(file)
    if (res) {
      toast.success('Benchmark history loaded', `${res.inserted} new point(s), ${res.duplicates_skipped} duplicate(s) skipped`)
      setFile(null)
      list.reload()
      hist.reload()
    }
  }

  return (
    <div className="space-y-5">
      <Panel title="Load benchmark rate history" eyebrow="Step 1">
        <div className="space-y-3">
          <Caveat>
            LedgerTwin ships no benchmark values. Upload a CSV you have sourced yourself with the columns{' '}
            <code>benchmark_name, effective_date, rate_percent, source_reference</code>. Every row needs a source reference (for example the
            publication it came from). A file with any invalid row is rejected whole, and a conflicting rate is never overwritten.
          </Caveat>
          <div className="flex flex-wrap items-end gap-3">
            <label className="text-sm">
              <span className="eyebrow block">CSV file</span>
              <input type="file" accept=".csv,text/csv" disabled={!canWrite} onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="mt-1 text-sm" />
            </label>
            <Button variant="primary" icon={<Upload className="h-4 w-4" />} loading={up.pending} disabled={!file || !canWrite} onClick={submit}>
              Import
            </Button>
          </div>
          {!canWrite && <p className="text-sm text-mauve-ink">Your role is read-only.</p>}
          {up.error != null && <p role="alert" className="text-sm text-crit">{describeErrorWithRows(up.error)}</p>}
        </div>
      </Panel>

      <Panel
        title="Loaded history"
        eyebrow="Effective-dated rates"
        actions={list.data && list.data.benchmarks.length > 1 && (
          <Select label="Benchmark" value={name} onChange={(e) => setPick(e.target.value)}>
            {list.data.benchmarks.map((b) => <option key={b.benchmark_name} value={b.benchmark_name}>{b.benchmark_name}</option>)}
          </Select>
        )}
      >
        {list.loading || hist.loading ? <SkeletonRows rows={4} /> : !name ? (
          <p className="text-sm text-mauve-ink">No benchmark history has been loaded yet.</p>
        ) : hist.error != null ? <StepState error={hist.error} onRetry={hist.reload} notYet="No history for this benchmark." /> : hist.data && (
          <div className="space-y-3">
            <p className="text-sm text-mauve-ink">
              <Badge tone="neutral">{hist.data.benchmark_name}</Badge> {hist.data.total_points} point(s). A rate applies from its effective date until the next one.
            </p>
            <BenchmarkChart points={hist.data.points} />
            <DataTable<BenchmarkPoint>
              caption="Benchmark rate history"
              rows={hist.data.points}
              rowKey={(p) => p.effective_date}
              initialSort={{ key: 'date', dir: 'asc' }}
              columns={[
                { key: 'date', header: 'Effective from', render: (p) => formatDate(p.effective_date), compare: (a, b) => a.effective_date.localeCompare(b.effective_date) },
                { key: 'rate', header: 'Rate (% p.a.)', align: 'right', render: (p) => <span className="num">{p.rate_percent}</span> },
                { key: 'src', header: 'Source reference', render: (p) => p.source_reference },
                { key: 'file', header: 'File · row', hideBelow: 'md', render: (p) => `${p.source_filename} · ${p.source_row_number}` },
              ]}
            />
          </div>
        )}
      </Panel>
    </div>
  )
}

function describeErrorWithRows(e: unknown): string {
  const d = (e as { details?: { errors?: Array<{ row_number: number; message: string }> } }).details
  const rows = d?.errors?.slice(0, 5).map((r) => `row ${r.row_number}: ${r.message}`).join('; ')
  return rows ? `${describeError(e)} ${rows}` : describeError(e)
}
