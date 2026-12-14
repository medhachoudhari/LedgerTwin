import type { ReactNode } from 'react'

export function PageHeader({ folio, title, lede, actions }: { folio: string; title: string; lede?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4 border-b border-hairline pb-5">
      <div className="min-w-0 max-w-3xl">
        <p className="eyebrow flex items-center gap-2">
          <span className="font-mono text-rose-deep">{folio}</span>
          <span className="h-px w-6 bg-rose" aria-hidden />
          Ledger
        </p>
        <h1 className="mt-1.5 font-display text-[2rem] leading-[1.1] tracking-tight text-wine">{title}</h1>
        {lede && <p className="mt-2 text-sm leading-relaxed text-mauve-ink">{lede}</p>}
      </div>
      {actions && <div className="no-print flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}
