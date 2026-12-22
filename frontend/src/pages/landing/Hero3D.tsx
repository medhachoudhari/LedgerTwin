import { useCallback, useEffect, useRef } from 'react'

/**
 * Interactive 3D hero: two ledgers facing each other — the independently reconstructed expected ledger and the
 * lender's statement — with match connectors between them and a flagged discrepancy floating above.
 *
 * Content is drawn from LedgerTwin's bundled synthetic sample (an instalment of ₹16,133.59 under a ₹5,00,000.00
 * contract). It is an illustration, labelled as such, not customer data.
 */
const ROWS = [
  { date: '01 Feb 2026', label: 'Instalment 1', amount: '₹16,133.59', ref: 'RUN-1:INST-001', posted: { ref: 'SYNTH-UTR-001', amount: '₹16,133.59' }, match: 'Exact' },
  { date: '01 Mar 2026', label: 'Instalment 2', amount: '₹16,133.59', ref: 'RUN-1:INST-002', posted: { ref: 'SYNTH-UTR-002', amount: '₹16,133.59' }, match: 'Exact' },
  { date: '01 Apr 2026', label: 'Instalment 3', amount: '₹16,133.59', ref: 'RUN-1:INST-003', posted: null, match: 'Missing' },
] as const

function Row({ children, flagged }: { children: React.ReactNode; flagged?: boolean }) {
  return (
    <div className={`flex h-[3.25rem] items-center justify-between gap-2 border-b px-3 last:border-b-0 ${flagged ? 'border-dashed border-warn/50 bg-warn-bg' : 'border-lp-rule'}`}>
      {children}
    </div>
  )
}

