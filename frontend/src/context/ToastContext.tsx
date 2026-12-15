import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react'
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from 'lucide-react'

type Tone = 'success' | 'error' | 'info' | 'warning'
interface Toast {
  id: number
  tone: Tone
  title: string
  body?: string
}
interface ToastApi {
  push: (tone: Tone, title: string, body?: string) => void
  success: (title: string, body?: string) => void
  error: (title: string, body?: string) => void
}
const Ctx = createContext<ToastApi | null>(null)
let seq = 0

const ICON = { success: CheckCircle2, error: XCircle, info: Info, warning: AlertTriangle }
const TONE: Record<Tone, string> = {
  success: 'border-ok/40 text-ok',
  error: 'border-crit/40 text-crit',
  info: 'border-rose/50 text-rose-deep',
  warning: 'border-warn/50 text-warn',
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([])
  const dismiss = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), [])
  const push = useCallback(
    (tone: Tone, title: string, body?: string) => {
      const id = ++seq
      setToasts((t) => [...t.slice(-3), { id, tone, title, body }])
      window.setTimeout(() => dismiss(id), tone === 'error' ? 9000 : 5000)
    },
    [dismiss],
  )
  const api = useMemo<ToastApi>(
    () => ({
      push,
      success: (t, b) => push('success', t, b),
      error: (t, b) => push('error', t, b),
    }),
    [push],
  )
  return (
    <Ctx.Provider value={api}>
      {children}
      <div
        className="pointer-events-none fixed bottom-4 right-4 z-[100] flex w-[min(24rem,calc(100vw-2rem))] flex-col gap-2"
        role="region"
        aria-label="Notifications"
      >
        {toasts.map((t) => {
          const Icon = ICON[t.tone]
          return (
            <div
              key={t.id}
              role={t.tone === 'error' ? 'alert' : 'status'}
              className={`pointer-events-auto flex gap-3 rounded-md border bg-paper p-3 shadow-lift ${TONE[t.tone]}`}
            >
              <Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-ink">{t.title}</p>
                {t.body && <p className="mt-0.5 break-words text-xs text-mauve-ink">{t.body}</p>}
              </div>
              <button
                onClick={() => dismiss(t.id)}
                className="h-6 w-6 shrink-0 rounded text-mauve hover:bg-soft"
                aria-label="Dismiss notification"
              >
                <X className="mx-auto h-3.5 w-3.5" />
              </button>
            </div>
          )
        })}
      </div>
    </Ctx.Provider>
  )
}

export function useToast(): ToastApi {
  const c = useContext(Ctx)
  if (!c) throw new Error('useToast outside ToastProvider')
  return c
}
