import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

export function KpiCard({
  icon: Icon,
  label,
  value,
  sub,
  tone,
  hero,
  className = '',
}: {
  icon: LucideIcon
  label: string
  value: ReactNode
  sub?: ReactNode
  tone?: 'ok' | 'warn' | 'crit' | 'info'
  hero?: boolean
  className?: string
}) {
  const color = tone === 'ok' ? 'text-ok' : tone === 'warn' ? 'text-warn' : tone === 'crit' ? 'text-crit' : tone === 'info' ? 'text-info' : 'text-ink'
  return (
    <div className={`sheet relative flex min-w-0 flex-col justify-between p-5 ${hero ? 'bg-gradient-to-br from-sheet to-soft' : ''} ${className}`}>
      <div className="flex items-start justify-between gap-3">
        <p className="eyebrow">{label}</p>
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-soft text-sage" aria-hidden>
          <Icon className="h-[1.15rem] w-[1.15rem]" />
        </span>
      </div>
      <div className={`num mt-3 truncate font-bold leading-none ${hero ? 'text-[2.6rem]' : 'text-[2.1rem]'} ${color}`}>{value}</div>
      {sub && <div className="mt-2.5 text-[0.95rem] text-mauve-ink">{sub}</div>}
    </div>
  )
}
