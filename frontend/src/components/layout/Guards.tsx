import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { FileText, GitCompareArrows } from 'lucide-react'
import { useWorkspace } from '../../context/WorkspaceContext'
import { EmptyState, Panel, Skeleton } from '../common/ui'
import { Button } from '../common/ui'

/** Renders children only when a working contract exists; otherwise an actionable empty state. */
export function RequireContract({ children }: { children: (contractId: string) => ReactNode }) {
  const { activeContractId, activeContract, contractsLoading } = useWorkspace()
  if (contractsLoading && !activeContract) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    )
  }
  if (!activeContractId || !activeContract) {
    return (
      <Panel>
        <EmptyState
          icon={<FileText className="h-5 w-5" />}
          title="Choose a loan contract first"
          body="LedgerTwin works one contract at a time. Create a contract or open an existing one by its ID."
          action={
            <Link to="/contracts">
              <Button variant="primary">Go to Loan Contracts</Button>
            </Link>
          }
        />
      </Panel>
    )
  }
  return <>{children(activeContractId)}</>
}

/** Renders children only when the working contract has a reconciliation run selected. */
export function RequireRun({ children }: { children: (runId: string, contractId: string) => ReactNode }) {
  const { activeRunId, runsLoading } = useWorkspace()
  return (
    <RequireContract>
      {(contractId) => {
        if (runsLoading && !activeRunId) return <Skeleton className="h-64 w-full" />
        if (!activeRunId) {
          return (
            <Panel>
              <EmptyState
                icon={<GitCompareArrows className="h-5 w-5" />}
                title="No reconciliation run yet"
                body="Generate a Shadow Ledger, import the lender statement, then start a reconciliation to see results here."
                action={
                  <Link to="/reconciliation">
                    <Button variant="primary">Open the Reconciliation workspace</Button>
                  </Link>
                }
              />
            </Panel>
          )
        }
        return <>{children(activeRunId, contractId)}</>
      }}
    </RequireContract>
  )
}
