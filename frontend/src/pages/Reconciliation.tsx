import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ChevronDown, ChevronUp, LineChart, ListChecks, Play } from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { RequireContract } from '../components/layout/Guards'
import { RunConfigForm } from '../components/reconciliation/RunConfigForm'
import { RunSummary } from '../components/reconciliation/RunSummary'
import { MatchTwin } from '../components/reconciliation/MatchTwin'
import { FaultDebuggerPanel } from '../components/reconciliation/FaultDebuggerPanel'
import { LiveFeedSandboxPanel } from '../components/reconciliation/LiveFeedSandboxPanel'
import { Button, EmptyState, ErrorState, Panel, SkeletonRows } from '../components/common/ui'
import { StatusBadge } from '../components/common/badges'
import { DataTable } from '../components/common/DataTable'
import { Money } from '../components/common/Money'
import { useWorkspace } from '../context/WorkspaceContext'
import { useToast } from '../context/ToastContext'
import { useRunBundle } from '../hooks/useRunBundle'
import { compareDecimal } from '../utils/decimal'
import { formatDate, formatDateTime } from '../utils/format'
import type { Contract, ReconciliationRun } from '../types/api'

function Body({ contract }: { contract: Contract }) {
  const { runs, runsLoading, activeRunId, setActiveRunId, reloadRuns } = useWorkspace()
  const toast = useToast()
  const [configOpen, setConfigOpen] = useState<boolean | null>(null)
  const bundle = useRunBundle(activeRunId, contract.contract_id)
  const open = configOpen ?? (!runsLoading && runs.length === 0)

  const done = (r: ReconciliationRun) => {
    toast.success('Reconciliation complete', `${r.exception_count} discrepanc${r.exception_count === 1 ? 'y' : 'ies'} · ${r.matched_count} matched`)
    reloadRuns()
    setActiveRunId(r.run_id)
    bundle.setRun(r)
    setConfigOpen(false)
  }

  return (
    <div className="space-y-6">
      <Panel
        eyebrow="Step 1"
        title="Reconcile"
        actions={
          <Button size="sm" variant="secondary" icon={open ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />} onClick={() => setConfigOpen(!open)} aria-expanded={open}>
            {open ? 'Hide settings' : runs.length ? 'New reconciliation' : 'Configure'}
          </Button>
        }
      >
        {open ? <RunConfigForm contract={contract} onDone={done} /> : (
          <p className="text-sm text-mauve-ink">
            Match the expected Shadow Ledger against the lender’s imported transactions under an explicit policy. Each run is stored as an immutable record.
            {' '}<button className="font-medium text-rose-deep underline" onClick={() => setConfigOpen(true)}>Start a new reconciliation</button>
          </p>
        )}
      </Panel>

      {runsLoading && !activeRunId ? <SkeletonRows rows={5} /> : runs.length === 0 ? (
        <Panel><EmptyState icon={<Play className="h-5 w-5" />} title="No reconciliation has been run" body="Generate the Shadow Ledger, import the lender statement, then start a reconciliation above." /></Panel>
      ) : (
        <>
          {bundle.loading && <SkeletonRows rows={6} />}
          {bundle.error != null && <ErrorState error={bundle.error} onRetry={bundle.reload} />}
          {bundle.run && (
            <>
              <RunSummary run={bundle.run} currency={contract.currency} />
              <Panel
                eyebrow="Expected vs actual"
                title="Transaction matching"
                actions={
                  <>
                    <Link to="/reconciliation/timeline"><Button size="sm" icon={<LineChart className="h-3.5 w-3.5" />}>Balance timeline</Button></Link>
                    <Link to="/discrepancies"><Button size="sm" icon={<ListChecks className="h-3.5 w-3.5" />}>{bundle.run.exception_count} discrepancies</Button></Link>
                  </>
                }
              >
                {bundle.lookupsError != null && <p className="mb-3 rounded border border-warn/30 bg-warn-bg px-3 py-2 text-xs text-warn">Ledger details could not be loaded, so dates and references may be missing from some rows.</p>}
                <MatchTwin
                  key={bundle.run.run_id}
                  matches={bundle.run.matches}
                  expectedById={bundle.expectedById}
                  postedById={bundle.postedById}
                  currency={contract.currency}
                  loadingLookups={bundle.lookupsLoading}
                />
              </Panel>
              <FaultDebuggerPanel loanId={contract.contract_id} currency={contract.currency} />
            </>
          )}
          <LiveFeedSandboxPanel loanId={contract.contract_id} currency={contract.currency} />
          <Panel eyebrow="History" title="Reconciliation runs" bodyClassName="!px-4 sm:!px-5">
            <DataTable
              caption="Reconciliation run history"
              rows={runs}
              rowKey={(r) => r.run_id}
              selectedKey={activeRunId}
              onRowClick={(r) => setActiveRunId(r.run_id)}
              initialSort={{ key: 'done', dir: 'desc' }}
              columns={[
                { key: 'id', header: 'Run', render: (r) => <span className="mono-id font-medium text-wine">{r.run_id}</span> },
                { key: 'st', header: 'Status', render: (r) => <StatusBadge status={r.status} /> },
                { key: 'asof', header: 'As of', compare: (a, b) => a.as_of_date.localeCompare(b.as_of_date), render: (r) => formatDate(r.as_of_date) },
                { key: 'exc', header: 'Discrepancies', align: 'right', compare: (a, b) => a.exception_count - b.exception_count, render: (r) => <span className="num">{r.exception_count}</span> },
                { key: 'diff', header: 'Balance difference', align: 'right', hideBelow: 'sm', compare: (a, b) => compareDecimal(a.balance_difference, b.balance_difference), render: (r) => <Money value={r.balance_difference} currency={contract.currency} signed variance /> },
                { key: 'done', header: 'Completed', hideBelow: 'md', compare: (a, b) => a.completed_at.localeCompare(b.completed_at), render: (r) => <span className="whitespace-nowrap text-xs">{formatDateTime(r.completed_at)}</span> },
                { key: 'latest', header: '', render: (r) => (r.is_latest ? <span className="text-[0.78rem] font-semibold uppercase tracking-wider text-ok">Latest</span> : null) },
              ]}
            />
          </Panel>
        </>
      )}
    </div>
  )
}

export default function Reconciliation() {
  return (
    <>
      <PageHeader folio="05" title="Reconciliation Workspace" lede="Expected ledger on the left, the lender’s actual transactions on the right, and exactly how — and how confidently — each was matched." />
      <RequireContract>{() => <ContractBody />}</RequireContract>
    </>
  )
}
function ContractBody() {
  const { activeContract } = useWorkspace()
  if (!activeContract) return null
  return <Body key={activeContract.contract_id} contract={activeContract} />
}
