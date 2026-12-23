import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api } from '../services/api'
import { isAbortError } from '../services/http'
import { useLocalStorage } from '../hooks/useLocalStorage'
import type { Contract, ReconciliationRunSummary } from '../types/api'

/**
 * The backend has no "list contracts" endpoint, so LedgerTwin keeps a local registry of
 * contract IDs this browser has created or opened, and resolves each through GET /contracts/{id}.
 */
interface Workspace {
  registry: string[]
  contracts: Contract[]
  contractsLoading: boolean
  missingIds: string[]
  activeContractId: string | null
  activeContract: Contract | undefined
  setActiveContractId: (id: string | null) => void
  registerContract: (c: Contract) => void
  openContractById: (id: string) => Promise<Contract>
  forgetContract: (id: string) => void
  reloadContracts: () => void

  runs: ReconciliationRunSummary[]
  runsLoading: boolean
  reloadRuns: () => void
  activeRunId: string | null
  activeRun: ReconciliationRunSummary | undefined
  setActiveRunId: (id: string | null) => void
}
const Ctx = createContext<Workspace | null>(null)

/**
 * Per-user workspace. Remembered contract IDs are namespaced by user id so people sharing a browser never see
 * each other's list, and no API call is made until a user is signed in (`enabled`).
 */
export function WorkspaceProvider({ userId, enabled, children }: { userId: string; enabled: boolean; children: ReactNode }) {
  const [registry, setRegistry] = useLocalStorage<string[]>(`lt.registry.${userId}`, [])
  const [activeContractId, setActiveContractIdRaw] = useLocalStorage<string | null>(`lt.activeContract.${userId}`, null)
  const [runPick, setRunPick] = useLocalStorage<Record<string, string>>(`lt.activeRun.${userId}`, {})

  const [contracts, setContracts] = useState<Contract[]>([])
  const [missingIds, setMissingIds] = useState<string[]>([])
  const [contractsLoading, setContractsLoading] = useState(enabled && registry.length > 0)
  const [ctick, setCtick] = useState(0)

  const registryKey = registry.join('|')
  useEffect(() => {
    if (!enabled) return
    if (registry.length === 0) {
      setContracts([])
      setContractsLoading(false)
      return
    }
    const ctrl = new AbortController()
    setContractsLoading(true)
    Promise.allSettled(registry.map((id) => api.getContract(id, { signal: ctrl.signal }))).then((res) => {
      if (ctrl.signal.aborted) return
      const ok: Contract[] = []
      const missing: string[] = []
      res.forEach((r, i) => {
        if (r.status === 'fulfilled') ok.push(r.value)
        else if (!isAbortError(r.reason) && (r.reason as { status?: number }).status === 404) {
          missing.push(registry[i]!)
        } else if (!isAbortError(r.reason)) {
          // transient failure: keep id registered but we have no data
        }
      })
      setContracts(ok)
      setMissingIds(missing)
      setContractsLoading(false)
    })
    return () => ctrl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [registryKey, ctick, enabled])

  const activeContract = contracts.find((c) => c.contract_id === activeContractId)
  // Auto-select first contract when none is active (or the active one vanished).
  useEffect(() => {
    if (contractsLoading) return
    if (!activeContract && contracts[0]) setActiveContractIdRaw(contracts[0].contract_id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [contracts, contractsLoading, activeContract])

  const registerContract = useCallback(
    (c: Contract) => {
      setRegistry((r) => (r.includes(c.contract_id) ? r : [...r, c.contract_id]))
      setContracts((cs) => (cs.some((x) => x.contract_id === c.contract_id) ? cs : [...cs, c]))
      setActiveContractIdRaw(c.contract_id)
    },
    [setRegistry, setActiveContractIdRaw],
  )
  const openContractById = useCallback(
    async (id: string) => {
      const c = await api.getContract(id.trim())
      registerContract(c)
      return c
    },
    [registerContract],
  )
  const forgetContract = useCallback(
    (id: string) => {
      setRegistry((r) => r.filter((x) => x !== id))
      setContracts((cs) => cs.filter((c) => c.contract_id !== id))
      if (activeContractId === id) setActiveContractIdRaw(null)
    },
    [setRegistry, setActiveContractIdRaw, activeContractId],
  )

  // Reconciliation runs for the active contract
  const [runs, setRuns] = useState<ReconciliationRunSummary[]>([])
  const [runsLoading, setRunsLoading] = useState(false)
  const [rtick, setRtick] = useState(0)
  useEffect(() => {
    if (!enabled) return
    if (!activeContractId) {
      setRuns([])
      return
    }
    const ctrl = new AbortController()
    setRunsLoading(true)
    api
      .listReconciliationRuns(activeContractId, { signal: ctrl.signal })
      .then((r) => {
        if (ctrl.signal.aborted) return
        setRuns(r.runs)
        setRunsLoading(false)
      })
      .catch((e) => {
        if (isAbortError(e)) return
        setRuns([])
        setRunsLoading(false)
      })
    return () => ctrl.abort()
  }, [activeContractId, rtick, enabled])

  const pickedRunId = activeContractId ? runPick[activeContractId] : undefined
  const activeRun = runs.find((r) => r.run_id === pickedRunId) ?? runs.find((r) => r.is_latest) ?? runs[0]
  const setActiveRunId = useCallback(
    (id: string | null) => {
      if (!activeContractId) return
      setRunPick((p) => {
        const next = { ...p }
        if (id) next[activeContractId] = id
        else delete next[activeContractId]
        return next
      })
    },
    [activeContractId, setRunPick],
  )

  const value = useMemo<Workspace>(
    () => ({
      registry,
      contracts,
      contractsLoading,
      missingIds,
      activeContractId,
      activeContract,
      setActiveContractId: setActiveContractIdRaw,
      registerContract,
      openContractById,
      forgetContract,
      reloadContracts: () => setCtick((t) => t + 1),
      runs,
      runsLoading,
      reloadRuns: () => setRtick((t) => t + 1),
      activeRunId: activeRun?.run_id ?? null,
      activeRun,
      setActiveRunId,
    }),
    [
      registry,
      contracts,
      contractsLoading,
      missingIds,
      activeContractId,
      activeContract,
      setActiveContractIdRaw,
      registerContract,
      openContractById,
      forgetContract,
      runs,
      runsLoading,
      activeRun,
      setActiveRunId,
    ],
  )
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useWorkspace(): Workspace {
  const c = useContext(Ctx)
  if (!c) throw new Error('useWorkspace outside WorkspaceProvider')
  return c
}
