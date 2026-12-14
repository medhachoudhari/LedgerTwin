import { useCallback, useEffect, useRef, useState } from 'react'
import { isAbortError } from '../services/http'

export interface AsyncState<T> {
  data: T | undefined
  error: unknown
  loading: boolean
  reload: () => void
  /** Optimistically replace data (e.g. after a mutation returns the fresh entity). */
  setData: (d: T | undefined) => void
}

/**
 * Cancellable data-fetching hook. Aborts the in-flight request when deps change or on unmount.
 * Pass `enabled=false` to skip fetching (e.g. until a contract is selected).
 */
export function useAsync<T>(
  fn: (signal: AbortSignal) => Promise<T>,
  deps: ReadonlyArray<unknown>,
  enabled = true,
): AsyncState<T> {
  const [data, setData] = useState<T | undefined>(undefined)
  const [error, setError] = useState<unknown>(undefined)
  const [loading, setLoading] = useState(enabled)
  const [tick, setTick] = useState(0)
  const fnRef = useRef(fn)
  fnRef.current = fn

  useEffect(() => {
    if (!enabled) {
      setData(undefined)
      setError(undefined)
      setLoading(false)
      return
    }
    const ctrl = new AbortController()
    setLoading(true)
    setError(undefined)
    fnRef
      .current(ctrl.signal)
      .then((d) => {
        if (ctrl.signal.aborted) return
        setData(d)
        setLoading(false)
      })
      .catch((e) => {
        if (isAbortError(e) || ctrl.signal.aborted) return
        setData(undefined)
        setError(e)
        setLoading(false)
      })
    return () => ctrl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, enabled, tick])

  const reload = useCallback(() => setTick((t) => t + 1), [])
  return { data, error, loading, reload, setData }
}