export default function Hero3D() {
  const scene = useRef<HTMLDivElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const raf = useRef(0)

  const apply = useCallback((rx: number, ry: number) => {
    cancelAnimationFrame(raf.current)
    raf.current = requestAnimationFrame(() => {
      stage.current?.style.setProperty('--rx', rx.toFixed(2))
      stage.current?.style.setProperty('--ry', ry.toFixed(2))
    })
  }, [])

  useEffect(() => {
    const el = scene.current
    if (!el || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const move = (e: PointerEvent) => {
      const r = el.getBoundingClientRect()
      const x = (e.clientX - r.left) / r.width - 0.5
      const y = (e.clientY - r.top) / r.height - 0.5
      apply(-y * 9, x * 14)
    }
    const leave = () => apply(0, 0)
    el.addEventListener('pointermove', move)
    el.addEventListener('pointerleave', leave)
    return () => {
      el.removeEventListener('pointermove', move)
      el.removeEventListener('pointerleave', leave)
      cancelAnimationFrame(raf.current)
    }
  }, [apply])

  return (
    <figure className="relative">
      <div ref={scene} className="hero-scene relative mx-auto w-full max-w-[39rem] select-none py-3 md:py-5" role="img" aria-label="Illustration: an expected loan ledger on the left and a lender statement on the right, with two instalments matched exactly and a third instalment flagged as a missing payment.">
        <div ref={stage} className="hero-stage relative" aria-hidden>
          {/* Depth plates: layered transaction cards behind the ledgers */}
          <div className="hero-layer absolute inset-x-5 -inset-y-2 rounded-xl border border-lp-rule bg-lp-surface/40" style={{ transform: 'translateZ(-100px) scale(1.03)' }} />
          <div className="hero-layer absolute inset-x-2.5 -inset-y-1 rounded-xl border border-lp-rule bg-lp-surface/60" style={{ transform: 'translateZ(-50px) scale(1.015)' }} />

          <div className="relative grid grid-cols-[minmax(0,1fr)_3.6rem_minmax(0,1fr)] items-start sm:grid-cols-[minmax(0,1fr)_5rem_minmax(0,1fr)]">
            {/* Expected ledger */}
            <div className="hero-layer hero-float-a rounded-lg border border-lp-rule bg-lp-surface shadow-[0_24px_48px_-24px_rgba(0,0,0,0.8)]" style={{ ['--base' as string]: 'rotateY(16deg) translateZ(36px)', transform: 'rotateY(16deg) translateZ(36px)' }}>
              <div className="border-b border-lp-rule px-3 py-2">
                <p className="text-[0.65rem] font-bold uppercase tracking-[0.15em] text-lp-accent">Expected ledger</p>
                <p className="truncate text-xs text-lp-muted">Shadow Ledger · contract</p>
              </div>
              {ROWS.map((r) => (
                <Row key={r.ref}>
                  <div className="min-w-0"><p className="truncate text-sm font-bold text-lp-fg">{r.label}</p><p className="truncate text-xs text-lp-muted">{r.date}</p></div>
                  <p className="num shrink-0 text-sm font-bold text-lp-fg">{r.amount}</p>
                </Row>
              ))}
            </div>

            {/* Match connectors */}
            <div className="hero-layer relative" style={{ transform: 'translateZ(90px)' }}>
              <div className="h-[2.85rem]" />
              {ROWS.map((r) => (
                <div key={r.ref} className="flex h-[3.25rem] flex-col items-center justify-center">
                  <span className={`rounded-full border px-2 py-0.5 text-[0.68rem] font-bold ${r.match === 'Exact' ? 'border-ok/50 bg-ok-bg text-ok' : 'border-warn/60 bg-warn-bg text-warn'}`}>{r.match}</span>
                  <span className={`mt-1 h-px w-full ${r.match === 'Exact' ? 'bg-ok/70' : 'border-t border-dashed border-warn/70'}`} />
                </div>
              ))}
            </div>

            {/* Lender statement */}
            <div className="hero-layer hero-float-b rounded-lg border border-lp-rule bg-lp-surface shadow-[0_24px_48px_-24px_rgba(0,0,0,0.8)]" style={{ ['--base' as string]: 'rotateY(-16deg) translateZ(36px)', transform: 'rotateY(-16deg) translateZ(36px)' }}>
              <div className="border-b border-lp-rule px-3 py-2">
                <p className="text-[0.65rem] font-bold uppercase tracking-[0.15em] text-lp-btn">Lender statement</p>
                <p className="truncate text-xs text-lp-muted">Actual · CSV import</p>
              </div>
              {ROWS.map((r) =>
                r.posted ? (
                  <Row key={r.ref}>
                    <div className="min-w-0"><p className="truncate text-sm font-bold text-lp-fg">{r.posted.ref}</p><p className="truncate text-xs text-lp-muted">{r.date}</p></div>
                    <p className="num shrink-0 text-sm font-bold text-lp-fg">{r.posted.amount}</p>
                  </Row>
                ) : (
                  <Row key={r.ref} flagged>
                    <p className="truncate text-sm italic text-warn">No lender posting</p>
                    <p className="text-sm font-bold text-warn">—</p>
                  </Row>
                ),
              )}
            </div>
          </div>

          {/* Floating discrepancy card */}
          <div className="hero-layer hero-float-a mx-auto mt-3.5 w-full max-w-[19.5rem] rounded-lg border border-warn/50 bg-lp-bg shadow-[0_24px_48px_-18px_rgba(0,0,0,0.9)] md:-mt-1.5" style={{ ['--base' as string]: 'translateZ(120px)', transform: 'translateZ(120px)' }}>
            <div className="flex items-center justify-between gap-2.5 border-b border-lp-rule px-3.5 py-2">
              <p className="text-sm font-bold text-lp-fg">Missing payment</p>
              <span className="rounded-full border border-crit/50 bg-crit-bg px-2 py-0.5 text-[0.68rem] font-bold text-crit">High · Exact</span>
            </div>
            <p className="px-3.5 pt-2 text-xs leading-snug text-lp-muted">Instalment 3, due 01 Apr 2026, has no matching posted transaction.</p>
            <p className="num px-3.5 pb-2.5 pt-1 text-lg font-bold text-crit">−₹16,133.59</p>
          </div>
        </div>
      </div>
      <figcaption className="mt-1.5 text-center text-xs text-lp-muted">Illustration using LedgerTwin’s bundled synthetic sample data — not real lender records.</figcaption>
    </figure>
  )
}
