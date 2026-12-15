import { useCallback, useRef, useState } from 'react'
import { isAbortError } from '../services/http'

/** Run an async action with pending/error state. Cancels any prior in-flight call. */
export function useMutation<A extends unknown[], R>(fn: (signal: AbortSignal, ...args: A) => Promise<R>) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<unknown>(undefined)
  const ctrl = useRef<AbortController | null>(null)

  const run = useCallback(
    async (...args: A): Promise<R | undefined> => {
      ctrl.current?.abort()
      const c = new AbortController()
      ctrl.current = c
      setPending(true)
      setError(undefined)
      try {
        const r = await fn(c.signal, ...args)
        return r
      } catch (e) {
        if (!isAbortError(e)) setError(e)
        return undefined
      } finally {
        if (ctrl.current === c) setPending(false)
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [fn],
  )
  const reset = useCallback(() => setError(undefined), [])
  return { run, pending, error, reset }
}
