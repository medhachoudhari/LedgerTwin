import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Menu, X } from 'lucide-react'
import { Brand } from '../../components/common/Brand'
import { useAuth } from '../../context/AuthContext'
import { getStartedPath, ROUTES } from '../../config/routes'

export const SECTIONS = [
  { id: 'product', label: 'Product' },
  { id: 'how-it-works', label: 'How It Works' },
  { id: 'capabilities', label: 'Capabilities' },
  { id: 'about', label: 'About' },
] as const

/** In-page navigation: smooth scroll (instant under reduced-motion), update the hash, move focus. */
export function jumpTo(id: string) {
  const el = document.getElementById(id)
  if (!el) return
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  el.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' })
  history.replaceState(null, '', `#${id}`)
  el.focus({ preventScroll: true })
}

export function SectionLink({ id, children, className = '', onClick }: { id: string; children: React.ReactNode; className?: string; onClick?: () => void }) {
  return (
    <a href={`#${id}`} className={className} onClick={(e) => { e.preventDefault(); jumpTo(id); onClick?.() }}>
      {children}
    </a>
  )
}

const BTN = 'inline-flex items-center justify-center rounded-md font-bold transition-[filter,background-color] '
export function PrimaryButton({ to, children, size = 'md' }: { to: string; children: React.ReactNode; size?: 'md' | 'lg' }) {
  return <Link to={to} className={`${BTN} bg-lp-btn text-lp-btn-fg hover:brightness-110 ${size === 'lg' ? 'h-11 px-6 text-[1rem]' : 'h-9 px-4 text-[0.92rem]'}`}>{children}</Link>
}
export function SecondaryLink({ to, children, size = 'md' }: { to: string; children: React.ReactNode; size?: 'md' | 'lg' }) {
  return <Link to={to} className={`${BTN} border border-lp-rule bg-lp-surface/60 text-lp-fg hover:border-lp-btn/70 hover:bg-lp-surface ${size === 'lg' ? 'h-11 px-6 text-[1rem]' : 'h-9 px-4 text-[0.92rem]'}`}>{children}</Link>
}

export function LandingNav() {
  const [open, setOpen] = useState(false)
  const { status } = useAuth()
  const signedIn = status === 'authenticated'
  useEffect(() => {
    if (!open) return
    const h = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('keydown', h)
    return () => document.removeEventListener('keydown', h)
  }, [open])

  return (
    <header className="sticky top-0 z-40 border-b border-lp-rule bg-lp-bg/90 backdrop-blur">
      <div className="mx-auto flex h-[3.75rem] max-w-[76rem] items-center gap-5 px-5 sm:px-8">
        <Brand to={ROUTES.home} size="sm" />
        <nav aria-label="Product" className="ml-6 hidden items-center gap-1 lg:flex">
          {SECTIONS.map((s) => (
            <SectionLink key={s.id} id={s.id} className="rounded-md px-3 py-1.5 text-[0.94rem] text-lp-muted transition-colors hover:text-lp-fg">{s.label}</SectionLink>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-2.5">
          {signedIn ? (
            <PrimaryButton to={ROUTES.app}>Open dashboard</PrimaryButton>
          ) : (
            <>
              <Link to={ROUTES.signIn} className="hidden rounded-md px-3 py-1.5 text-[0.94rem] font-bold text-lp-fg transition-colors hover:bg-lp-surface sm:block">Sign In</Link>
              <span className="hidden sm:block"><PrimaryButton to={getStartedPath()}>Get Started</PrimaryButton></span>
            </>
          )}
          <button onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-controls="landing-menu" aria-label={open ? 'Close menu' : 'Open menu'} className="grid h-9 w-9 place-items-center rounded-md border border-lp-rule text-lp-fg lg:hidden">
            {open ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
          </button>
        </div>
      </div>
      {open && (
        <div id="landing-menu" className="border-t border-lp-rule bg-lp-bg px-5 pb-5 pt-2 lg:hidden">
          <nav aria-label="Product (mobile)" className="flex flex-col">
            {SECTIONS.map((s) => (
              <SectionLink key={s.id} id={s.id} onClick={() => setOpen(false)} className="border-b border-lp-rule py-3 text-lg text-lp-fg">{s.label}</SectionLink>
            ))}
          </nav>
          {!signedIn && (
            <div className="mt-4 flex flex-wrap gap-2.5">
              <SecondaryLink to={ROUTES.signIn}>Sign In</SecondaryLink>
              <PrimaryButton to={getStartedPath()}>Get Started</PrimaryButton>
            </div>
          )}
        </div>
      )}
    </header>
  )
}

export function LandingFooter() {
  const { status } = useAuth()
  const signedIn = status === 'authenticated'
  return (
    <footer className="border-t border-lp-rule bg-lp-bg">
      <div className="mx-auto grid max-w-[76rem] gap-8 px-5 py-10 sm:px-8 md:grid-cols-[1.5fr_0.85fr_0.85fr]">
        <div className="max-w-md">
          <Brand to={ROUTES.home} size="sm" />
          <p className="mt-3 text-[0.9rem] leading-relaxed text-lp-muted">An independent loan-ledger reconstruction and explainable reconciliation system. It rebuilds what a loan should look like from its contract, compares it with the lender’s records and documents every difference with evidence.</p>
        </div>
        <nav aria-label="Footer product">
          <p className="lp-kicker mb-2.5">Product</p>
          <ul className="space-y-2 text-[0.92rem]">
            {SECTIONS.map((s) => <li key={s.id}><SectionLink id={s.id} className="text-lp-muted transition-colors hover:text-lp-fg">{s.label}</SectionLink></li>)}
          </ul>
        </nav>
        <nav aria-label="Footer account">
          <p className="lp-kicker mb-2.5">Account</p>
          <ul className="space-y-2 text-[0.92rem]">
            {signedIn ? (
              <li><Link to={ROUTES.app} className="text-lp-muted transition-colors hover:text-lp-fg">Open dashboard</Link></li>
            ) : (
              <>
                <li><Link to={ROUTES.signIn} className="text-lp-muted transition-colors hover:text-lp-fg">Sign In</Link></li>
                <li><Link to={getStartedPath()} className="text-lp-muted transition-colors hover:text-lp-fg">Get Started</Link></li>
              </>
            )}
          </ul>
        </nav>
      </div>
      <div className="border-t border-lp-rule">
        <p className="mx-auto max-w-[76rem] px-5 py-4 text-[0.82rem] text-lp-muted sm:px-8">
          © {new Date().getFullYear()} LedgerTwin. An independent verification prototype — not a loan management system, a fraud detector, a statutory audit opinion or a compliance certification.
        </p>
      </div>
    </footer>
  )
}
