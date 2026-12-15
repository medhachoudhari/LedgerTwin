import { Link } from 'react-router-dom'

export function BrandMark({ className = 'h-9 w-9' }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={`${className} shrink-0`} aria-hidden>
      <rect width="32" height="32" rx="8" fill="#17212B" stroke="#2B3946" />
      <path d="M11 7v18" stroke="#8FB9A5" strokeWidth="2.6" strokeLinecap="round" />
      <path d="M21 7v18" stroke="#A98296" strokeWidth="2.6" strokeLinecap="round" />
      <path d="M7 12h8" stroke="#8FB9A5" strokeWidth="2.6" strokeLinecap="round" />
      <path d="M17 20h8" stroke="#A98296" strokeWidth="2.6" strokeLinecap="round" />
    </svg>
  )
}

export function Brand({ to, tagline, size = 'md' }: { to: string; tagline?: string; size?: 'md' | 'lg' }) {
  return (
    <Link to={to} className="flex items-center gap-3" aria-label="LedgerTwin">
      <BrandMark className={size === 'lg' ? 'h-11 w-11' : 'h-9 w-9'} />
      <span className="leading-none">
        <span className={`block font-bold tracking-tight text-ink ${size === 'lg' ? 'text-3xl' : 'text-2xl'}`}>LedgerTwin</span>
        {tagline && <span className="mt-1 block text-[0.78rem] font-bold uppercase tracking-[0.2em] text-rose-deep">{tagline}</span>}
      </span>
    </Link>
  )
}
