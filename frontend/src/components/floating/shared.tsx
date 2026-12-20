import type { ReactNode } from 'react'
import { ApiError } from '../../services/http'
import { ErrorState, Panel } from '../common/ui'

/** A 404 from these endpoints means "this step has not been done yet", which is a normal state, not an error. */
export function StepState({ error, onRetry, notYet }: { error: unknown; onRetry?: () => void; notYet: ReactNode }) {
  if (error instanceof ApiError && error.isNotFound) {
    return <p className="rounded border border-hairline bg-soft px-4 py-3 text-sm text-mauve-ink">{notYet}</p>
  }
  return <ErrorState error={error} onRetry={onRetry} compact />
}

export function Caveat({ children }: { children: ReactNode }) {
  return <p className="rounded border-l-4 border-warn bg-soft px-3 py-2 text-sm text-ink">{children}</p>
}

export function Step({ title, eyebrow, actions, children }: { title: string; eyebrow?: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <Panel title={title} eyebrow={eyebrow} actions={actions}>
      <div className="space-y-4">{children}</div>
    </Panel>
  )
}
