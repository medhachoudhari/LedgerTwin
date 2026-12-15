import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { X } from 'lucide-react'
import { Button } from './ui'

function useEscape(open: boolean, onClose: () => void) {
  useEffect(() => {
    if (!open) return
    const h = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', h)
    return () => document.removeEventListener('keydown', h)
  }, [open, onClose])
}

/** Trap Tab focus inside `ref` and restore focus on close. */
function useFocusTrap(open: boolean, ref: React.RefObject<HTMLElement | null>) {
  useEffect(() => {
    if (!open || !ref.current) return
    const prev = document.activeElement as HTMLElement | null
    const el = ref.current
    const sel = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])'
    const first = el.querySelector<HTMLElement>(sel)
    first?.focus()
    const h = (e: KeyboardEvent) => {
      if (e.key !== 'Tab') return
      const f = [...el.querySelectorAll<HTMLElement>(sel)]
      if (!f.length) return
      const a = f[0]!
      const z = f[f.length - 1]!
      if (e.shiftKey && document.activeElement === a) {
        e.preventDefault()
        z.focus()
      } else if (!e.shiftKey && document.activeElement === z) {
        e.preventDefault()
        a.focus()
      }
    }
    el.addEventListener('keydown', h)
    document.body.style.overflow = 'hidden'
    return () => {
      el.removeEventListener('keydown', h)
      document.body.style.overflow = ''
      prev?.focus?.()
    }
  }, [open, ref])
}

export function Modal({ open, onClose, title, children, footer, width = 'max-w-lg' }: { open: boolean; onClose: () => void; title: string; children: ReactNode; footer?: ReactNode; width?: string }) {
  const ref = useRef<HTMLDivElement>(null)
  useEscape(open, onClose)
  useFocusTrap(open, ref)
  if (!open) return null
  return (
    <div className="fixed inset-0 z-[90] grid place-items-center p-4">
      <div className="absolute inset-0 bg-wine-deep/60 backdrop-blur-[2px]" onClick={onClose} aria-hidden />
      <div ref={ref} role="dialog" aria-modal="true" aria-label={title} className={`fade-in relative w-full ${width} rounded-lg border border-hairline bg-sheet shadow-lift`}>
        <header className="flex items-center justify-between border-b border-hairline px-5 py-3.5">
          <h2 className="font-display text-xl text-wine">{title}</h2>
          <button onClick={onClose} aria-label="Close dialog" className="grid h-8 w-8 place-items-center rounded text-mauve hover:bg-soft">
            <X className="h-4 w-4" />
          </button>
        </header>
        <div className="max-h-[70dvh] overflow-y-auto px-5 py-4">{children}</div>
        {footer && <footer className="flex flex-wrap justify-end gap-2 border-t border-hairline px-5 py-3">{footer}</footer>}
      </div>
    </div>
  )
}

export function Drawer({ open, onClose, title, subtitle, children }: { open: boolean; onClose: () => void; title: string; subtitle?: ReactNode; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)
  useEscape(open, onClose)
  useFocusTrap(open, ref)
  if (!open) return null
  return (
    <div className="fixed inset-0 z-[80]">
      <div className="absolute inset-0 bg-wine-deep/45" onClick={onClose} aria-hidden />
      <aside
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="fade-in absolute inset-y-0 right-0 flex w-full max-w-[40rem] flex-col border-l border-hairline bg-paper shadow-lift"
      >
        <header className="flex items-start justify-between gap-3 border-b border-hairline bg-sheet px-5 py-4">
          <div className="min-w-0">
            <h2 className="font-display text-xl leading-tight text-wine">{title}</h2>
            {subtitle && <div className="mt-1 text-xs text-mauve-ink">{subtitle}</div>}
          </div>
          <button onClick={onClose} aria-label="Close panel" className="grid h-8 w-8 shrink-0 place-items-center rounded text-mauve hover:bg-soft">
            <X className="h-4 w-4" />
          </button>
        </header>
        <div className="flex-1 overflow-y-auto px-5 py-5">{children}</div>
      </aside>
    </div>
  )
}

/* ---------- Promise-based confirm dialog ---------- */
interface ConfirmOpts {
  title: string
  body: ReactNode
  confirmLabel?: string
  tone?: 'primary' | 'danger'
}
type ConfirmFn = (o: ConfirmOpts) => Promise<boolean>
const ConfirmCtx = createContext<ConfirmFn | null>(null)

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<(ConfirmOpts & { resolve: (v: boolean) => void }) | null>(null)
  const confirm = useCallback<ConfirmFn>((o) => new Promise((resolve) => setState({ ...o, resolve })), [])
  const close = (v: boolean) => {
    state?.resolve(v)
    setState(null)
  }
  return (
    <ConfirmCtx.Provider value={confirm}>
      {children}
      <Modal
        open={!!state}
        onClose={() => close(false)}
        title={state?.title ?? ''}
        footer={
          <>
            <Button variant="ghost" onClick={() => close(false)}>
              Cancel
            </Button>
            <Button variant={state?.tone === 'danger' ? 'danger' : 'primary'} onClick={() => close(true)}>
              {state?.confirmLabel ?? 'Confirm'}
            </Button>
          </>
        }
      >
        <div className="text-sm text-mauve-ink">{state?.body}</div>
      </Modal>
    </ConfirmCtx.Provider>
  )
}
export function useConfirm(): ConfirmFn {
  const c = useContext(ConfirmCtx)
  if (!c) throw new Error('useConfirm outside ConfirmProvider')
  return c
}
