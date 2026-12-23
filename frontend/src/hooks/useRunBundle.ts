import { useMemo } from 'react'
import { api } from '../services/api'
import { useAsync } from './useAsync'
import type { PostedTransaction, ReconciliationRun, ShadowLedgerEvent } from '../types/api'

/**
 * Loads a reconciliation run plus the two ledgers it compared, so match rows can show real
 * dates, references and amounts via ID lookup (no recomputation).
 */
export function useRunBundle(runId: string | null | undefined, contractId: string | null | undefined) {
  const run = useAsync((s) => api.getReconciliationRun(runId!, { signal: s }), [runId], !!runId)
  const shadow = useAsync(
    (s) => api.getShadowLedgerRun(run.data!.shadow_ledger_run_id, { signal: s }),
    [run.data?.shadow_ledger_run_id],
    !!run.data,
  )
  const txs = useAsync((s) => api.listTransactions(contractId!, {}, { signal: s }), [contractId, runId], !!contractId && !!runId)

  const expectedById = useMemo(() => {
    const m = new Map<string, ShadowLedgerEvent>()
    shadow.data?.events.forEach((e) => m.set(e.event_id, e))
    return m
  }, [shadow.data])
  const postedById = useMemo(() => {
    const m = new Map<string, PostedTransaction>()
    txs.data?.transactions.forEach((t) => m.set(t.transaction_id, t))
    return m
  }, [txs.data])

  return {
    run: run.data as ReconciliationRun | undefined,
    loading: run.loading,
    error: run.error,
    reload: () => {
      run.reload()
      shadow.reload()
      txs.reload()
    },
    lookupsLoading: shadow.loading || txs.loading,
    lookupsError: shadow.error ?? txs.error,
    expectedById,
    postedById,
    setRun: run.setData,
  }
}
