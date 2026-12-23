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

export function Brand({ to, tagline, size = 'md' }: { to: string; tagline?: string; size?: 'sm' | 'md' | 'lg' }) {
  const markSize = size === 'lg' ? 'h-11 w-11' : size === 'sm' ? 'h-7 w-7' : 'h-9 w-9'
  const textSize = size === 'lg' ? 'text-3xl' : size === 'sm' ? 'text-[1.28rem]' : 'text-2xl'
  const gap = size === 'sm' ? 'gap-2.5' : 'gap-3'
  return (
    <Link to={to} className={`flex items-center ${gap}`} aria-label="LedgerTwin">
      <BrandMark className={markSize} />
      <span className="leading-none">
        <span className={`block font-bold tracking-tight text-ink ${textSize}`}>LedgerTwin</span>
        {tagline && <span className="mt-1 block text-[0.78rem] font-bold uppercase tracking-[0.2em] text-rose-deep">{tagline}</span>}
      </span>
    </Link>
  )
}
